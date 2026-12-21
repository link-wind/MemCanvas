"""Regression tests for the desktop product's slim tool, runtime, and HTTP surfaces."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient
from memcanvas_server.app import create_app
from memcanvas_server.state import ServerState


def _git_init(repo: Path) -> None:
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)


def test_same_basename_central_workspaces_are_reopened_by_repo_path(tmp_path: Path) -> None:
    parent = tmp_path / "workspaces"
    first = tmp_path / "a" / "app"
    second = tmp_path / "b" / "app"
    for repo in (first, second):
        repo.mkdir(parents=True)
        _git_init(repo)
    state = ServerState(parent / "startup", workspaces_root=parent, allow_any_workspace=True)
    try:
        imported = [
            state.import_repo_workspace(repo, workspace_strategy="central")
            for repo in (first, second, first, second)
        ]
        left, right, left_again, right_again = imported
        assert Path(left["workspace_dir"]).name == "app"
        assert Path(right["workspace_dir"]).name.startswith("app-")
        assert left["workspace_dir"] != right["workspace_dir"]
        for original, reopened, repo in ((left, left_again, first), (right, right_again, second)):
            assert original["workspace_dir"] == reopened["workspace_dir"]
            assert original["init"]["canvas_id"] == reopened["init"]["canvas_id"]
            assert reopened["repo_root"] == str(repo.resolve())
    finally:
        state.close()


def test_product_imports_do_not_load_research_backends_or_sync_runtime() -> None:
    script = """
import sys
from importlib.util import find_spec
from memcanvas.compiler.context_compiler import ContextCompiler
from memcanvas_server.app import create_app
from memcanvas_mcp.server import MemCanvasMCPServer

assert not {"memcanvas_eval", "fastembed", "numpy", "sklearn", "umap"}.intersection(sys.modules)
assert find_spec("memcanvas.backends") is None
for module in ("llm", "gateway", "async_runtime", "agent_runtime", "toolsets"):
    assert find_spec("memcanvas.runtime." + module) is None
assert find_spec("memcanvas_server.toolsets") is None

"""
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_retired_routes_and_legacy_table_are_absent(tmp_path: Path) -> None:
    app = create_app(tmp_path / "workspace")
    legacy_paths = [
        ("POST", "/api/canvases/c/agent/run"),
        ("GET", "/api/canvases/c/agent/sessions"),
        ("GET", "/api/capsules/c"),
        ("GET", "/api/corpus/documents/d"),
        ("POST", "/api/corpus/arxiv"),
        ("GET", "/api/skills"),
        ("POST", "/api/skills"),
        ("DELETE", "/api/skills/s"),
        ("GET", "/api/workspace/worktrees"),
        ("GET", "/api/workspace/worktrees/r/merge-preview"),
        ("POST", "/api/workspace/worktrees/r/merge"),
        ("POST", "/api/workspace/worktrees/r/cleanup"),
    ]
    with TestClient(app) as client:
        for method, path in legacy_paths:
            assert client.request(method, path).status_code == 404
        assert client.get("/api/corpus/documents").json() == []
        assert client.get("/api/checkouts").json() == []
    with closing(sqlite3.connect(tmp_path / "workspace" / "memcanvas.db")) as db, db:
        rows = db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = {name for (name,) in rows}
        assert {"agent_runs", "agent_spans", "execution_checkouts"} <= tables
        assert "runs" not in tables
        db.execute("CREATE TABLE runs (id INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO runs VALUES (1)")
    with TestClient(create_app(tmp_path / "workspace")) as client:
        assert client.get("/api/workspace").is_success
    with closing(sqlite3.connect(tmp_path / "workspace" / "memcanvas.db")) as db, db:
        assert db.execute("SELECT id FROM runs").fetchone() == (1,)
