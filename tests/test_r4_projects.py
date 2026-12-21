import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from memcanvas.domain.errors import InvalidReferenceError
from memcanvas.engine.export_backup import create_workspace_backup_zip, restore_workspace_backup_zip
from memcanvas.storage.project_repo import TABLES
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_mcp.server import MemCanvasMCPServer
from memcanvas_server.app import create_app
from p4_workspace import CHECKOUT, git
from r4_fixture import copy_v05, hashes


def test_v05_all_rows_and_references(tmp_path):
    directory = tmp_path / "original"
    path = copy_v05(directory)
    before = hashes(path)
    assert len(before["canvases"]) == 2
    assert all(before[k] for k in (*TABLES, "working_edges", "working_nodes", "snapshots",
                                  "snapshot_nodes", "agent_runs", "orchestration_plans", "plan_node_runs"))
    for _ in range(2):
        with MemCanvasWorkspace(path) as ws:
            assert hashes(path) == before
            db = ws.store._conn
            item, = db.execute("SELECT * FROM projects")
            assert (item["name"], item["kind"], item["default_canvas_id"]) == (
                "original", "git", "cvs_legacy"
            )
            for table in TABLES:
                assert {row[0] for row in db.execute(f"SELECT project_id FROM {table}")} == {item["id"]}
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            tree, = db.execute("SELECT worktree_path FROM execution_checkouts").fetchone()
            assert Path(tree) == directory / "checkouts" / CHECKOUT
            assert git(Path(tree), "branch", "--show-current") == f"memcanvas/{CHECKOUT}"
            mcp = MemCanvasMCPServer(ws)
            assert mcp.call_tool("memcanvas_overview", {"project_id": item["id"]}) == (
                mcp.call_tool("memcanvas_overview", {"canvas_id": "cvs_legacy"})
            )
    with TestClient(create_app(directory)) as client:
        for route in ("canvases/cvs_legacy", "canvases/other", "plans/old_plan",
                      "agent/runs/old_run", "agent/sessions/old_chat"):
            assert client.get("/api/" + route).is_success
        assert hashes(path) == before


