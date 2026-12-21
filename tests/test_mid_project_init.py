"""Mid-project `.memcanvas/` initialization tests (CLI, deep scan, server import-repo, MCP)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import networkx as nx
import pytest
from fastapi.testclient import TestClient
from memcanvas import cli as memcanvas_cli
from memcanvas.engine.repo_sync import find_project_workspace, scan_repository
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_mcp import MemCanvasMCPServer
from memcanvas_mcp.cli import resolve_default_workspace
from memcanvas_server import create_app
from memcanvas_server import main as server_main


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    ).stdout.strip()


def _make_mid_dev_repo(repo: Path) -> Path:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "--initial-branch=main")
    _git(repo, "config", "user.name", "Dev User")
    _git(repo, "config", "user.email", "dev@example.com")

    (repo / "README.md").write_text(
        "# Billing Service\n\nHandles checkout invoicing and webhook verification.\n",
        encoding="utf-8",
    )
    (repo / "CLAUDE.md").write_text("# Conventions\nUse strict typing.\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "billing-service"\nversion = "0.4.0"\n', encoding="utf-8"
    )
    for rel, content in (
        (
            "src/auth/tokens.py",
            "class TokenVerifier:\n    def verify(self, raw: str) -> bool:\n        return True\n",
        ),
        (
            "src/db/ledger.py",
            "class LedgerStore:\n    def record(self, amount: int) -> None:\n        pass\n",
        ),
        (
            "src/api/routes.py",
            "from src.auth.tokens import TokenVerifier\n"
            "from src.db.ledger import LedgerStore\n\n"
            "def charge_endpoint() -> bool:\n"
            "    LedgerStore().record(100)\n"
            "    return TokenVerifier().verify('tok')\n",
        ),
    ):
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    _git(repo, "add", "--all")
    _git(repo, "commit", "-m", "feat: add checkout api and ledger")
    # Simulate active mid-development WIP edit
    (repo / "src" / "api" / "wip_retry.py").write_text(
        "def retry_webhook() -> None:\n    pass\n", encoding="utf-8"
    )
    return repo.resolve()


def test_cli_init_status_drift_in_repo_dot_memcanvas(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _make_mid_dev_repo(tmp_path / "billing-service")

    memcanvas_cli.main(["init", str(repo), "--json"])
    payload = json.loads(capsys.readouterr().out)

    ws_dir = repo / ".memcanvas"
    assert Path(payload["workspace_dir"]) == ws_dir
    assert payload["effective_mode"] == "existing"
    assert (ws_dir / ".gitignore").is_file()
    assert (ws_dir / "memcanvas.db").is_file()
    assert (ws_dir / "MEMORY.md").is_file()
    assert "Billing Service" in (ws_dir / "MEMORY.md").read_text(encoding="utf-8") or (
        "billing-service" in (ws_dir / "MEMORY.md").read_text(encoding="utf-8")
    )
    assert "CLAUDE.md" in (ws_dir / "MEMORY.md").read_text(encoding="utf-8")

    # `.memcanvas/` must NEVER pollute git status!
    porcelain = _git(repo, "status", "--porcelain")
    assert ".memcanvas" not in porcelain
    assert "src/api/wip_retry.py" in porcelain

    # Standard `src/` sub-modules expanded instead of collapsed into a single `src` node
    module_paths = {m["path"] for m in payload["scan"]["modules"]}
    assert {"src/api", "src/auth", "src/db"} <= module_paths

    # Real cross-module acyclic depends_on edges + symbols extracted
    cid = payload["canvas_id"]
    with MemCanvasWorkspace(ws_dir / "memcanvas.db") as ws:
        nodes = ws.store.list_working_nodes(cid)
        edges = ws.store.list_working_edges(cid)
        by_title = {n.title: n for n in nodes}
        assert "TokenVerifier" in by_title["src/auth"].content
        assert "charge_endpoint" in by_title["src/api"].content
        assert "Handles checkout invoicing" in by_title["billing-service"].content

        edge_pairs = {
            (e.src_ref.rsplit(":", 1)[-1], e.dst_ref.rsplit(":", 1)[-1], e.relation)
            for e in edges
        }
        assert (by_title["src/api"].id, by_title["src/auth"].id, "depends_on") in edge_pairs
        assert (by_title["src/api"].id, by_title["src/db"].id, "depends_on") in edge_pairs

        graph = nx.DiGraph()
        graph.add_nodes_from(n.id for n in nodes)
        graph.add_edges_from((s, d) for s, d, _ in edge_pairs)
        assert nx.is_directed_acyclic_graph(graph)

    assert payload["lint"]["findings"] == []
    assert "src/api" in payload["suggested_onboarding_prompt"]
    assert "1 uncommitted" in payload["suggested_onboarding_prompt"]

    # Idempotent second init does not duplicate nodes or create extra canvas
    memcanvas_cli.main(["init", str(repo), "--json"])
    again = json.loads(capsys.readouterr().out)
    assert again["canvas_id"] == cid
    assert again["seeded_node_ids"] == []

    # `memcanvas status` & `memcanvas drift` discover `.memcanvas/` from nested subdirs
    nested = repo / "src" / "api"
    assert find_project_workspace(nested) == ws_dir
    memcanvas_cli.main(["status", str(nested), "--json"])
    status = json.loads(capsys.readouterr().out)
    assert status["repo_root"] == str(repo)
    assert status["canvases"][0]["id"] == cid

    (repo / "src" / "auth" / "tokens.py").write_text(
        "class TokenVerifier:\n    def verify(self, raw: str) -> bool:\n        return False\n",
        encoding="utf-8",
    )
    memcanvas_cli.main(["drift", str(nested), "--json"])
    drift = json.loads(capsys.readouterr().out)
    assert drift["reports"][0]["has_drift"] is True
    assert len(drift["reports"][0]["stale_items"]) == 1


def test_single_package_src_layout_expands_submodules(tmp_path: Path) -> None:
    repo = tmp_path / "pypkg"
    for rel in (
        "src/my_pkg/__init__.py",
        "src/my_pkg/api/server.py",
        "src/my_pkg/core/engine.py",
        "src/my_pkg/storage/db.py",
    ):
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("x = 1\n", encoding="utf-8")

    scan = scan_repository(repo)
    paths = {m["path"] for m in scan["modules"]}
    assert {"src/my_pkg/api", "src/my_pkg/core", "src/my_pkg/storage"} <= paths


def test_server_import_repo_auto_open_and_loopback_dev_unlock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws_root = tmp_path / "central_ws"
    repo = _make_mid_dev_repo(tmp_path / "code" / "billing-service")
    app = create_app(ws_root / "default", workspaces_root=ws_root, allow_any_workspace=True)

    with TestClient(app) as client:
        imported = client.post(
            "/api/workspace/import-repo",
            json={"repo_root": str(repo), "workspace_strategy": "in_repo"},
        )
        assert imported.status_code == 200, imported.text
        body = imported.json()
        assert body["workspace_dir"] == str(repo / ".memcanvas")
        assert body["name"] == "billing-service"
        assert body["repo_root"] == str(repo)
        assert body["init"]["effective_mode"] == "existing"
        assert len(body["init"]["seeded_node_ids"]) >= 4
        assert body["init"]["suggested_onboarding_prompt"]
        # `.memcanvas/` stays ignored by Git
        assert ".memcanvas" not in _git(repo, "status", "--porcelain")

        # Switch away then re-open by passing the repo root directly -> auto-resolves `.memcanvas`
        client.post("/api/workspace/open", json={"workspace_dir": str(ws_root / "default")})
        reopen = client.post("/api/workspace/open", json={"workspace_dir": str(repo)})
        assert reopen.status_code == 200
        assert reopen.json()["workspace_dir"] == str(repo / ".memcanvas")
        assert reopen.json()["name"] == "billing-service"

    # Loopback `--dev` without explicit workspaces_root enables allow_any_workspace
    for env_name in ("MEMCANVAS_ALLOW_ANY_WORKSPACE", "MEMCANVAS_WORKSPACES_ROOT"):
        monkeypatch.delenv(env_name, raising=False)
    monkeypatch.setattr(sys, "argv", ["memcanvas-server", "--dev"])
    create_mock = Mock(side_effect=SystemExit(0))
    monkeypatch.setattr(server_main, "create_app", create_mock)
    with pytest.raises(SystemExit):
        server_main.main()
    assert create_mock.call_args.kwargs["allow_any_workspace"] is True


def test_mcp_init_repo_and_dot_memcanvas_autodiscovery(tmp_path: Path) -> None:
    repo = _make_mid_dev_repo(tmp_path / "mcp-proj")
    ws_dir = repo / ".memcanvas"
    server = MemCanvasMCPServer.from_workspace_dir(ws_dir)
    try:
        res = server.call_tool("memcanvas_init_repo", {"repo_root": str(repo)})
        assert res["effective_mode"] == "existing"
        assert len(res["seeded_node_ids"]) >= 4
        assert (ws_dir / ".gitignore").is_file()
        assert ".memcanvas" not in _git(repo, "status", "--porcelain")
        assert resolve_default_workspace(repo / "src" / "auth") == ws_dir
    finally:
        server.workspace.close()


def test_docs_project_without_git_respects_root_ignore_patterns(tmp_path: Path) -> None:
    project = tmp_path / "notes"
    entries = {
        "PRD.md": "# Product plan\nRoadmap sentinel\n",
        "docs/draft.md": "Roadmap sentinel\n",
        "docs/approved/draft.md": "Roadmap sentinel\n",
        "draft.md": "Roadmap sentinel\n",
        "benchmarks/noise.py": "Roadmap sentinel\n",
        "experiments/noise.py": "Roadmap sentinel\n",
        "excluded/keep.md": "Roadmap sentinel\n",
        "docs/.pytest_cache/noise.py": "Roadmap sentinel\n",
        "docs/.ruff_cache/noise.py": "Roadmap sentinel\n",
        "docs/.mypy_cache/noise.py": "Roadmap sentinel\n",
        "docs/__pycache__/noise.py": "Roadmap sentinel\n",
        "docs/node_modules/noise.py": "Roadmap sentinel\n",
        "docs/dist/noise.py": "Roadmap sentinel\n",
        "docs/build/noise.py": "Roadmap sentinel\n",
        "docs/target/noise.py": "Roadmap sentinel\n",
        "docs/.venv/noise.py": "Roadmap sentinel\n",
        "docs/.memcanvas/noise.py": "Roadmap sentinel\n",
        ".gitignore": "!\n/docs/**/draft.md\n!docs/approved/draft.md\n"
        "benchmarks/\nexperiments/\nexcluded/\n!excluded/keep.md\n",
    }
    for name, content in entries.items():
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    expected_docs = {"PRD.md", "docs/approved/draft.md", "draft.md"}
    app = create_app(tmp_path / "workspace")
    with TestClient(app) as client:
        bound = client.post("/api/workspace/bind-repo", json={"repo_root": str(project)})
        assert bound.status_code == 200
        assert bound.json()["bound"] and bound.json()["is_git_repo"] is False
        initialized = client.post("/api/canvases/init-from-repo", json={})
        assert initialized.status_code == 200
        assert initialized.json()["effective_mode"] == "existing"

        imported = client.post("/api/workspace/import-repo", json={"repo_root": str(project)})
        assert imported.status_code == 200
        data = imported.json()
        assert data["bound"] and data["is_git_repo"] is False
        assert data["init"]["scan"]["scanned_file_count"] == len(expected_docs)
        assert set(data["init"]["scan"]["documents"]) == expected_docs
        assert data["init"]["scan"]["modules"] == []
        status = client.get("/api/workspace/repo-status").json()
        assert status["bound"] and status["is_git_repo"] is False
        assert status["branch"] == "" and status["dirty_files"] == []

def test_list_runs_reconciles_stale_running_and_sse_heartbeat(tmp_path: Path) -> None:
    from memcanvas.storage.run_repo import AgentRunRecord

    ws_dir = tmp_path / "ws"
    app = create_app(ws_dir, workspaces_root=tmp_path)
    with TestClient(app) as client:
        state = app.state.memcanvas
        cvs = state.workspace.canvas.create_canvas("human", "SSE")
        state.workspace.runs.create_run(
            AgentRunRecord(
                id="run_zombie_1",
                canvas_id=cvs.id,
                actor_id="human",
                model="test",
                prompt="hello",
                status="running",
                created_at="2026-12-07T08:00:00+00:00",
            )
        )
        resp = client.get(f"/api/canvases/{cvs.id}/agent/runs")
        assert resp.status_code == 200
        rows = resp.json()
        assert rows[0]["id"] == "run_zombie_1"
        assert rows[0]["status"] == "interrupted"
        assert rows[0]["terminated_reason"] == "interrupted"
