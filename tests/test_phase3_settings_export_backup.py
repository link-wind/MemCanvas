"""Phase 3 settings, portable workspace, and standalone sidecar verification."""

from __future__ import annotations

import io
import os
import sqlite3
import stat
import subprocess
import sys
import threading
import zipfile
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from memcanvas.domain.errors import InvalidReferenceError
from memcanvas.engine.export_backup import restore_workspace_backup_zip
from memcanvas.engine.repo_sync import read_workspace_meta
from memcanvas_server.app import create_app
from memcanvas_server.coding.adapters import get_coding_adapter

_DEMO = "comp_retrieval_proposal"


def _restore(client: TestClient, data: bytes, **fields: str):
    return client.post(
        "/api/workspace/restore",
        files={"file": ("backup.zip", data, "application/zip")},
        data=fields,
    )


def test_workspace_memory_and_custom_skills(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    with TestClient(create_app(ws)) as client:
        memory = "/api/workspace/memory"
        assert client.get(memory).json() == {
            "content": "",
            "path": str(ws / "MEMORY.md"),
            "exists": False,
        }
        content = "\r\n# 规则\r\n\r\n" + "完整内容\n" * 1400 + "\n"
        saved = client.put(memory, json={"content": content})
        assert saved.json() == {
            "content": content,
            "path": str(ws / "MEMORY.md"),
            "bytes": len(content.encode()),
        }
        assert client.get(memory).json()["content"] == content



def test_coding_preferences_honor_executable_and_mirror_repo(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    repo = tmp_path / "project"
    repo.mkdir()
    bin_path = Path(sys.executable).absolute()
    preferences = {
        "preferred_coding_agent": "codex",
        "auto_sync_drift_after_code_run": False,
        "cli_overrides": {"codex": str(bin_path)},
    }
    with TestClient(create_app(ws)) as client:
        endpoint = "/api/workspace/coding-preferences"
        assert client.get(endpoint).json()["preferred_coding_agent"] == "codex"
        stored = client.put(endpoint, json=preferences)
        assert stored.json() == preferences
        response = client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)})
        assert response.status_code == 200, response.text
        status = client.get("/api/coding-agents").json()
        assert status["preferred_coding_agent"] == "codex"
        agent = next(agent for agent in status["agents"] if agent["id"] == "codex")
        assert agent["executable"] == str(bin_path) and agent["available"]
        adapter = get_coding_adapter("codex", preferences["cli_overrides"])
        argv, _ = adapter.build_command(repo, "inspect the project")
        assert argv[0] == str(bin_path)
        assert (
            client.put(
                endpoint, json={"cli_overrides": {"codex": f"{bin_path}; echo nope"}}
            ).status_code
            == 422
        )
        assert (
            client.put(endpoint, json={"cli_overrides": {"codex": "./relative"}}).status_code == 422
        )
        assert client.get(endpoint).json()["cli_overrides"] == preferences["cli_overrides"]
        meta = read_workspace_meta(ws)
        assert meta["coding_preferences"]["preferred_coding_agent"] == "codex"
        assert meta["repo"]["preferred_coding_agent"] == "codex"
        assert meta["repo"]["auto_sync_drift_after_code_run"] is False
        assert client.put(endpoint, json={"cli_overrides": {}}).json()["cli_overrides"] == {}

    with TestClient(create_app(ws)) as client:
        assert client.get(endpoint).json() == {
            **preferences,
            "cli_overrides": {},
        }


def test_canvas_export_escapes_mermaid_and_includes_contract(tmp_path: Path) -> None:
    app = create_app(tmp_path / "workspace", auto_seed_demo=True)
    ws = app.state.memcanvas.workspace
    cvs = ws.store.get_canvas(_DEMO)
    _, rev = ws.canvas.upsert_node(
        "human",
        cvs.id,
        expected_rev=cvs.working_rev,
        node_id="quoted",
        kind="module",
        title='With "quotes"\nand <tags> [x] | y',
        progress="verified",
        source_ref="src#42",
        content="A **durable** note.",
        attachments=[{"type": "url", "title": "Example", "uri": "https://example.test"}],
    )
    ws.canvas.upsert_node(
        "human",
        cvs.id,
        expected_rev=rev,
        node_id="archived",
        kind="reference",
        title="Hidden archived content",
        status="archived",
    )
    with TestClient(app) as client:
        path = f"/api/canvases/{_DEMO}/export"
        result = client.get(path, params={"format": "json"})
        assert result.status_code == 200, result.text
        payload = result.json()
        assert payload["canvas_id"] == _DEMO
        assert payload["node_count"] == 5 and payload["edge_count"] > 0
        assert payload["mermaid"].startswith("flowchart LR\n")
        assert "With #34;quotes#34; and #60;tags#62; #91;x#93; #124; y" in payload["mermaid"]
        assert 'With "quotes"\nand' not in payload["mermaid"]
        assert "-->|" in payload["mermaid"]
        markdown = payload["markdown"]
        assert "Hidden archived content" not in markdown
        for text in (
            "working_rev",
            "latest_version",
            "\n```mermaid\n",
            "### module",
            "Progress: verified",
            "src#42",
            "A **durable** note.",
            "https://example.test",
            "Active semantic relations",
            "Imported capsule contracts",
            "System caveat reference",
            "lit_indexing@v1:n_helios_caveat",
        ):
            assert text in markdown

        download = client.get(path, params={"download": True})
        assert download.text == markdown
        assert download.headers["content-type"].startswith("text/markdown")
        assert download.headers["content-disposition"] == (
            f'attachment; filename="{payload["filename"]}"'
        )
        json_download = client.get(path, params={"format": "json", "download": True})
        assert json_download.json() == payload
        assert json_download.headers["content-disposition"].endswith('.json"')


