"""Tests for Progressive Architecture Blueprint features:
- Independent milestone snapshots & incremental diff API
- ContextCompiler Scope Mask (building / planned / extension_point)
- Agent mutate_graph zone & extension_point metadata persistence
- Enriched media_app_arch progressive demo seed
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from memcanvas.compiler.context_compiler import ContextCompiler
from memcanvas.runtime.toolsets import build_epistemic_canvas_tools
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_server.app import create_app


def test_milestone_snapshot_lifecycle_and_incremental_diff(tmp_path: Path) -> None:
    app = create_app(tmp_path / "ws", auto_seed_demo=False)
    with TestClient(app) as client:
        cvs = client.post("/api/canvases", json={"title": "Progressive API"}).json()
        cid = cvs["id"]

        # Create initial skeleton node (v1)
        res1 = client.post(
            f"/api/canvases/{cid}/nodes",
            json={
                "expected_rev": 0,
                "node_id": "n_entry",
                "kind": "module",
                "title": "API Gateway",
                "content": "Initial stub",
                "progress": "planned",
                "metadata": {"zone": "entry"},
            },
        )
        assert res1.status_code == 200
        rev = res1.json()["working_rev"]

        snap1 = client.post(
            f"/api/canvases/{cid}/snapshots",
            json={"expected_rev": rev, "commit_msg": "M0 Skeleton"},
        )
        assert snap1.status_code == 200
        snap1_data = snap1.json()
        assert snap1_data["snapshot"]["version"] == 1
        assert snap1_data["snapshot"]["commit_msg"] == "M0 Skeleton"
        assert snap1_data["snapshot"]["diff"]["added_node_ids"] == ["n_entry"]
        assert snap1_data["snapshot"]["diff"]["modified_node_ids"] == []
        rev = snap1_data["working_rev"]

        # Modify n_entry and add n_core (v2)
        res2 = client.post(
            f"/api/canvases/{cid}/nodes",
            json={
                "expected_rev": rev,
                "node_id": "n_entry",
                "kind": "module",
                "title": "API Gateway",
                "content": "Implemented HTTP router",
                "progress": "building",
                "metadata": {"zone": "entry"},
            },
        )
        rev = res2.json()["working_rev"]

        res3 = client.post(
            f"/api/canvases/{cid}/nodes",
            json={
                "expected_rev": rev,
                "node_id": "n_core",
                "kind": "module",
                "title": "Core Engine",
                "content": "Orchestration loop",
                "progress": "building",
                "metadata": {"zone": "core", "extension_point": "PluginHook"},
            },
        )
        rev = res3.json()["working_rev"]

        snap2 = client.post(
            f"/api/canvases/{cid}/snapshots",
            json={"expected_rev": rev, "commit_msg": "M1 Core Loop"},
        )
        assert snap2.status_code == 200
        s2 = snap2.json()["snapshot"]
        assert s2["version"] == 2
        assert s2["diff"]["added_node_ids"] == ["n_core"]
        assert s2["diff"]["modified_node_ids"] == ["n_entry"]
        assert s2["diff"]["removed_node_ids"] == []
        rev = snap2.json()["working_rev"]

        # Archive n_entry in HEAD (should NOT mutate frozen v1/v2 snapshots)
        client.post(
            f"/api/canvases/{cid}/nodes",
            json={
                "expected_rev": rev,
                "node_id": "n_entry",
                "kind": "module",
                "title": "API Gateway",
                "content": "Implemented HTTP router",
                "status": "archived",
            },
        )

        listed = client.get(f"/api/canvases/{cid}/snapshots")
        assert listed.status_code == 200
        snaps = listed.json()
        assert [s["version"] for s in snaps] == [1, 2]

        detail_v1 = client.get(f"/api/canvases/{cid}/snapshots/1")
        assert detail_v1.status_code == 200
        v1_body = detail_v1.json()
        assert len(v1_body["nodes"]) == 1
        assert v1_body["nodes"][0]["id"] == "n_entry"
        assert v1_body["nodes"][0]["progress"] == "planned"
        assert v1_body["diff"]["added_node_ids"] == ["n_entry"]

        detail_v2 = client.get(f"/api/canvases/{cid}/snapshots/2").json()
        assert {n["id"] for n in detail_v2["nodes"]} == {"n_entry", "n_core"}
        assert detail_v2["diff"]["modified_node_ids"] == ["n_entry"]
        assert detail_v2["diff"]["added_node_ids"] == ["n_core"]

        # Missing snapshot version returns 404
        assert client.get(f"/api/canvases/{cid}/snapshots/99").status_code == 404


def test_context_compiler_scope_mask_behavior(tmp_path: Path) -> None:
    ws = MemCanvasWorkspace(tmp_path / "ws")
    try:
        # 1. Engineering canvas with building, planned, and extension_point
        eng = ws.canvas.create_canvas("human", "Engineering Blueprint")
        _, rev = ws.canvas.upsert_node(
            "human",
            eng.id,
            expected_rev=0,
            node_id="n_active",
            kind="module",
            title="Active Audio Pipeline",
            content="In active development",
            progress="building",
            metadata={"zone": "core", "extension_point": "DecoderHook"},
        )
        ws.canvas.upsert_node(
            "human",
            eng.id,
            expected_rev=rev,
            node_id="n_future",
            kind="module",
            title="Offline Cloud Sync",
            content="Deferred to M3",
            progress="planned",
            metadata={"zone": "external"},
        )

        compiler = ContextCompiler(ws.store, ws.scope)
        pkg = compiler.compile("human", eng.id, token_budget=2000)
        assert "## Scope Mask" in pkg.text
        assert "IN_SCOPE (building)" in pkg.text
        assert "Active Audio Pipeline" in pkg.text
        assert "OUT_OF_SCOPE (planned" in pkg.text
        assert "Offline Cloud Sync" in pkg.text
        assert "EXTENSION_POINTS" in pkg.text
        assert "DecoderHook" in pkg.text

        # 2. Plain scientific canvas without progress / extension_point omits Scope Mask
        sci = ws.canvas.create_canvas("human", "Pure Research")
        ws.canvas.upsert_node(
            "human",
            sci.id,
            expected_rev=0,
            node_id="n_claim",
            kind="claim",
            title="Hypothesis A",
            content="Some scientific observation",
        )
        sci_pkg = compiler.compile("human", sci.id, token_budget=2000)
        assert "## Scope Mask" not in sci_pkg.text
    finally:
        ws.close()


def test_mutate_graph_persists_zone_and_extension_point(tmp_path: Path) -> None:
    ws = MemCanvasWorkspace(tmp_path / "ws")
    try:
        cvs = ws.canvas.create_canvas("human", "Agent Blueprint")
        tools = {t.spec.name: t for t in build_epistemic_canvas_tools(ws, interactive=True)}
        mutate = tools["mutate_graph"]

        res = mutate.handler(
            "human",
            {
                "canvas_id": cvs.id,
                "expected_rev": 0,
                "upsert_nodes": [
                    {
                        "temp_id": "$core",
                        "kind": "module",
                        "title": "Agent Loop",
                        "content": "Core turn orchestration",
                        "progress": "building",
                        "zone": "core",
                        "extension_point": "ToolRuntime",
                    }
                ],
            },
        )
        node_id = res["created_node_ids"][0]
        saved = ws.store.get_working_node(cvs.id, node_id)
        assert saved.metadata["zone"] == "core"
        assert saved.metadata["extension_point"] == "ToolRuntime"

        # Update title only -> preserves existing zone & extension_point
        res2 = mutate.handler(
            "human",
            {
                "canvas_id": cvs.id,
                "expected_rev": res["working_rev"],
                "upsert_nodes": [
                    {
                        "node_id": node_id,
                        "title": "Agent Loop v2",
                    }
                ],
            },
        )
        assert node_id in res2["updated_node_ids"]
        updated = ws.store.get_working_node(cvs.id, node_id)
        assert updated.title == "Agent Loop v2"
        assert updated.metadata["zone"] == "core"
        assert updated.metadata["extension_point"] == "ToolRuntime"
    finally:
        ws.close()


def test_media_app_demo_seeds_progressive_milestones_and_zones(tmp_path: Path) -> None:
    app = create_app(tmp_path / "ws", auto_seed_demo=True, demo_template="media_app")
    with TestClient(app) as client:
        snaps = client.get("/api/canvases/media_app_arch/snapshots").json()
        assert len(snaps) == 2
        assert snaps[0]["version"] == 1
        assert snaps[1]["version"] == 2
        assert "cap_playback" in snaps[0]["diff"]["added_node_ids"]
        assert "m_ui_layer" in snaps[1]["diff"]["modified_node_ids"]
        assert "art_player_ui" in snaps[1]["diff"]["added_node_ids"]

        detail = client.get("/api/canvases/media_app_arch").json()
        by_id = {n["id"]: n for n in detail["nodes"]}
        assert by_id["m_ui_layer"]["metadata"]["zone"] == "entry"
        assert by_id["cap_playback"]["metadata"]["zone"] == "core"
        assert by_id["cap_playback"]["metadata"]["extension_point"] == "PlaybackAdapter"
        assert by_id["m_cache_sync"]["metadata"]["zone"] == "external"
        assert by_id["m_crosscut_spec"]["metadata"]["zone"] == "crosscutting"