def test_atomic_failure_rolls_back_ddl_and_data(tmp_path):
    path = copy_v05(tmp_path / "broken")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TRIGGER stop_backfill BEFORE UPDATE ON execution_checkouts
                      BEGIN SELECT RAISE(ABORT,'fail last backfill'); END""")
    before = hashes(path)
    with pytest.raises(sqlite3.IntegrityError, match="fail last backfill"):
        MemCanvasWorkspace(path)
    assert hashes(path) == before
    with closing(sqlite3.connect(path)) as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='projects'").fetchone()
        for table in TABLES:
            assert "project_id" not in {r[1] for r in db.execute(f"PRAGMA table_info({table})")}


def test_projects_and_mcp(tmp_path):
    app = create_app(tmp_path / "workspace")
    with TestClient(app) as client:
        state = app.state.memcanvas
        ws = state.workspace
        db = ws.store._conn
        mcp = MemCanvasMCPServer(ws)
        for tool in mcp.tool_definitions():
            assert "project_id" in tool["inputSchema"]["properties"]
        a, = client.get("/api/projects").json()
        assert a["default_canvas_id"] is None
        a = client.post(f"/api/projects/{a['id']}/switch").json()
        folder = tmp_path / "plain"
        folder.mkdir()
        b = client.post("/api/projects", json={"root_path": str(folder)}).json()
        assert client.post("/api/projects", json={"root_path": str(folder)}).json() == b
        assert b["kind"] == "folder" and list(folder.iterdir()) == []
        pid, cid = b["id"], b["default_canvas_id"]
        base = "/api/projects/" + pid
        home = client.post(base + "/bot-home").json()
        assert home["canvas_id"] == cid
        assert len(client.get(base + "/sessions").json()) == 1
        assert client.get(base + "/sessions").json() == client.get(f"/api/canvases/{cid}/sessions").json()
        assert client.post(base + "/tasks", json={"goal": "只读检查"}).is_success
        assert len(client.get(base + "/tasks").json()) == 1
        assert client.get(f"/api/projects/{a['id']}/tasks").json() == []
        assert client.post(base + "/canvases", json={"title": "extra"}).is_success
        assert len(client.get(base + "/canvases").json()) == 2
        assert client.get(f"/api/canvases/{cid}", headers={"X-MemCanvas-Project": a["id"]}).status_code == 409
        for table in TABLES[:-1]:
            key = "id" if table == "canvases" else "canvas_id"
            assert db.execute(f"SELECT project_id FROM {table} WHERE {key}=?", (cid,)).fetchone()[0] == pid
        rev = 0
        for status in ("pending", "rejected", "accepted", "superseded"):
            with ws.store.transaction():
                db.execute("""INSERT INTO memory_candidates
                    (id,canvas_id,kind,title,content,status,accepted_node_id,created_at,updated_at)
                    VALUES (?,?,'decision',?,?,?,?,'2026','2026')""",
                    (status, cid, status, status, "accepted" if status == "superseded" else status, status))
            _, rev = ws.canvas.upsert_node(
                "human", cid, node_id=status, expected_rev=rev, title="policy " + status,
                content="policy " + status, kind="decision",
                metadata={"candidate_id": status, "superseded": status == "superseded"},
            )
        ws.canvas.commit_snapshot("human", cid, expected_rev=rev)
        assert state.hub.replay(state.hub.current_rev - 1)[0].project_id == pid
        desktop = client.get(base + "/memory").json()
        assert [n["id"] for n in desktop["nodes"]] == ["accepted"]
        for name, kwargs in (("overview", {}), ("compile", {"query": "policy"})):
            def lookup(**args):
                return mcp.call_tool("memcanvas_" + name, {**kwargs, **args})
            result = lookup(project_id=pid)
            legacy = lookup(canvas_id=cid)
            combined = lookup(canvas_id=cid, project_id=pid)
            if name == "compile":
                assert result["report"]["cache_hit"] is False
                assert legacy["report"]["cache_hit"] is combined["report"]["cache_hit"] is True
                assert legacy == combined == {
                    **result, "report": {**result["report"], "cache_hit": True},
                }
                assert "policy accepted" in str(result)
            else:
                assert result == legacy == combined
                assert [n["id"] for n in result["nodes"]] == ["accepted"]
                assert result["canvas"]["latest_version"] == desktop["canvas"]["latest_version"] == 1
            for bad in ("pending", "rejected", "superseded"):
                assert "policy " + bad not in str(result)
            with pytest.raises(InvalidReferenceError):
                lookup(project_id=a["id"], canvas_id=cid)
        mcp.call_tool("memcanvas_memory", {"project_id": pid, "action": "replace", "content": "B only"})
        assert "B only" not in mcp.call_tool("memcanvas_memory", {"project_id": a["id"], "action": "read"})["content"]


def test_restore_checks_project_trigger_body_not_only_name(tmp_path):
    source = tmp_path / "source"
    with MemCanvasWorkspace(source / "memcanvas.db") as ws:
        ws.canvas.create_canvas("human", "Original")
        valid = create_workspace_backup_zip(ws, source)
        with ws.store.transaction() as db:
            db.execute("DROP TRIGGER project_canvas_insert")
            db.execute("""CREATE TRIGGER project_canvas_insert AFTER INSERT ON canvases
                          BEGIN SELECT 1; END""")
        altered = create_workspace_backup_zip(ws, source)
    assert restore_workspace_backup_zip(valid, tmp_path / "valid")["canvas_count"] == 1
    with pytest.raises(InvalidReferenceError, match="not a MemCanvas database"):
        restore_workspace_backup_zip(altered, tmp_path / "altered")
    assert not (tmp_path / "altered").exists()