def test_wal_backup_and_restore_roundtrip(tmp_path: Path) -> None:
    ws = tmp_path / "live"
    app = create_app(ws, auto_seed_demo=True)
    with TestClient(app) as client:
        assert client.put("/api/workspace/memory", json={"content": "# Memory\n"}).is_success
        (ws / "skills").mkdir()
        (ws / "skills" / "local.md").write_text("# Local\n\nDesc\n\nGuide\n")
        (ws / "artifacts" / "story.html").write_bytes(b"<h1>Local artifact</h1>")
        (ws / "corpus" / "source.md").write_bytes(b"# Source\n")
        (ws / "worktrees").mkdir()
        (ws / "worktrees" / "untracked").write_bytes(b"excluded")
        (ws / "embedding_cache.sqlite3").touch()
        (ws / "llm_cache").mkdir()
        (ws / "llm_cache" / "private").touch()
        (ws / "corpus" / "other.db-wal").touch()
        (ws / "artifacts" / "outside.txt").symlink_to(ws / "MEMORY.md")
        assert (ws / "memcanvas.db-wal").stat().st_size > 0
        before = client.get(f"/api/canvases/{_DEMO}").json()
        backup = client.get("/api/workspace/backup")
        assert backup.status_code == 200
        assert backup.headers["content-type"] == "application/zip"
        assert backup.headers["content-disposition"] == 'attachment; filename="live_backup.zip"'
        with zipfile.ZipFile(io.BytesIO(backup.content)) as archive:
            assert set(archive.namelist()) == {
                "backup_manifest.json",
                "workspace.json",
                "memcanvas.db",
                "MEMORY.md",
                "skills/local.md",
                "artifacts/story.html",
                "corpus/source.md",
            }
            db_file = tmp_path / "snapshot.db"
            db_file.write_bytes(archive.read("memcanvas.db"))
        with closing(sqlite3.connect(db_file)) as connection:
            assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert connection.execute("SELECT COUNT(*) FROM canvases").fetchone() == (3,)

        response = _restore(client, backup.content, target_name="Restored workspace")
        assert response.status_code == 200, response.text
        restored = tmp_path / "Restored_workspace"
        info = response.json()
        assert info["workspace_dir"] == str(restored)
        assert info["canvas_count"] == 3 and info["capsule_count"] == 2
        assert info["file_count"] == 7 and not info["repo_binding_cleared"]
        assert client.get(f"/api/canvases/{_DEMO}").json() == before
        assert client.get("/api/workspace/memory").json()["content"] == "# Memory\n"
        for name in ("skills/local.md", "artifacts/story.html", "corpus/source.md"):
            assert (restored / name).read_bytes() == (ws / name).read_bytes()
        assert client.get("/api/artifacts/raw/story.html").content == b"<h1>Local artifact</h1>"
        assert _restore(client, backup.content, target_name="Restored workspace").status_code == 409


@pytest.mark.parametrize(
    "name",
    [
        "../pwn.txt",
        "/evil",
        "C:/drive",
        "skills/../../pwn",
        "skills\\evil",
        "evil.txt",
    ],
)
def test_restore_rejects_unsafe_paths(tmp_path: Path, name: str) -> None:
    ws = tmp_path / "ws"
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr(name, b"bad")
        archive.writestr("memcanvas.db", b"unused")
    with TestClient(create_app(ws)) as client:
        response = _restore(client, data.getvalue(), target_name="unsafe")
        assert response.status_code == 422
        assert client.get("/api/workspace").json()["workspace_dir"] == str(ws)
        assert not (tmp_path / "unsafe").exists()
        assert not (tmp_path / "pwn.txt").exists()


