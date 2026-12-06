"""End-to-end tests for universal multimodal nodes, attachments, code drift, skills, and APIs."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient
from memcanvas.domain.models import Attachment
from memcanvas.engine.artifacts import check_code_ref_drift, compute_code_ref_fingerprint
from memcanvas.runtime.skills import get_skill, list_skills
from memcanvas.runtime.toolsets import build_epistemic_canvas_tools, run_epistemic_lint
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_mcp.server import MemCanvasMCPServer
from memcanvas_server.app import create_app
from memcanvas_server.toolsets import build_desktop_acquisition_tools


def test_universal_nodes_attachments_and_snapshot_roundtrip(tmp_path: Path) -> None:
    src_file = tmp_path / "player.ts"
    src_file.write_text("export function play() {\n  return 'ok';\n}\n", encoding="utf-8")
    digest, excerpt, total = compute_code_ref_fingerprint(src_file, 1, 3)
    assert total == 3
    assert "export function play" in excerpt

    ws = MemCanvasWorkspace(tmp_path / "memcanvas.db")
    cvs = ws.canvas.create_canvas("human", "App Arch", canvas_id="app_arch")

    mod, rev = ws.canvas.upsert_node(
        "human",
        cvs.id,
        expected_rev=0,
        node_id="m_player",
        kind="module",
        title="Unified Playback Engine",
        progress="building",
    )
    assert mod.kind == "module"
    assert mod.progress == "building"

    art, rev = ws.canvas.upsert_node(
        "human",
        cvs.id,
        expected_rev=rev,
        node_id="art_code",
        kind="artifact",
        title="player.ts",
        progress="verified",
        attachments=[
            Attachment(
                id="att_player",
                type="code_ref",
                title="player.ts",
                uri=str(src_file),
                line_start=1,
                line_end=3,
                sha256=digest,
                excerpt=excerpt,
            )
        ],
    )
    assert len(art.attachments) == 1
    assert art.attachments[0].sha256 == digest

    # Edge with new universal relation "implements"
    edge, rev = ws.canvas.link_nodes(
        "human",
        cvs.id,
        expected_rev=rev,
        src_ref="app_arch@HEAD:art_code",
        dst_ref="app_arch@HEAD:m_player",
        relation="implements",
        rationale="Core player implementation",
    )
    assert edge.relation == "implements"

    # Snapshot preserves progress & attachments
    snap, _ = ws.store.commit_snapshot(cvs.id, expected_rev=rev, commit_msg="v1")
    snap_nodes = {n.id: n for n in snap.nodes}
    assert snap_nodes["m_player"].progress == "building"
    assert snap_nodes["art_code"].attachments[0].sha256 == digest

    # Compiler surfaces progress and attachment tags
    compiled = ws.compiler.compile("human", cvs.id, query="player.ts", token_budget=1200)
    assert "progress=verified" in compiled.text
    assert "att:code_ref=" in compiled.text
    ws.close()


def test_legacy_sqlite_migration_adds_progress_and_attachments(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE canvases (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
            working_rev INTEGER NOT NULL DEFAULT 0, latest_version INTEGER NOT NULL DEFAULT 0,
            owner_scope TEXT NOT NULL DEFAULT 'default',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE working_nodes (
            canvas_id TEXT NOT NULL, id TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
            content TEXT NOT NULL DEFAULT '', source_ref TEXT,
            status TEXT NOT NULL DEFAULT 'active',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            PRIMARY KEY (canvas_id, id)
        );
        CREATE TABLE snapshot_nodes (
            canvas_id TEXT NOT NULL, version INTEGER NOT NULL, id TEXT NOT NULL, kind TEXT NOT NULL,
            title TEXT NOT NULL, content TEXT NOT NULL DEFAULT '', source_ref TEXT,
            status TEXT NOT NULL DEFAULT 'active', metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            PRIMARY KEY (canvas_id, version, id)
        );
        """
    )
    conn.commit()
    conn.close()

    ws = MemCanvasWorkspace(db_path)
    cvs = ws.canvas.create_canvas("human", "Migrated", canvas_id="mig")
    node, _ = ws.canvas.upsert_node(
        "human",
        cvs.id,
        expected_rev=0,
        kind="artifact",
        title="Chart",
        progress="verified",
        attachments=[Attachment(type="image", title="fig1.png", uri="artifacts/fig1.png")],
    )
    loaded = ws.store.get_working_node(cvs.id, node.id)
    assert loaded.progress == "verified"
    assert loaded.attachments[0].uri == "artifacts/fig1.png"
    ws.close()


