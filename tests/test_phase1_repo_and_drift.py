"""Phase 1 integration coverage for repo binding, drift sync, and MCP memory."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

import networkx as nx
import pytest
from fastapi.testclient import TestClient
from memcanvas.domain.models import Attachment
from memcanvas.engine.artifacts import default_allowed_code_roots, resolve_code_ref_path
from memcanvas.engine.repo_sync import (
    bind_workspace_repo,
    init_canvas_from_repo,
    read_workspace_meta,
    scan_repository,
)
from memcanvas.engine.lint import run_epistemic_lint
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_mcp.server import MemCanvasMCPServer
from memcanvas_server.app import create_app


def _git(repo: Path, *args: str, input_text: str | None = None) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        input=input_text,
        text=True,
        capture_output=True,
        check=True,
        timeout=5,
    )
    return result.stdout.strip()


def _write(repo: Path, relative_path: str, text: str) -> Path:
    path = repo / relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "allowed" / "sample"
    repo.mkdir(parents=True)
    _write(repo, "README.md", "# Sample repo\n")
    _write(repo, "pyproject.toml", '[project]\nname = "sample"\nversion = "0.1.0"\n')
    _write(repo, "packages/api/main.py", "value = 1\n")
    _write(repo, "apps/client/index.ts", "export const port = 3000;\n")
    _write(repo, "services/cache/main.go", "package main\n")
    _git(repo, "init", "--initial-branch=main")
    _git(repo, "add", ".")
    tree = _git(repo, "write-tree")
    baseline = _git(
        repo,
        "-c",
        "user.email=tests@example.invalid",
        "-c",
        "user.name=MemCanvas Tests",
        "commit-tree",
        tree,
        input_text="Fixture baseline\n",
    )
    _git(repo, "update-ref", "refs/heads/main", baseline)
    return repo.resolve()


def _bind(client: TestClient, repo: Path, **settings: Any) -> dict[str, Any]:
    response = client.post("/api/workspace/bind-repo", json={"repo_root": str(repo), **settings})
    assert response.status_code == 200, response.text
    return response.json()


def _initialize(client: TestClient, **options: Any) -> dict[str, Any]:
    response = client.post("/api/canvases/init-from-repo", json=options)
    assert response.status_code == 200, response.text
    return response.json()


def test_bind_repo_status_metadata_and_event(git_repo: Path) -> None:
    workspace_dir = git_repo.parent / "workspace"
    app = create_app(workspace_dir, workspaces_root=git_repo.parent)
    with TestClient(app) as client, client.websocket_connect("/ws/events") as events:
        assert client.get("/api/workspace/repo-status").json()["bound"] is False
        binding = _bind(
            client,
            git_repo,
            preferred_coding_agent="codex",
            auto_sync_drift_after_code_run=False,
            ignored_globs=["generated/**"],
        )
        assert binding["bound"] is True
        assert binding["is_git_repo"] is True
        repo = binding["repo"]
        assert repo == {
            "root": str(git_repo),
            "default_branch": "main",
            "preferred_coding_agent": "codex",
            "auto_sync_drift_after_code_run": False,
            "ignored_globs": ["generated/**"],
        }
        assert events.receive_json()["event_type"] == "workspace.repo_updated"
        assert client.get("/api/workspace").json()["repo"] == repo
        assert read_workspace_meta(workspace_dir)["schema_version"] == 2
        status = client.get("/api/workspace/repo-status").json()
        assert status["repo_root"] == str(git_repo)
        assert status["branch"] == "main"
        assert status["head_sha"] == _git(git_repo, "rev-parse", "HEAD")
        assert status["dirty_files"] == []
        assert status["stale_code_ref_count"] == status["missing_code_ref_count"] == 0

        unbound = client.post("/api/workspace/bind-repo", json={"repo_root": "  "})
        assert unbound.status_code == 200
        assert unbound.json()["bound"] is False
        event = events.receive_json()
        assert event["event_type"] == "workspace.repo_updated"
        assert event["payload"]["repo"] is None
        assert "repo" not in read_workspace_meta(workspace_dir)
        assert client.get("/api/workspace/repo-status").json()["repo_root"] is None


@pytest.mark.parametrize("allow_any", [False, True])
def test_bind_repo_server_root_boundary(tmp_path: Path, allow_any: bool) -> None:
    allowed = tmp_path / "allowed"
    app = create_app(allowed / "workspace", workspaces_root=allowed, allow_any_workspace=allow_any)
    outside = tmp_path / "outside"
    outside.mkdir()
    alias = allowed / "alias"
    alias.symlink_to(outside, target_is_directory=True)
    with TestClient(app) as client:
        for repo in (outside, alias):
            response = client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)})
            assert response.status_code == (200 if allow_any else 403)
            if allow_any:
                assert response.json()["repo_root"] == str(outside.resolve())
                assert response.json()["is_git_repo"] is False
        assert client.post("/api/workspace/bind-repo", json={"repo_root": "/"}).status_code == 403
        assert (
            client.post(
                "/api/workspace/bind-repo", json={"repo_root": str(allowed / "missing")}
            ).status_code
            == 404
        )
        if not allow_any:
            saved_workspace = allowed / "saved"
            bind_workspace_repo(saved_workspace, outside)
            assert (
                client.post(
                    "/api/workspace/open", json={"workspace_dir": str(saved_workspace)}
                ).status_code
                == 403
            )


def test_repo_relative_preview_and_runtime_mutate_lint(git_repo: Path) -> None:
    workspace_dir = git_repo.parent / "workspace"
    source = "packages/api/main.py"
    source_file = git_repo / source
    app = create_app(workspace_dir)
    with TestClient(app) as client:
        relative = client.post("/api/attachments/code-preview", json={"uri": source}).json()
        assert relative["exists"] is False
        assert (
            client.post(
                "/api/attachments/code-preview", json={"uri": source_file.as_uri()}
            ).status_code
            == 403
        )
        _bind(client, git_repo)

        preview = client.post("/api/attachments/code-preview", json={"uri": source + "#L1"}).json()
        assert preview["exists"] is True
        assert preview["content"] == "value = 1"
        ws = app.state.memcanvas.workspace
        mcp = MemCanvasMCPServer(ws, actor_id="human")
        mcp.call_tool(
            "memcanvas_mutate",
            {
                "canvas_id": "source",
                "create_canvas_title": "Source",
                "upsert_nodes": [
                    {
                        "node_id": "mod_source",
                        "kind": "module",
                        "title": "Source",
                        "attachments": [{"type": "code_ref", "title": "main.py", "uri": source}],
                    }
                ],
            },
        )
        att = ws.store.list_working_nodes("source")[0].attachments[0]
        assert att.sha256 == preview["sha256"]
        assert att.excerpt == "value = 1"

        source_file.write_text("value = 2\n", encoding="utf-8")
        lint = client.get("/api/canvases/source/lint").json()
        assert any(f["code"] == "STALE_CODE_REF" for f in lint["findings"])
        status = client.get("/api/workspace/repo-status", params={"canvas_id": "source"}).json()
        assert status["stale_code_ref_count"] == 1

        assert client.post("/api/workspace/bind-repo", json={"repo_root": None}).is_success
        assert (
            client.post("/api/attachments/code-preview", json={"uri": source}).json()["exists"]
            is False
        )
        lint = client.get("/api/canvases/source/lint").json()
        assert any(f["code"] == "MISSING_CODE_REF" for f in lint["findings"])


def test_path_precedence_missing_repo_files_and_confinement(git_repo: Path) -> None:
    workspace_dir = git_repo.parent / "workspace"
    bind_workspace_repo(workspace_dir, git_repo)
    _write(workspace_dir, "overlap.py", "workspace = True")
    _write(git_repo, "overlap.py", "workspace = False")
    _write(git_repo, "corpus/existing.py", "repo = True")
    outside = _write(git_repo.parent, "outside.py", "outside = True")
    (git_repo / "external.py").symlink_to(outside)
    roots = default_allowed_code_roots(workspace_dir)
    for uri, expected in (
        ("overlap.py", workspace_dir / "overlap.py"),
        ("missing.py", git_repo / "missing.py"),
        ("artifacts/missing.py", workspace_dir / "artifacts/missing.py"),
        ("corpus/missing.py", workspace_dir / "corpus/missing.py"),
        ("corpus/existing.py", git_repo / "corpus/existing.py"),
    ):
        assert resolve_code_ref_path(uri, base_dir=workspace_dir, allowed_roots=roots) == expected
    for uri in ("../outside.py", "external.py", outside.as_uri()):
        with pytest.raises(PermissionError):
            resolve_code_ref_path(uri, base_dir=workspace_dir, allowed_roots=roots)
    with pytest.raises(PermissionError):
        resolve_code_ref_path(
            "packages/api/main.py", base_dir=workspace_dir, allowed_roots=[workspace_dir]
        )


def test_repository_scan_is_deterministic_bounded_and_skips_ignored_paths(git_repo: Path) -> None:
    for folder in (
        ".git",
        "node_modules",
        ".venv",
        "dist",
        "build",
        "target",
        "__pycache__",
        ".cache",
        "experiments/runs",
        "workspaces",
        "generated",
    ):
        _write(git_repo, f"{folder}/noise.py", "noise")
    outside = _write(git_repo.parent, "outside.py", "noise")
    (git_repo / "escape.py").symlink_to(outside)
    (git_repo / "escape_dir").symlink_to(git_repo.parent, target_is_directory=True)

    ignored = ["generated/**"]
    scan = scan_repository(git_repo, ignored_globs=ignored)
    assert scan == scan_repository(git_repo, ignored_globs=ignored)
    assert scan["language_counts"] == {"Go": 1, "Python": 1, "TypeScript": 1}
    assert scan["scanned_file_count"] == 5
    assert [module["path"] for module in scan["modules"]] == [
        "apps/client",
        "packages/api",
        "services/cache",
    ]
    assert set(scan["manifests"]) == {"README.md", "pyproject.toml"}
    limited = scan_repository(git_repo, max_files=2, ignored_globs=ignored)
    assert limited["truncated"] is True
    assert limited["scanned_file_count"] == 2


def test_initialize_empty_repo_starter_canvas_and_memory(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    workspace_dir = tmp_path / "workspace"
    app = create_app(workspace_dir)
    with TestClient(app) as client:
        unbound = client.post("/api/canvases/init-from-repo", json={})
        assert unbound.status_code == 422
        assert unbound.json()["code"] == "INVALID_REFERENCE"
        _bind(client, empty)
        data = _initialize(client, title="Starter", actor_id="owner", write_agent_guides=True)
        ws = app.state.memcanvas.workspace
        canvas_id = data["canvas_id"]
        assert data["effective_mode"] == "new"
        assert ws.scope.has_role("owner", canvas_id, "admin")
        assert data["lint"]["findings"] == []
        assert {n.kind for n in ws.store.list_working_nodes(canvas_id)} == {
            "module",
            "decision",
            "evidence",
        }
        memory = workspace_dir / "MEMORY.md"
        assert "Project constraints" in memory.read_text(encoding="utf-8")
        assert (empty / ".mcp.json").is_file()
        assert str(workspace_dir.resolve()) in (empty / "MEMCANVAS.md").read_text(encoding="utf-8")
        memory.write_text("Retain this existing memory.\n", encoding="utf-8")
        again = _initialize(client, canvas_id=canvas_id, actor_id="owner")
        assert again["seeded_node_ids"] == []
        assert again["working_rev"] == data["working_rev"]
        assert memory.read_text(encoding="utf-8") == "Retain this existing memory.\n"


def test_initialize_existing_repo_hydrates_clean_graph_and_merges_guides(git_repo: Path) -> None:
    workspace_dir = git_repo.parent / "workspace"
    app = create_app(workspace_dir)
    _write(workspace_dir, "packages/api/main.py", "value = 'workspace copy'\n")
    original = {"mcpServers": {"other": {"command": "other"}}, "unrelated": {"enabled": True}}
    config = _write(git_repo, ".mcp.json", json.dumps(original))
    guide = _write(
        git_repo,
        "MEMCANVAS.md",
        "Before\n<!-- memcanvas:start -->\nOld\n<!-- memcanvas:end -->\nAfter\n",
    )
    with TestClient(app) as client:
        _bind(client, git_repo)
        data = _initialize(client, write_agent_guides=True)
        assert data["effective_mode"] == "existing"
        assert data["lint"]["findings"] == []
        canvas_id = data["canvas_id"]
        ws = app.state.memcanvas.workspace
        assert run_epistemic_lint(ws, "human", canvas_id)["findings"] == []
        nodes = ws.store.list_working_nodes(canvas_id)
        edges = ws.store.list_working_edges(canvas_id)
        graph = nx.DiGraph()
        graph.add_nodes_from(node.id for node in nodes)
        graph.add_edges_from(
            (edge.src_ref.rsplit(":", 1)[-1], edge.dst_ref.rsplit(":", 1)[-1]) for edge in edges
        )
        assert set(graph) == {node.id for node in nodes}
        assert nx.is_directed_acyclic_graph(graph)
        assert nx.is_weakly_connected(graph)
        refs = [a for node in nodes for a in node.attachments if a.type == "code_ref"]
        assert len(refs) == 5
        assert all(len(a.sha256 or "") == 64 and a.excerpt for a in refs)
        api_ref = next(n.attachments[0] for n in nodes if n.title == "packages/api")
        assert api_ref.uri == str(git_repo / "packages/api/main.py")
        assert api_ref.excerpt == "value = 1"
        assert any(n.kind == "reference" and n.attachments for n in nodes)
        assert data["compaction"]["active_node_count"] == len(nodes)

        merged = json.loads(config.read_text(encoding="utf-8"))
        assert merged["unrelated"] == original["unrelated"]
        assert merged["mcpServers"]["other"] == original["mcpServers"]["other"]
        assert merged["mcpServers"]["memcanvas"]["args"][-2:] == [
            "--workspace",
            str(workspace_dir.resolve()),
        ]
        assert set(data["written_guides"]) == {str(config), str(guide)}
        guide_content = guide.read_text(encoding="utf-8")
        assert guide_content.startswith("Before\n") and guide_content.endswith("\nAfter\n")
        for name in ("memcanvas_compile", "memcanvas_sync_drift", "memcanvas_mutate"):
            assert name in guide_content


def test_initialize_guides_invalid_json_has_no_side_effects(git_repo: Path) -> None:
    config = _write(git_repo, ".mcp.json", "broken{")
    app = create_app(git_repo.parent / "workspace")
    with TestClient(app) as client:
        _bind(client, git_repo)
        response = client.post("/api/canvases/init-from-repo", json={"write_agent_guides": True})
        assert response.status_code == 422
        assert response.json()["code"] == "INVALID_REFERENCE"
        assert config.read_text(encoding="utf-8") == "broken{"
        assert not (git_repo / "MEMCANVAS.md").exists()
        assert client.get("/api/canvases").json() == []


def test_sync_drift_analysis_git_and_optimistic_refresh(git_repo: Path) -> None:
    app = create_app(git_repo.parent / "workspace")
    with TestClient(app) as client:
        _bind(client, git_repo)
        init = _initialize(client)
        canvas_id = init["canvas_id"]
        sync_url = f"/api/canvases/{canvas_id}/sync-drift"
        ws = app.state.memcanvas.workspace
        nodes = {node.title: node for node in ws.store.list_working_nodes(canvas_id)}
        api = nodes["packages/api"]
        root = nodes[git_repo.name]
        source = "packages/api/main.py"
        missing = "services/cache/main.go"
        saved, rev = ws.canvas.upsert_node(
            "human",
            canvas_id,
            expected_rev=init["working_rev"],
            node_id=api.id,
            kind="module",
            title=api.title,
            progress="stale",
            attachments=api.attachments,
        )
        _write(git_repo, source, "value = 2\nsecond_line = True\n")
        (git_repo / missing).unlink()
        _git(git_repo, "add", "--update", missing)
        _write(git_repo, "new source.py", "new = True\n")

        result = client.post(sync_url, json={}).json()
        assert result["has_drift"] is True
        assert result["working_rev"] == rev
        (stale,) = result["stale_items"]
        assert stale["uri"] == source
        assert stale["node_id"] == api.id
        assert stale["expected_sha256"] == saved.attachments[0].sha256
        (missing_item,) = result["missing_items"]
        assert missing_item["uri"] == missing
        assert root.id in result["impact"]["affected_node_ids"]
        assert result["impact"]["affected_edge_ids"]
        assert {(item["path"], item["status"]) for item in result["tracked_dirty_files"]} == {
            (source, " M"),
            (missing, "D "),
        }
        assert result["untracked_repo_changes"] == [{"path": "new source.py", "status": "??"}]
        assert all(s in result["diff_stat"] for s in ("Unstaged", "Staged", source, missing))
        assert "new source.py" in result["suggested_sync_prompt"]
        status = client.get("/api/workspace/repo-status").json()
        assert (status["stale_code_ref_count"], status["missing_code_ref_count"]) == (1, 1)


        wrong_rev = client.post(
            sync_url,
            json={
                "action": "refresh_fingerprints",
                "expected_rev": rev - 1,
            },
        )
        assert wrong_rev.status_code == 409
        assert ws.store.get_canvas(canvas_id).working_rev == rev
        refreshed = client.post(
            sync_url,
            json={
                "action": "refresh_fingerprints",
                "expected_rev": rev,
                "mark_verified": True,
            },
        ).json()
        assert refreshed["updated_node_ids"] == [api.id]
        assert refreshed["working_rev"] == rev + 1
        assert refreshed["refreshed_attachment_count"] == 1
        assert refreshed["skipped_missing"] == [missing_item]
        node = next(node for node in ws.store.list_working_nodes(canvas_id) if node.id == api.id)
        assert node.progress == "verified"
        assert node.attachments[0].sha256 == stale["current_sha256"]
        assert node.attachments[0].excerpt == "value = 2\nsecond_line = True"
        assert node.attachments[0].metadata["total_lines"] == 2
        assert client.post(sync_url, json={}).json()["stale_items"] == []
        assert (
            client.post(
                sync_url,
                json={
                    "action": "refresh_fingerprints",
                    "node_ids": [api.id],
                    "expected_rev": rev + 1,
                },
            ).json()["working_rev"]
            == rev + 1
        )


def _mcp_call(server: MemCanvasMCPServer, name: str, **args: Any) -> dict[str, Any]:
    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": args},
        }
    )
    assert response is not None
    result = response["result"]
    assert result["isError"] is False, result["content"]
    return json.loads(result["content"][0]["text"])


def test_mcp_memory_and_markdown_resource(tmp_path: Path) -> None:
    with MemCanvasWorkspace(tmp_path / "custom.db") as ws:
        mcp = MemCanvasMCPServer(ws)
        assert mcp.workspace_dir == tmp_path.resolve()
        assert _mcp_call(mcp, "memcanvas_memory", action="read") == {"content": ""}
        appended = _mcp_call(
            mcp, "memcanvas_memory", action="append", category="Architecture", note="Keep  tests."
        )
        assert appended["saved"] is True
        assert Path(appended["path"]) == tmp_path / "MEMORY.md"
        duplicate = _mcp_call(
            mcp, "memcanvas_memory", action="append", category="Architecture", note="Keep tests."
        )
        assert duplicate["saved"] is False
        assert (
            "[Architecture] Keep tests."
            in _mcp_call(mcp, "memcanvas_memory", action="read")["content"]
        )
        content = "# Memory\n\nReplaced rules.\n"
        assert _mcp_call(mcp, "memcanvas_memory", action="replace", content=content)["saved"]
        uri = "memcanvas://workspace/memory"
        assert uri in {resource["uri"] for resource in mcp.resource_definitions()}
        resource = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "resources/read",
                "params": {"uri": uri},
            }
        )
        assert resource is not None
        assert resource["result"]["contents"] == [
            {"uri": uri, "mimeType": "text/markdown", "text": content.strip()}
        ]
        assert (tmp_path / "MEMORY.md").read_text(encoding="utf-8") == content


def test_mcp_sync_drift_selects_nodes_and_hydrates_untracked_refs(git_repo: Path) -> None:
    server = MemCanvasMCPServer.from_workspace_dir(git_repo.parent / "workspace")
    ws = server.workspace
    try:
        assert server.workspace_dir is not None
        bind_workspace_repo(server.workspace_dir, git_repo)
        data = init_canvas_from_repo(ws, server.workspace_dir, "human")
        canvas_id = data["canvas_id"]
        old_rev = data["working_rev"]
        node, rev = ws.canvas.upsert_node(
            "human",
            canvas_id,
            expected_rev=old_rev,
            kind="artifact",
            title="Untracked anchor",
            attachments=[
                Attachment(type="code_ref", title="README", uri="README.md", line_start=1),
                Attachment(type="code_ref", title="Missing", uri="missing.py"),
            ],
            progress="stale",
        )
        _write(git_repo, "packages/api/main.py", "value = 3\n")
        result = _mcp_call(server, "memcanvas_sync_drift", canvas_id=canvas_id)
        assert result["stale_items"][0]["uri"] == "packages/api/main.py"
        assert result["untracked_items"][0]["uri"] == "README.md"
        result = _mcp_call(
            server,
            "memcanvas_sync_drift",
            canvas_id=canvas_id,
            action="refresh_fingerprints",
            node_ids=[node.id],
            mark_verified=True,
        )
        assert result["updated_node_ids"] == [node.id]
        assert result["working_rev"] == rev + 1
        assert result["skipped_missing"][0]["uri"] == "missing.py"
        hydrated = next(n for n in ws.store.list_working_nodes(canvas_id) if n.id == node.id)
        assert hydrated.attachments[0].sha256 == hashlib.sha256(b"# Sample repo").hexdigest()
        assert hydrated.progress == "stale"
        result = _mcp_call(server, "memcanvas_sync_drift", canvas_id=canvas_id)
        assert result["untracked_items"] == []
        assert result["stale_items"][0]["uri"] == "packages/api/main.py"
    finally:
        ws.close()


def test_workbench_repo_files_and_diff(git_repo: Path) -> None:
    with TestClient(create_app(git_repo.parent / "workspace")) as client:
        _bind(client, git_repo, ignored_globs=["private/**"])
        cid = _initialize(client)["canvas_id"]
        url = "/api/repo/"
        path = "packages/api/main.py"

        def files():
            rows = client.get(url + "files", params={"canvas_id": cid}).json()["files"]
            return {row["path"]: row for row in rows}

        assert files()[path]["drift_status"] == "ok"
        _write(git_repo, ".gitignore", "ignored\n")
        _write(git_repo, "private/file", "skip")
        _write(git_repo, "ignored", "skip")
        _write(git_repo, "new.txt", "new")
        _write(git_repo, path, "staged\n")
        _git(git_repo, "add", path)
        _write(git_repo, path, "later\n")
        rows = files()
        assert not {"ignored", "private/file"} & rows.keys()
        assert rows[path]["drift_status"] == "stale"
        file = client.get(url + "file", params={"path": path}).json()
        assert file["content"] == "later\n"
        assert file["node_ids"] == rows[path]["node_ids"]
        assert file["nodes"][0]["canvas_id"] == cid
        status = client.get(url + "git/status").json()
        assert status["branch"] == "main" and not status["clean"]
        assert status["staged"][0]["path"] == status["unstaged"][0]["path"] == path
        assert "new.txt" in [item["path"] for item in status["untracked"]]
        diff = url + "git/diff"
        assert "+later" in client.get(diff).json()["diff"]
        assert "+staged" in client.get(diff, params={"path": path, "staged": True}).json()["diff"]
        assert "+new" in client.get(diff, params={"path": "new.txt"}).json()["diff"]
        (git_repo / path).unlink()
        assert files()[path]["drift_status"] == "missing"
        _write(git_repo, path, "x" * 300_000)
        large = client.get(diff, params={"path": path}).json()
        assert large["truncated"] and len(large["diff"]) == 256 * 1024
        assert not client.get(diff, params={"path": "*.py"}).json()["diff"]


def test_workbench_repo_scope(git_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    outside = _write(git_repo.parent, "secret", "do not return")
    monkeypatch.setenv("MEMCANVAS_ALLOWED_CODE_ROOTS", str(git_repo.parent))
    (git_repo / "escape").symlink_to(outside)
    (git_repo / "private-alias").symlink_to(git_repo / ".git" / "config")
    (git_repo / "binary").write_bytes(b"a\0b")
    _write(git_repo, "large", "x" * (1024 * 1024 + 1))
    with TestClient(create_app(git_repo.parent / "workspace")) as client:
        _bind(client, git_repo)
        tree = client.get("/api/repo/files").json()
        assert "escape" not in {row["path"] for row in tree["files"]}
        for path in [
            "../secret",
            "a/../README.md",
            str(outside),
            "escape",
            ".git/config",
            "private-alias",
            "C:\\foo",
            "..\\secret",
        ]:
            for endpoint in ["files", "file", "git/diff"]:
                response = client.get("/api/repo/" + endpoint, params={"path": path})
                assert response.status_code == 403
                assert "do not return" not in response.text
        for path in ["large", "binary"]:
            assert client.get("/api/repo/file", params={"path": path}).status_code in (400, 422)


def test_workbench_without_git(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "workspace")) as client:
        assert not client.get("/api/repo/git/status").json()["bound"]
        assert not client.get("/api/repo/files").json()["files"]
        _write(tmp_path, "plain/paper.md", "research")
        _bind(client, tmp_path / "plain")
        status = client.get("/api/repo/git/status").json()
        assert status["bound"] and not status["is_git_repo"]
        assert not client.get("/api/repo/git/diff").json()["is_git_repo"]
        assert client.get("/api/repo/files").json()["files"][0]["path"] == "paper.md"