def test_restore_rejects_symlinks_invalid_databases_and_limits(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    with TestClient(create_app(ws)) as client:
        db = tmp_path / "unrelated.db"
        with closing(sqlite3.connect(db)) as connection:
            connection.execute("CREATE TABLE unrelated (x INTEGER)")
        symlink = zipfile.ZipInfo("artifacts/link")
        symlink.create_system = 3
        symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        for database, extra, status in (
            (b"not SQLite", None, 422),
            (db.read_bytes(), None, 422),
            (b"unused", symlink, 403),
        ):
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w") as archive:
                archive.writestr("memcanvas.db", database)
                if extra is not None:
                    archive.writestr(extra, b"../../escape")
            response = _restore(client, data.getvalue(), target_name="bad")
            assert response.status_code == status, response.text
            assert not (tmp_path / "bad").exists()
        good = client.get("/api/workspace/backup").content
        for limits in ({"max_uncompressed_bytes": 20}, {"max_entries": 1}):
            with pytest.raises(InvalidReferenceError):
                restore_workspace_backup_zip(good, tmp_path / "too-large", **limits)
        assert not (tmp_path / "too-large").exists()
        assert _restore(client, b"not ZIP", target_name="bad").status_code == 422


def test_restore_clears_out_of_scope_repo_binding_and_cli_paths(tmp_path: Path) -> None:
    root = tmp_path / "allowed"
    path = root / "workspace"
    external_repo = tmp_path / "external"
    external_repo.mkdir()
    with TestClient(create_app(path, allow_any_workspace=True)) as source:
        assert source.post(
            "/api/workspace/bind-repo",
            json={"repo_root": str(external_repo)},
        ).is_success
        assert source.put(
            "/api/workspace/coding-preferences",
            json={
                "preferred_coding_agent": "codex",
                "cli_overrides": {"codex": sys.executable},
            },
        ).is_success
        backup = source.get("/api/workspace/backup").content

    with TestClient(create_app(root / "restricted")) as client:
        result = _restore(client, backup, target_name="restored")
        assert result.status_code == 200, result.text
        assert result.json()["repo_binding_cleared"]
        assert result.json()["cli_overrides_cleared"]
        assert result.json()["repo"] is None
        preferences = client.get("/api/workspace/coding-preferences").json()
        assert preferences["preferred_coding_agent"] == "codex"
        assert preferences["cli_overrides"] == {}
        assert "repo" not in read_workspace_meta(root / "restored")


def test_overwrite_restore_validates_before_swap_and_rolls_back(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "ws"
    app = create_app(path)
    state = app.state.memcanvas
    with TestClient(app) as client:
        assert client.put("/api/workspace/memory", json={"content": "new"}).is_success
        backup = client.get("/api/workspace/backup").content
        assert client.put("/api/workspace/memory", json={"content": "original"}).is_success
        assert _restore(client, b"broken ZIP", overwrite_current="true").status_code == 422
        assert client.get("/api/workspace/memory").json()["content"] == "original"

        open_workspace = state._open_workspace
        warned = threading.Event()

        def fail_once(directory: Path):
            if not warned.is_set():
                warned.set()
                raise InvalidReferenceError("Simulated activation failure.")
            return open_workspace(directory)

        with monkeypatch.context() as patch:
            patch.setattr(state, "_open_workspace", fail_once)
            failed = _restore(client, backup, overwrite_current="true")
            assert failed.status_code == 422
        assert warned.is_set()
        assert client.get("/api/workspace/memory").json()["content"] == "original"
        restored = _restore(client, backup, overwrite_current="true")
        assert restored.status_code == 200, restored.text
        assert restored.json()["workspace_dir"] == str(path)
        assert client.get("/api/workspace/memory").json()["content"] == "new"
        assert list(tmp_path.iterdir()) == [path]


def test_sidecar_build_dry_run(tmp_path: Path) -> None:
    output = tmp_path / "sidecar result"
    command = [
        sys.executable,
        str(Path(__file__).resolve().parents[1] / "scripts" / "build_sidecar.py"),
        "--dry-run",
        "--output-dir",
        str(output),
        "--tauri-triple",
        "aarch64-apple-darwin",
    ]
    result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=10)
    assert "-m PyInstaller" in result.stdout
    assert "--onefile" in result.stdout and "--hidden-import memcanvas_server" in result.stdout
    suffix = ".exe" if os.name == "nt" else ""
    assert f"memcanvas-sidecar-aarch64-apple-darwin{suffix}" in result.stdout
    assert not output.exists()
