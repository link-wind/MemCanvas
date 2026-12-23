"""Offline profile tests. All CLI homes, auth files and catalogs are disposable."""

import asyncio
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from memcanvas_server.coding.catalog.identity import catalog_identity, probe_env
from memcanvas_server.coding.context_usage import acp_prompt_usage
from memcanvas_server.coding.dialects.acp_files import read_text_file
from memcanvas_server.coding.dialects.codex_policy import AUTO, start_thread, start_turn
from memcanvas_server.coding.driver import get_dialect
from memcanvas_server.coding.host_mcp_wire import CodexRpcError
from memcanvas_server.coding.instances import CreateInstance, Registry
from memcanvas_server.coding.provider_login import _url, parse_usage
from test_codex_app_server import desk as desk
from test_codex_app_server import launch, wait

BASE = "/api/coding-agents/instances"


@pytest.fixture(autouse=True)
def disposable_home(tmp_path, monkeypatch):
    home = tmp_path / "mc-v066"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("MEMCANVAS_CONFIG_DIR", str(home / ".memcanvas"))
    monkeypatch.setenv("CODEX_HOME", str(home / ".codex"))
    for key in ("CLAUDE_CONFIG_DIR", "GEMINI_HOME", "GEMINI_CLI_HOME", "CODEX_SQLITE_HOME"):
        monkeypatch.delenv(key, raising=False)
    for agent in ("AGY", "CLAUDE", "GEMINI", "DSH", "CUSTOM", "CODEX"):
        monkeypatch.setenv(f"MEMCANVAS_{agent}_BIN", str(home / "absent"))


def create(client, driver="codex", slug="work"):
    response = client.post(BASE, json=dict(driver_id=driver, slug=slug, label="Team"))
    assert response.is_success, response.text
    assert response.json()["id"] == f"{driver}:{slug}"
    return BASE + "/" + response.json()["id"]


def test_registry_crud_validation_and_isolated_catalog(desk):
    client, canvas = desk
    assert {"agy", "codex", "claude", "gemini"} <= {r["id"] for r in client.get(BASE).json()}
    for slug in ("bad:path", "../escape", "-a", "A", "a" * 33, "a\n"):
        assert (
            client.post(BASE, json=dict(driver_id="agy", slug=slug, label="A")).status_code == 422
        )
    assert client.delete(BASE + "/codex").status_code == 422
    path = create(client)
    assert Registry().file.stat().st_mode & 0o777 == 0o600
    assert client.patch(path, json={"label": "New"}).json()["label"] == "New"
    account = client.get(path + "/account")
    assert account.headers["cache-control"] == "no-store"
    assert account.json()["email"] == "team@example.test"
    assert "never-forward" not in account.text
    catalog = "/api/coding-agents/catalog"
    query = {"provider_instance_id": "codex:work"}
    assert client.get(catalog, params={**query, "agent": "agy"}).status_code == 422
    named = client.post(catalog + "/refresh", params=query).json()[0]
    assert named["provider_instance_id"] == "codex:work" and named["status"] == "ready"
    assert client.get(catalog, params=query).json()[0]["revision"] == named["revision"]
    default = client.get(catalog, params={"agent": "codex", "wait_ms": 3000}).json()[0]
    assert default["provider_instance_id"] == "codex" and default["status"] == "ready"
    assert client.get(catalog, params=query).json()[0]["revision"] == named["revision"]
    wrong = dict(executor="claude", **query)
    assert client.post(canvas + "/sessions", json=wrong).status_code == 422
    profile = Registry().bind(get_dialect("codex"), "codex:work").profile
    assert client.delete(path).status_code == 204
    assert not profile.exists()
    assert (Path.home() / ".codex/sessions").is_dir()
    assert client.get(catalog, params=query).status_code == 422


def test_shadow_resume_and_session_persistence(desk):
    client, canvas = desk
    create(client)
    first = wait(client, launch(desk, "basic", permission_mode="auto"))
    original = first["cost"]["coding_summary"]["external_session_id"]
    sid = first["session_id"]
    url = "/api/agent/sessions/" + sid
    patch = {"provider_instance_id": "codex:work"}
    assert client.patch(url, json=patch).json()["provider_instance_id"] == "codex:work"
    second = wait(client, launch(desk, "basic", session_id=sid))
    assert second["config"]["provider_instance_id"] == "codex:work"
    assert second["cost"]["coding_summary"]["external_session_id"] == original
    assert client.get(url).json()["provider_instance_id"] == "codex:work"
    assert client.patch(url, json={"executor": "claude"}).json()["provider_instance_id"] == "claude"
    assert client.patch(url, json=patch).status_code == 422
    named = client.post(canvas + "/sessions", json=dict(executor="codex", **patch)).json()
    assert named["provider_instance_id"] == "codex:work"


