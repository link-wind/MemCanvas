"""Wave 4 regression tests: drift-impact closure, hash verification, and atomic bundled MCP."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from memcanvas.domain.models import Attachment
from memcanvas.engine.repo_sync import (
    _resolve_mcp_command,
    analyze_canvas_drift,
    bind_workspace_repo,
    refresh_canvas_code_refs,
)
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_mcp.server import MemCanvasMCPServer
from memcanvas_server.app import create_app


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return res.stdout.strip()


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "--quiet", "--initial-branch=main")
    _git(repo, "config", "user.name", "MemCanvas Test")
    _git(repo, "config", "user.email", "test@memcanvas.local")


def _sha256_text(text: str) -> str:
    return hashlib.sha256("\n".join(text.splitlines()).encode("utf-8")).hexdigest()


def test_drift_includes_committed_range_renames_and_code_symbol_impact(tmp_path: Path) -> None:
    repo = tmp_path / "sample_repo"
    _init_git_repo(repo)
    pkg = repo / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    core_file = pkg / "core.py"
    api_file = pkg / "api.py"
    legacy_file = pkg / "legacy.py"

    core_v1 = "def compute():\n    return 1\n"
    api_v1 = "from pkg.core import compute\n\ndef handle():\n    return compute()\n"
    legacy_v1 = "def old_helper():\n    return 0\n"
    core_file.write_text(core_v1, encoding="utf-8")
    api_file.write_text(api_v1, encoding="utf-8")
    legacy_file.write_text(legacy_v1, encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")
    base_sha = _git(repo, "rev-parse", "HEAD")

    ws_dir = tmp_path / "ws"
    ws_dir.mkdir()
    bind_workspace_repo(ws_dir, str(repo), allow_any_repo=True)
    ws = MemCanvasWorkspace(ws_dir / "memcanvas.db")
    try:
        ws.canvas.create_canvas("human", "Architecture", canvas_id="c_main")
        ws.canvas.upsert_node(
            "human",
            "c_main",
            expected_rev=0,
            node_id="n_core",
            kind="module",
            title="Core",
            attachments=[
                Attachment(
                    id="att_core",
                    type="code_ref",
                    title="pkg/core.py",
                    uri="pkg/core.py",
                    sha256=_sha256_text(core_v1),
                )
            ],
        )
        ws.canvas.upsert_node(
            "human",
            "c_main",
            expected_rev=1,
            node_id="n_api",
            kind="module",
            title="API",
            attachments=[
                Attachment(
                    id="att_api",
                    type="code_ref",
                    title="pkg/api.py",
                    uri="pkg/api.py",
                    sha256=_sha256_text(api_v1),
                )
            ],
        )
        ws.canvas.upsert_node(
            "human",
            "c_main",
            expected_rev=2,
            node_id="n_legacy",
            kind="module",
            title="Legacy",
            attachments=[
                Attachment(
                    id="att_legacy",
                    type="code_ref",
                    title="pkg/legacy.py",
                    uri="pkg/legacy.py",
                    sha256=_sha256_text(legacy_v1),
                )
            ],
        )

        # Commit changes: modify core.py, add unmounted worker.py, rename legacy.py -> modern.py
        core_file.write_text("def compute():\n    return 2\n", encoding="utf-8")
        (pkg / "worker.py").write_text("def run():\n    return True\n", encoding="utf-8")
        _git(repo, "mv", "pkg/legacy.py", "pkg/modern.py")
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", "update core, add worker, rename legacy")
        head_sha = _git(repo, "rev-parse", "HEAD")

        report = analyze_canvas_drift(
            ws, ws_dir, "human", "c_main", base_ref=base_sha, head_ref=head_sha
        )
        assert report["has_drift"] is True
        assert report["base_ref"] == base_sha
        assert report["head_ref"] == head_sha
        assert any(item["path"] == "pkg/worker.py" for item in report["untracked_repo_changes"])
        assert report["missing_items"][0]["renamed_to"] == "pkg/modern.py"
        assert "n_api" in report["impact"]["affected_node_ids"]
        assert any(
            row["node_id"] == "n_api"
            and row["source_path"] == "pkg/core.py"
            and row["dependent_path"] == "pkg/api.py"
            for row in report["impact"]["code_impact"]
        )
    finally:
        ws.close()


def test_refresh_fingerprints_rejects_hash_mismatch_after_review(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    src = repo / "app.py"
    src.write_text("line1 = 1\nline2 = 2\nline3 = 3\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")

    ws_dir = tmp_path / "ws"
    ws_dir.mkdir()
    bind_workspace_repo(ws_dir, str(repo), allow_any_repo=True)
    ws = MemCanvasWorkspace(ws_dir / "memcanvas.db")
    try:
        ws.canvas.create_canvas("human", "App", canvas_id="c1")
        ws.canvas.upsert_node(
            "human",
            "c1",
            expected_rev=0,
            node_id="n1",
            kind="module",
            title="App",
            progress="stale",
            attachments=[
                Attachment(
                    id="att1",
                    type="code_ref",
                    title="app.py",
                    uri="app.py",
                    line_start=1,
                    line_end=1,
                    sha256=_sha256_text("line1 = 1"),
                )
            ],
        )

        # User reviews first change
        src.write_text("line1 = 10\nline2 = 2\nline3 = 3\n", encoding="utf-8")
        reviewed = analyze_canvas_drift(ws, ws_dir, "human", "c1")
        stale = reviewed["stale_items"][0]
        reviewed_snippet_hash = stale["current_sha256"]
        reviewed_file_hash = stale["current_file_sha256"]

        # Before confirming, file mutates outside the snippet (line3 changes)
        src.write_text("line1 = 10\nline2 = 2\nline3 = 999\n", encoding="utf-8")
        res = refresh_canvas_code_refs(
            ws,
            ws_dir,
            "human",
            "c1",
            expected_rev=1,
            expected_hashes={"n1:att1": reviewed_snippet_hash},
            expected_file_hashes={"n1:att1": reviewed_file_hash},
            mark_verified=True,
        )
        assert res["refreshed_attachment_count"] == 0
        assert len(res["hash_mismatches"]) == 1
        assert ws.canvas.get_canvas("human", "c1").working_rev == 1

        # Re-review and confirm with fresh hashes succeeds
        reviewed2 = analyze_canvas_drift(ws, ws_dir, "human", "c1")
        stale2 = reviewed2["stale_items"][0]
        res2 = refresh_canvas_code_refs(
            ws,
            ws_dir,
            "human",
            "c1",
            expected_rev=1,
            expected_hashes={"n1:att1": stale2["current_sha256"]},
            expected_file_hashes={"n1:att1": stale2["current_file_sha256"]},
            mark_verified=True,
        )
        assert res2["refreshed_attachment_count"] == 1
        assert res2["hash_mismatches"] == []
        node_after = ws.canvas.list_working_nodes("human", "c1")[0]
        assert node_after.progress == "verified"
    finally:
        ws.close()


def test_mcp_mutate_is_atomic_on_failed_create_and_edge(tmp_path: Path) -> None:
    mcp = MemCanvasMCPServer.from_workspace_dir(tmp_path / "ws")
    try:
        resp = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "memcanvas_mutate",
                    "arguments": {
                        "canvas_id": "c_atomic",
                        "create_canvas_title": "Atomic Canvas",
                        "upsert_nodes": [{"temp_id": "$a", "kind": "module", "title": "A"}],
                        "link_edges": [
                            {"src": "$a", "dst": "does_not_exist", "relation": "depends_on"}
                        ],
                    },
                },
            }
        )
        assert resp is not None
        assert resp["result"]["isError"] is True
        # No orphan canvas should remain after failure!
        assert mcp.workspace.store.list_canvases() == []
    finally:
        mcp.workspace.close()


def test_mcp_sync_drift_forwards_expected_rev_and_hashes(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    f = repo / "mod.py"
    f.write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")

    ws_dir = tmp_path / "ws"
    mcp = MemCanvasMCPServer.from_workspace_dir(ws_dir)
    try:
        bind_workspace_repo(ws_dir, str(repo), allow_any_repo=True)
        mcp.call_tool(
            "memcanvas_mutate",
            {
                "canvas_id": "c1",
                "create_canvas_title": "Main",
                "upsert_nodes": [
                    {
                        "node_id": "m1",
                        "kind": "module",
                        "title": "Mod",
                        "attachments": [
                            {
                                "id": "a1",
                                "type": "code_ref",
                                "title": "mod.py",
                                "uri": "mod.py",
                                "sha256": _sha256_text("x = 1\n"),
                            }
                        ],
                    }
                ],
            },
        )
        f.write_text("x = 2\n", encoding="utf-8")
        analyzed = mcp.call_tool("memcanvas_sync_drift", {"canvas_id": "c1", "action": "analyze"})
        assert len(analyzed["stale_items"]) == 1
        refreshed = mcp.call_tool(
            "memcanvas_sync_drift",
            {
                "canvas_id": "c1",
                "action": "refresh_fingerprints",
                "expected_rev": analyzed["working_rev"],
                "expected_hashes": {"m1:a1": analyzed["stale_items"][0]["current_sha256"]},
                "mark_verified": True,
            },
        )
        assert refreshed["refreshed_attachment_count"] == 1
    finally:
        mcp.workspace.close()


def test_frozen_sidecar_resolves_mcp_flag(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", "/Applications/MemCanvas.app/Contents/MacOS/sidecar")
    cmd, args = _resolve_mcp_command(tmp_path / "ws")
    assert cmd == "/Applications/MemCanvas.app/Contents/MacOS/sidecar"
    assert args == ["--mcp", "--workspace", str(tmp_path / "ws")]


def test_trace_impact_api_includes_code_symbol_dependents(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "util.py").write_text("def fmt(x):\n    return str(x)\n", encoding="utf-8")
    (repo / "service.py").write_text(
        "from util import fmt\n\ndef run():\n    return fmt(1)\n", encoding="utf-8"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")

    ws_dir = tmp_path / "ws"
    app = create_app(ws_dir, allow_any_workspace=True)
    with TestClient(app) as client:
        bind_resp = client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)})
        assert bind_resp.status_code == 200
        cvs = client.post("/api/canvases", json={"title": "Arch"}).json()
        cid = cvs["id"]
        client.post(
            f"/api/canvases/{cid}/nodes",
            json={
                "expected_rev": 0,
                "node_id": "n_util",
                "kind": "module",
                "title": "Util",
                "content": "",
                "attachments": [
                    {"id": "a_u", "type": "code_ref", "title": "util.py", "uri": "util.py"}
                ],
            },
        )
        client.post(
            f"/api/canvases/{cid}/nodes",
            json={
                "expected_rev": 1,
                "node_id": "n_svc",
                "kind": "module",
                "title": "Service",
                "content": "",
                "attachments": [
                    {"id": "a_s", "type": "code_ref", "title": "service.py", "uri": "service.py"}
                ],
            },
        )
        res = client.post(f"/api/canvases/{cid}/trace-impact", json={"node_id": "n_util"})
        assert res.status_code == 200
        data = res.json()
        assert "n_svc" in data["affected_node_ids"]
        assert any(item["node_id"] == "n_svc" for item in data["code_impact"])