def test_code_ref_drift_detection_and_mcp_mutate_attachments(tmp_path: Path) -> None:
    script = tmp_path / "train.py"
    script.write_text("lr = 1e-4\nepochs = 3\n", encoding="utf-8")

    mcp = MemCanvasMCPServer.from_workspace_dir(tmp_path)
    res = mcp.call_tool(
        "memcanvas_mutate",
        {
            "canvas_id": "exp_ablation",
            "create_canvas_title": "Ablation Experiments",
            "upsert_nodes": [
                {
                    "temp_id": "$code",
                    "kind": "artifact",
                    "title": "train.py",
                    "progress": "verified",
                    "attachments": [
                        {
                            "type": "code_ref",
                            "title": "train.py",
                            "uri": str(script),
                            "line_start": 1,
                            "line_end": 2,
                        }
                    ],
                },
                {
                    "temp_id": "$plot",
                    "kind": "artifact",
                    "title": "ablation_curve.png",
                    "progress": "verified",
                    "attachments": [
                        {
                            "type": "image",
                            "title": "ablation_curve.png",
                            "uri": "artifacts/ablation_curve.png",
                        }
                    ],
                },
            ],
            "link_edges": [
                {
                    "src": "$code",
                    "dst": "$plot",
                    "relation": "depends_on",
                    "rationale": "Curve is generated from train.py hyperparameters",
                }
            ],
        },
    )
    code_node_id = res["temp_id_map"]["$code"]
    lint_ok = run_epistemic_lint(mcp.workspace, "mcp_agent", "exp_ablation", base_dir=tmp_path)
    assert lint_ok["stale_artifact_node_ids"] == []

    # Modify script on disk -> triggers STALE_CODE_REF!
    script.write_text("lr = 5e-4\nepochs = 10\n", encoding="utf-8")
    lint_stale = run_epistemic_lint(mcp.workspace, "mcp_agent", "exp_ablation", base_dir=tmp_path)
    assert code_node_id in lint_stale["stale_artifact_node_ids"]
    assert any(f["code"] == "STALE_CODE_REF" for f in lint_stale["findings"])

    # Trace impact immediately flags the downstream experiment curve artifact!
    impact = mcp.call_tool(
        "memcanvas_trace_impact",
        {"canvas_id": "exp_ablation", "node_id": code_node_id},
    )
    assert res["temp_id_map"]["$plot"] in impact["affected_node_ids"]

    # Remove file on disk -> triggers MISSING_CODE_REF
    script.unlink()
    node = mcp.workspace.store.get_working_node("exp_ablation", code_node_id)
    assert check_code_ref_drift(node.attachments[0], base_dir=tmp_path)["status"] == "missing"
    mcp.workspace.close()


def test_composable_skills_builtin_and_workspace_custom(tmp_path: Path) -> None:
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    (skills_dir / "mobile-release.md").write_text(
        "# Mobile Release Checklist\n"
        "Custom workspace playbook for iOS/Android releases.\n"
        "- Sign build\n",
        encoding="utf-8",
    )

    skills = list_skills(tmp_path)
    ids = {s.id for s in skills}
    assert {"progressive-engineering", "research-experiment", "general-project"} <= ids
    assert "ws:mobile-release" in ids

    custom = get_skill("ws:mobile-release", tmp_path)
    assert custom is not None
    assert custom.name == "Mobile Release Checklist"
    assert custom.source == "workspace"


