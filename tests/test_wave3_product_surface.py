"""Regression tests for the desktop product's slim tool, runtime, and HTTP surfaces."""

from __future__ import annotations

import asyncio
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient
from memcanvas.domain.models import DocChunk, Document
from memcanvas.runtime import ChatMessage, LLMResponse, ToolSpec
from memcanvas_mcp.server import MemCanvasMCPServer
from memcanvas_server.app import create_app
from memcanvas_server.state import ServerState


class _RecordingProvider:
    model = "recording"

    def __init__(self) -> None:
        self.tools: dict[str, ToolSpec] = {}

    def generate(
        self, messages: list[ChatMessage], tools: list[ToolSpec], *, temperature: float = 0.0
    ) -> LLMResponse:
        self.tools = {tool.name: tool for tool in tools}
        return LLMResponse(content="Done.")


def _git_init(repo: Path) -> None:
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)


def test_architect_toolset_follows_binding_and_corpus(tmp_path: Path) -> None:
    state = ServerState(tmp_path / "workspace")
    ws = state.workspace
    canvas = ws.canvas.create_canvas("creator", "Main canvas")
    sibling = ws.canvas.create_canvas("creator", "Sibling canvas")
    folder = tmp_path / "project"
    folder.mkdir()

    async def advertised_tools() -> dict[str, ToolSpec]:
        provider = _RecordingProvider()
        run_id = state.run_manager.start_run(
            canvas_id=canvas.id, actor_id="human", prompt="Inspect", model=provider.model,
            provider_override=provider,
        )
        async for _ in state.run_manager.subscribe(run_id):
            pass
        assert ws.runs.get_run(run_id).status == "completed"
        return provider.tools

    try:
        unbound = asyncio.run(advertised_tools())
        assert set(unbound) == {
            "inspect", "pack_canvas", "import_capsule", "get_canvas_overview", "create_canvas",
            "mutate_graph", "trace_impact", "search_github", "fetch_webpage",
            "remember_preference", "ask_user",
        }
        # A metadata row without indexed chunks cannot be searched.
        doc = Document(id="notes", title="Project notes")
        ws.store.save_document(doc, [])
        assert "search_corpus" not in asyncio.run(advertised_tools())
        state.bind_repo(folder)
        folder_tools = asyncio.run(advertised_tools())
        assert folder_tools.keys() - unbound.keys() == {
            "list_repo_files", "read_repo_file", "search_repo_code",
        }
        _git_init(folder)
        repo_tools = asyncio.run(advertised_tools())
        assert repo_tools.keys() - folder_tools.keys() == {"sync_drift"}
        ws.store.save_document(doc, [DocChunk(doc_id=doc.id, chunk_id="c1", text="Indexed note")])
        assert asyncio.run(advertised_tools()).keys() - repo_tools.keys() == {"search_corpus"}

        overview = MemCanvasMCPServer(ws).call_tool("memcanvas_overview", {"canvas_id": canvas.id})
        assert {entry["id"] for entry in overview["canvases"]} == {canvas.id, sibling.id}
        assert ws.store.list_accessible_canvas_ids("human") == []
        assert ws.store.list_accessible_canvas_ids("mcp_agent") == []
        assert not ws.scope.has_role("mcp_agent", canvas.id, "admin")
    finally:
        state.close()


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
from memcanvas.backends import MemCanvasBackend
from memcanvas.compiler.context_compiler import ContextCompiler
from memcanvas_server.app import create_app

baseline_modules = {
    f"memcanvas.backends.{module}"
    for module in (
        "amem_backend", "dense_rag_backend", "filesystem_backend", "flat_graph_backend",
        "long_context_backend", "raptor_backend", "retrieval",
    )
}
assert not baseline_modules.intersection(sys.modules)
assert "memcanvas.runtime.agent_runtime" not in sys.modules

from memcanvas.backends import (
    AMemBackend, DenseRAGBackend, FilesystemBackend, FlatGraphBackend, LongContextBackend,
    RAPTORBackend,
)
from memcanvas.runtime import AgentRuntime
from memcanvas.runtime.agent_runtime import AgentRuntime as LegacyAgentRuntime
assert FlatGraphBackend.__module__ == "memcanvas.backends.flat_graph_backend"
assert baseline_modules <= sys.modules.keys()
assert AgentRuntime is LegacyAgentRuntime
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
    with closing(sqlite3.connect(tmp_path / "workspace" / "memcanvas.db")) as db, db:
        rows = db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = {name for (name,) in rows}
        assert {"agent_runs", "agent_spans"} <= tables
        assert "runs" not in tables
        db.execute("CREATE TABLE runs (id INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO runs VALUES (1)")
    with TestClient(create_app(tmp_path / "workspace")) as client:
        assert client.get("/api/workspace").is_success
    with closing(sqlite3.connect(tmp_path / "workspace" / "memcanvas.db")) as db, db:
        assert db.execute("SELECT id FROM runs").fetchone() == (1,)
