"""Wave 2 core consistency, capsule lifecycle, edge editing, and MCP parity tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from memcanvas.domain.errors import SnapshotInUseError
from memcanvas.domain.models import CapsuleContract
from memcanvas.engine.compaction import compact_subcanvas
from memcanvas.runtime.toolsets import run_epistemic_lint
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_mcp import MemCanvasMCPServer
from memcanvas_server.app import create_app


def test_inplace_capsule_upgrade_stale_lint_and_edge_preservation(tmp_path: Path) -> None:
    app = create_app(tmp_path / "ws", auto_seed_demo=False)
    with TestClient(app) as client:
        sub = client.post("/api/canvases", json={"title": "Playback Kernel"}).json()
        parent = client.post("/api/canvases", json={"title": "Root Architecture"}).json()

        n1 = client.post(
            f"/api/canvases/{sub['id']}/nodes",
            json={
                "expected_rev": 0,
                "node_id": "n_fsm",
                "kind": "decision",
                "title": "Single FSM",
                "content": "v1 spec",
            },
        ).json()
        cap_v1 = client.post(
            f"/api/canvases/{sub['id']}/pack",
            json={
                "expected_rev": n1["working_rev"],
                "contract": {"purpose": "Kernel v1", "exported_node_ids": ["n_fsm"]},
            },
        ).json()

        # Import v1 into parent and link a module to it
        imp1 = client.post(
            f"/api/canvases/{parent['id']}/import",
            json={"expected_rev": 0, "capsule_id": cap_v1["capsule"]["id"], "node_id": "cap_k"},
        ).json()
        app_node = client.post(
            f"/api/canvases/{parent['id']}/nodes",
            json={
                "expected_rev": imp1["working_rev"],
                "node_id": "m_app",
                "kind": "module",
                "title": "App Shell",
                "content": "Uses kernel",
            },
        ).json()
        linked = client.post(
            f"/api/canvases/{parent['id']}/edges",
            json={
                "expected_rev": app_node["working_rev"],
                "edges": [
                    {
                        "src_ref": f"{parent['id']}@HEAD:m_app",
                        "dst_ref": f"{parent['id']}@HEAD:cap_k",
                        "relation": "depends_on",
                    }
                ],
            },
        ).json()

        # Publish v2 of sub-canvas -> parent lint flags STALE_CAPSULE_IMPORT
        n2 = client.post(
            f"/api/canvases/{sub['id']}/nodes",
            json={
                "expected_rev": cap_v1["working_rev"],
                "node_id": "n_fsm",
                "kind": "decision",
                "title": "Single FSM v2",
                "content": "v2 with ABR",
            },
        ).json()
        cap_v2 = client.post(
            f"/api/canvases/{sub['id']}/pack",
            json={
                "expected_rev": n2["working_rev"],
                "contract": {"purpose": "Kernel v2", "exported_node_ids": ["n_fsm"]},
            },
        ).json()

        stale_lint = client.get(f"/api/canvases/{parent['id']}/lint").json()
        stale_hits = [f for f in stale_lint["findings"] if f["code"] == "STALE_CAPSULE_IMPORT"]
        assert len(stale_hits) == 1
        assert stale_hits[0]["current_version"] == 1
        assert stale_hits[0]["latest_version"] == 2
        assert stale_hits[0]["latest_capsule_id"] == cap_v2["capsule"]["id"]

        # In-place upgrade to v2 succeeds and preserves existing edge
        upgraded = client.post(
            f"/api/canvases/{parent['id']}/import",
            json={
                "expected_rev": linked["working_rev"],
                "capsule_id": cap_v2["capsule"]["id"],
                "node_id": "cap_k",
            },
        )
        assert upgraded.status_code == 200
        assert upgraded.json()["node"]["metadata"]["source_version"] == 2

        fresh_lint = client.get(f"/api/canvases/{parent['id']}/lint").json()
        assert not any(f["code"] == "STALE_CAPSULE_IMPORT" for f in fresh_lint["findings"])
        det = client.get(f"/api/canvases/{parent['id']}").json()
        active_edges = [e for e in det["edges"] if e["status"] == "active"]
        assert len(active_edges) == 1
        assert active_edges[0]["dst_ref"].endswith(":cap_k")


def test_archived_capsule_filtered_and_frozen_snapshot_protects_delete_canvas() -> None:
    ws = MemCanvasWorkspace(":memory:")
    sub = ws.canvas.create_canvas("human", "Sub", canvas_id="c_sub")
    parent = ws.canvas.create_canvas("human", "Parent", canvas_id="c_parent")
    _, rev_sub = ws.canvas.upsert_node(
        "human", sub.id, expected_rev=0, node_id="n1", kind="module", title="Core"
    )
    cap_sub, _ = ws.composition.pack_canvas(
        "human",
        sub.id,
        CapsuleContract(purpose="Sub v1", exported_node_ids=["n1"]),
        expected_rev=rev_sub,
    )
    mount_node, rev_p = ws.composition.import_capsule(
        "human", parent.id, cap_sub.id, expected_rev=0, node_id="cap_mount"
    )
    # Freeze parent snapshot referencing cap_sub
    _, rev_p = ws.composition.pack_canvas(
        "human",
        parent.id,
        CapsuleContract(purpose="Parent v1", exported_node_ids=[mount_node.id]),
        expected_rev=rev_p,
    )
    # Archive mounted capsule node in parent working tree
    ws.canvas.upsert_node(
        "human",
        parent.id,
        expected_rev=rev_p,
        node_id=mount_node.id,
        kind="capsule",
        title=mount_node.title,
        content=mount_node.content,
        status="archived",
        metadata=mount_node.metadata,
    )
    # Active import queries exclude archived mount node
    assert ws.store.list_canvas_imports(parent.id) == []
    assert ws.store.list_import_edges() == []

    # Deleting sub-canvas is still blocked because parent@v1 frozen snapshot references cap_sub
    with pytest.raises(SnapshotInUseError, match="frozen snapshot"):
        ws.canvas.delete_canvas("human", sub.id)


def test_compact_subcanvas_normalizes_decision_to_reference_boundary_atomically() -> None:
    ws = MemCanvasWorkspace(":memory:")
    cvs = ws.canvas.create_canvas("human", "Arch", canvas_id="c_arch")
    _, _, rev = ws.canvas.mutate_graph_batch(
        "human",
        cvs.id,
        expected_rev=0,
        nodes=[
            {"node_id": "d_codec", "kind": "decision", "title": "Use CMAF", "content": "Spec"},
            {"node_id": "m_player", "kind": "module", "title": "Player", "content": "Core"},
            {"node_id": "ref_rfc", "kind": "reference", "title": "RFC 8216", "content": "HLS"},
        ],
        links=[
            {
                "src_ref": "c_arch@HEAD:m_player",
                "dst_ref": "c_arch@HEAD:d_codec",
                "relation": "implements",
            },
            {
                "src_ref": "c_arch@HEAD:d_codec",
                "dst_ref": "c_arch@HEAD:ref_rfc",
                "relation": "depends_on",
            },
        ],
    )
    res = compact_subcanvas(
        ws,
        "human",
        cvs.id,
        ["d_codec", "m_player"],
        subcanvas_title="Playback Core",
        expected_rev=rev,
    )
    active_edges = [e for e in ws.store.list_working_edges(cvs.id) if e.status == "active"]
    assert len(active_edges) == 1
    assert active_edges[0].src_ref == f"{cvs.id}@HEAD:{res['mount_node_id']}"
    assert active_edges[0].dst_ref == f"{cvs.id}@HEAD:ref_rfc"
    assert active_edges[0].relation == "references"


def test_edge_patch_delete_node_archive_cleanup_and_compiler_ignores_archived_edges(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path / "ws", auto_seed_demo=False)
    with TestClient(app) as client:
        cvs = client.post("/api/canvases", json={"title": "Edge Ops"}).json()
        r1 = client.post(
            f"/api/canvases/{cvs['id']}/nodes",
            json={"expected_rev": 0, "node_id": "m_a", "kind": "module", "title": "Mod A"},
        ).json()
        r2 = client.post(
            f"/api/canvases/{cvs['id']}/nodes",
            json={
                "expected_rev": r1["working_rev"],
                "node_id": "m_b",
                "kind": "module",
                "title": "Mod B",
            },
        ).json()
        linked = client.post(
            f"/api/canvases/{cvs['id']}/edges",
            json={
                "expected_rev": r2["working_rev"],
                "edges": [
                    {
                        "src_ref": f"{cvs['id']}@HEAD:m_a",
                        "dst_ref": f"{cvs['id']}@HEAD:m_b",
                        "relation": "depends_on",
                    }
                ],
            },
        ).json()
        edge_id = linked["edges"][0]["id"]

        patched = client.patch(
            f"/api/canvases/{cvs['id']}/edges/{edge_id}",
            json={
                "expected_rev": linked["working_rev"],
                "relation": "references",
                "rationale": "Loosely references",
            },
        )
        assert patched.status_code == 200
        assert patched.json()["edge"]["relation"] == "references"

        deleted = client.delete(
            f"/api/canvases/{cvs['id']}/edges/{edge_id}",
            params={"expected_rev": patched.json()["working_rev"]},
        )
        assert deleted.status_code == 200
        assert deleted.json()["edge"]["status"] == "archived"

        # Compiler must exclude archived edges
        compiled = client.post(
            f"/api/canvases/{cvs['id']}/compile",
            json={"query": "Mod A", "token_budget": 1000},
        ).json()
        assert "references" not in compiled["text"]

        # Re-link and archive node m_b -> incident edge auto-archived, zero DANGLING_EDGE
        relinked = client.post(
            f"/api/canvases/{cvs['id']}/edges",
            json={
                "expected_rev": deleted.json()["working_rev"],
                "edges": [
                    {
                        "src_ref": f"{cvs['id']}@HEAD:m_a",
                        "dst_ref": f"{cvs['id']}@HEAD:m_b",
                        "relation": "depends_on",
                    }
                ],
            },
        ).json()
        archived_b = client.post(
            f"/api/canvases/{cvs['id']}/nodes",
            json={
                "expected_rev": relinked["working_rev"],
                "node_id": "m_b",
                "kind": "module",
                "title": "Mod B",
                "status": "archived",
            },
        )
        assert archived_b.status_code == 200
        lint = run_epistemic_lint(app.state.memcanvas.workspace, "human", cvs["id"])
        assert not any(f["code"] == "DANGLING_EDGE" for f in lint["findings"])


def test_mcp_six_tool_parity_import_compact_delete_search_and_structured_errors(
    tmp_path: Path,
) -> None:
    mcp = MemCanvasMCPServer.from_workspace_dir(tmp_path / "mcp_ws")
    assert len(mcp.tool_definitions()) == 10

    # Create sub-canvas, populate, and pack
    mcp.call_tool(
        "memcanvas_mutate",
        {
            "canvas_id": "sub_auth",
            "create_canvas_title": "Auth Service",
            "upsert_nodes": [
                {"node_id": "m_jwt", "kind": "module", "title": "JWT Signer", "content": "RS256"}
            ],
        },
    )
    packed = mcp.call_tool(
        "memcanvas_pack",
        {
            "canvas_id": "sub_auth",
            "purpose": "Auth v1",
            "exported_node_ids": ["m_jwt"],
        },
    )
    cap_id = packed["capsule"]["id"]

    # Create root canvas and import capsule via memcanvas_mutate
    imported = mcp.call_tool(
        "memcanvas_mutate",
        {
            "canvas_id": "root_arch",
            "create_canvas_title": "System Root",
            "import_capsule_id": cap_id,
            "import_node_id": "cap_auth",
        },
    )
    assert imported["imported_capsule"]["capsule_id"] == cap_id

    # Workspace overview includes hierarchy_edges and canvas_stats
    ov = mcp.call_tool("memcanvas_overview", {})
    assert len(ov["hierarchy_edges"]) == 1
    assert ov["hierarchy_edges"][0]["source_canvas_id"] == "sub_auth"
    assert "root_arch" in ov["canvas_stats"]

    # memcanvas_compile returns search_hits and inspected_node
    comp = mcp.call_tool(
        "memcanvas_compile",
        {
            "canvas_id": "sub_auth",
            "query": "RS256",
            "inspect_node_ref": "sub_auth@HEAD:m_jwt",
        },
    )
    assert any(h["node_id"] == "m_jwt" for h in comp.get("search_hits", []))
    assert comp["inspected_node"]["id"] == "m_jwt"

    # Compact cluster via memcanvas_mutate
    mcp.call_tool(
        "memcanvas_mutate",
        {
            "canvas_id": "root_arch",
            "upsert_nodes": [
                {"node_id": "m_a", "kind": "module", "title": "Feed API", "content": "GraphQL"},
                {"node_id": "m_b", "kind": "module", "title": "Feed Cache", "content": "Redis"},
            ],
            "link_edges": [{"src": "m_a", "dst": "m_b", "relation": "depends_on"}],
        },
    )
    compacted = mcp.call_tool(
        "memcanvas_mutate",
        {
            "canvas_id": "root_arch",
            "compact_node_ids": ["m_a", "m_b"],
            "compact_subcanvas_title": "Feed Subsystem",
        },
    )
    assert compacted["sub_canvas_title"] == "Feed Subsystem"

    # Structured MemCanvasError JSON returned on domain error (delete referenced sub_auth)
    err_resp = mcp.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {
                "name": "memcanvas_mutate",
                "arguments": {"canvas_id": "sub_auth", "delete_canvas": True},
            },
        }
    )
    assert err_resp is not None
    assert err_resp["result"]["isError"] is True
    err_payload = json.loads(err_resp["result"]["content"][0]["text"])
    assert err_payload["code"] == "SNAPSHOT_IN_USE"
    mcp.workspace.close()