def test_server_artifacts_upload_preview_code_lint_skills_and_media_demo(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    with TestClient(app) as client:
        # 1. Seed multimodal media app demo
        seeded = client.post("/api/demo/seed?template=media_app").json()
        assert seeded["default_canvas_id"] == "media_app_arch"

        # 2. List skills
        skills = client.get("/api/skills").json()
        assert len(skills) >= 3

        # 3. List and serve seeded hosted artifacts (SVG + HTML + TS)
        artifacts = client.get("/api/artifacts").json()
        names = {a["name"] for a in artifacts}
        expected_names = {
            "player_ui_mockup.svg",
            "mini_player_preview.html",
            "playback_controller.ts",
        }
        assert expected_names <= names

        svg_resp = client.get("/api/artifacts/raw/player_ui_mockup.svg")
        assert svg_resp.status_code == 200
        assert "<svg" in svg_resp.text

        html_resp = client.get("/api/artifacts/raw/mini_player_preview.html")
        assert html_resp.status_code == 200
        assert "sandbox" in html_resp.headers.get("content-security-policy", "")

        # 4. Path traversal rejected
        assert client.get("/api/artifacts/raw/../../etc/passwd").status_code == 404

        # 5. Upload a new artifact and attach it to a node
        upload = client.post(
            "/api/artifacts/upload",
            files={"file": ("wireframe.svg", b"<svg></svg>", "image/svg+xml")},
        ).json()
        assert upload["type"] == "image"
        assert upload["uri"].startswith("artifacts/")

        arch = client.get("/api/canvases/media_app_arch").json()
        rev = arch["canvas"]["working_rev"]
        attached = client.post(
            "/api/canvases/media_app_arch/nodes/m_ui_layer/attachments",
            json={
                "expected_rev": rev,
                "attachment": {
                    "type": "image",
                    "title": "wireframe.svg",
                    "uri": upload["uri"],
                    "mime_type": upload["mime_type"],
                    "sha256": upload["sha256"],
                },
            },
        ).json()
        att_id = attached["attachment"]["id"]
        assert any(a["id"] == att_id for a in attached["node"]["attachments"])

        # 6. Detach works cleanly
        detached = client.delete(
            f"/api/canvases/media_app_arch/nodes/m_ui_layer/attachments/{att_id}",
            params={"expected_rev": attached["working_rev"]},
        ).json()
        assert not any(a["id"] == att_id for a in detached["node"]["attachments"])

        # 7. Code preview & drift detection on playback_controller.ts
        eng = client.get("/api/canvases/media_playback_engine").json()
        code_node = next(n for n in eng["nodes"] if n["id"] == "n_code_controller")
        code_att = code_node["attachments"][0]
        preview = client.post(
            "/api/attachments/code-preview",
            json={
                "uri": code_att["uri"],
                "line_start": code_att["line_start"],
                "line_end": code_att["line_end"],
                "expected_sha256": code_att["sha256"],
            },
        ).json()
        assert preview["exists"] is True
        assert preview["drift_status"] == "ok"
        assert "UnifiedPlaybackController" in preview["content"]

        # Mutate the source file -> live lint endpoint catches STALE_CODE_REF!
        (tmp_path / "artifacts" / "playback_controller.ts").write_text(
            "// edited on disk\nexport class UnifiedPlaybackController {}\n",
            encoding="utf-8",
        )
        lint = client.get("/api/canvases/media_playback_engine/lint").json()
        assert "n_code_controller" in lint["stale_artifact_node_ids"]
        assert any(f["code"] == "STALE_CODE_REF" for f in lint["findings"])

        # 8. Agent desktop attach_artifact tool writes HTML mockup directly onto node
        state = app.state.memcanvas
        tools = {t.spec.name: t for t in build_desktop_acquisition_tools(state)}
        assert "search_github" in tools
        assert "attach_artifact" in tools
        epistemic_tools = {t.spec.name: t for t in build_epistemic_canvas_tools(state.workspace)}
        assert "mutate_graph" in epistemic_tools

        res = tools["attach_artifact"].handler(
            "human",
            {
                "canvas_id": "media_app_arch",
                "node_id": "m_cache_sync",
                "type": "html",
                "title": "缓存状态监控原型",
                "filename": "cache_monitor.html",
                "content_text": "<html><body><h1>Cache Monitor</h1></body></html>",
            },
        )
        assert res["attachment"]["uri"].startswith("artifacts/cache_monitor")
        assert (tmp_path / res["attachment"]["uri"]).exists()
        assert json.loads(json.dumps(res))["node_id"] == "m_cache_sync"