@pytest.mark.parametrize("agent", ["codex", "agy", "claude", "gemini"])
def test_profile_environment(agent, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-inherit")
    registry = Registry()
    key = f"{agent}:work"
    registry.change(key, CreateInstance(driver_id=agent, slug="work", label="Team"))
    base = get_dialect(agent)
    scoped = registry.bind(base, key)
    assert base.provider_instance_id == agent
    assert scoped.continuation_key == ("codex" if agent == "codex" else key)
    assert scoped.profile.name == hashlib.sha256(key.encode()).hexdigest()[:16]
    assert scoped.profile.stat().st_mode & 0o777 == 0o700
    assert catalog_identity(base) != catalog_identity(scoped)
    env = probe_env(scoped)
    assert "OPENAI_API_KEY" not in env
    assert env["HOME"] == str(Path.home())
    if agent == "codex":
        home = Path(env["CODEX_HOME"])
        for name in ("sessions", "sqlite", "skills", "worktrees", "logs"):
            assert (home / name).resolve() == Path.home() / ".codex" / name
        assert env["CODEX_SQLITE_HOME"] == str(Path.home() / ".codex/sqlite")
        for name in ("auth.json", "models_cache.json"):
            (home / name).write_text("private")
            assert not (Path.home() / ".codex" / name).exists()
    if agent == "claude":
        nested = dict(CLAUDECODE="1", CLAUDE_CODE_ENTRYPOINT="cli", CLAUDE_CODE_SESSION_ID="test")
        assert not set(nested).intersection(scoped.process_env(nested))
        assert env["CLAUDE_CONFIG_DIR"] == str(scoped.profile)
    if agent == "gemini":
        assert env["GEMINI_CLI_HOME"] == str(scoped.profile)


def test_agy_account_and_browser_capture(desk, monkeypatch, tmp_path):
    cli = tmp_path / "agy"
    cli.write_text("""#!/usr/bin/env python3
import os, sys, subprocess
from pathlib import Path
assert os.environ["AGY_CLI_FORCE_FILE_TOKEN_STORAGE"] == "1"
assert os.environ["AGY_ACP_FORCE_FILE_STORAGE"] == "1"
assert os.environ["SSH_CONNECTION"] == "127.0.0.1 0 127.0.0.1 0"
assert "--gemini-dir" not in sys.argv and "--app-data-dir" not in sys.argv
cli_dir = Path(os.environ["HOME"]) / ".gemini" / "antigravity-cli"
assert cli_dir.is_symlink() and cli_dir.resolve().name == "antigravity-acp"
assert cli_dir.resolve().stat().st_mode & 0o777 == 0o700
if "--status" in sys.argv:
    assert os.environ["NO_BROWSER"] == "true"
    print("Signed in as offline@example.test (Pro)")
elif sys.argv[1] == "usage":
    print('{"command":{"data":{"groups":[{"buckets":[{"window":"5h","remaining_fraction":0.7}]}]}}}')
elif sys.argv[1] == "login":
    hook = Path(os.environ["BROWSER"])
    assert hook.stat().st_mode & 0o777 == 0o700
    subprocess.run([hook, "https://example.test/oauth?state=fixture"], check=True)
    print("private debug output")
""")
    cli.chmod(0o700)
    monkeypatch.setenv("MEMCANVAS_AGY_BIN", str(cli))
    client, _ = desk
    path = create(client, "agy")
    scoped = Registry().bind(get_dialect("agy"), "agy:work")
    acp_cmd = scoped.build_acp_command(tmp_path)
    assert acp_cmd[1:] == [
        "acp",
        "--stdio",
        "--gemini-dir",
        str(scoped.profile),
        "--app-data-dir",
        "antigravity-acp",
    ]
    result = client.get(path + "/account").json()
    assert result == dict(
        status="signed_in",
        email="offline@example.test",
        plan="Pro",
        usage=[{"minutes": 300, "used_percent": 30}],
    )
    login = client.post(path + "/login")
    assert login.headers["cache-control"] == "no-store"
    assert login.json() == {"url": "https://example.test/oauth?state=fixture"}
    assert not _url("https://example.test/?access_token=secret")
    assert parse_usage("Weekly 72% remaining") == [{"minutes": 10080, "used_percent": 28}]


def test_workspace_only_regular_text(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "private"
    outside.write_text("secret")
    (root / "link").symlink_to(outside)
    (root / "large").write_bytes(b"x" * (512 * 1024 + 1))
    (root / "ok").write_text("first\n第二行\nlast")
    os.mkfifo(root / "fifo")
    for path in ("link", "../private", outside, "large", "fifo", ".", "a/../ok"):
        assert "error" in read_text_file(root, {"path": str(path)})
    assert read_text_file(root, dict(path="ok", line=2, limit=1)) == {
        "result": {"content": "第二行\n"}
    }


def test_usage_and_explicit_legacy_rejections():
    meta = dict(geminiPromptUsage=dict(inputTokens=20, cachedReadTokens=4, context_window=1024))
    event = acp_prompt_usage({"usage": {"output_tokens": 3}, "_meta": {"antigravity": meta}})
    assert event.context_tokens == 27 and event.context_window == 1024
    assert event.usage["output_tokens"] == 3
    rpc = AsyncMock(side_effect=[CodexRpcError("invalid granular"), {"ok": True}])
    asyncio.run(start_thread(rpc, "thread/start", {"approvalPolicy": AUTO}, None))
    assert rpc.await_args.args[2]["approvalPolicy"] == "never"
    peer = SimpleNamespace(
        model="fixture",
        reasoning_effort=None,
        thread_id="thread",
        _rpc=AsyncMock(
            side_effect=[
                CodexRpcError("unknown field collaborationMode"),
                {},
                CodexRpcError("server unavailable"),
            ]
        ),
    )
    asyncio.run(start_turn(peer, "fixture", [], True))
    assert peer._rpc.await_args_list[0].args[2]["collaborationMode"]["mode"] == "plan"
    assert "collaborationMode" not in peer._rpc.await_args.args[2]
    with pytest.raises(CodexRpcError):
        asyncio.run(start_turn(peer, "fixture", [], False))
    assert peer._rpc.await_count == 3
