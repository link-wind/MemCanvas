"""Exercise registry persistence, CLI handshakes, secret boundaries and scoped delivery."""

import json
import os
import stat
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from memcanvas_server.coding.catalog.probes.claude import _ARGS
from memcanvas_server.coding.dialects.claude import ClaudeCodeAdapter
from memcanvas_server.coding.host_mcp import resolve_session_host_mcp
from memcanvas_server.coding.host_mcp_tracker import HostMcpTracker
from memcanvas_server.coding.host_mcp_wire import launch_config
from memcanvas_server.coding.own_mcp_config import own_mcp_server_names
from test_codex_app_server import desk as desk
from test_codex_app_server import launch, wait
from test_local_cli_agents import install

API = "/api/mcp-servers"
SECRET = "private-test-key=="
STDIO = dict(
    name="docs-mcp",
    transport="stdio",
    command="docs",
    args=["--stdio"],
    env={"TOKEN": SECRET, "KEEP": "keep-private"},
)
HTTP = dict(
    name="docs.http",
    transport="http",
    url="https://example.test/mcp",
    headers={"Authorization": SECRET},
)


@pytest.fixture(autouse=True)
def registry(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    path = tmp_path / "private/mcp_servers.json"
    monkeypatch.setenv("MEMCANVAS_MCP_REGISTRY_PATH", str(path))
    return path


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content))


def servers(name):
    return {"mcpServers": {name: {}}}


def test_own_names(tmp_path, monkeypatch):
    cwd = tmp_path / "project"
    cwd.mkdir()
    monkeypatch.chdir(tmp_path)

    def read(agent, **env):
        return own_mcp_server_names(agent, "project", home=tmp_path, env=env)

    assert not any(read(a) for a in ["codex", "claude", "agy", "gemini", "custom", "dsh"])
    write(tmp_path / ".codex/config.toml", '[mcp_servers."docs.mcp"]')
    write(tmp_path / "alternate/config.toml", "[mcp_servers.alt]")
    write(cwd / ".codex/config.toml", "[mcp_servers.local]")
    assert read("codex") == {"docs.mcp", "local"}
    assert read("codex", CODEX_HOME=str(tmp_path / "alternate")) == {"alt", "local"}
    write(
        tmp_path / ".claude.json",
        {
            **servers("global"),
            "projects": {
                str(cwd.resolve()): servers("absolute"),
                "project": servers("relative"),
                "other": servers("other"),
            },
        },
    )
    write(cwd / ".mcp.json", servers("repo"))
    write(tmp_path / ".claude/settings.json", servers("settings"))
    assert read("claude") == {"global", "absolute", "relative", "repo", "settings"}
    write(tmp_path / ".gemini/settings.json", servers("gemini"))
    write(tmp_path / ".gemini/antigravity-cli/settings.json", servers("agy"))
    write(cwd / ".gemini/settings.json", servers("common"))
    for agent in ["agy", "gemini"]:
        assert read(agent) == {agent, "common"}
    write(tmp_path / ".codex/config.toml", "not-toml")
    write(tmp_path / ".claude.json", {"projects": ["bad"], "mcpServers": "bad"})
    write(cwd / ".mcp.json", "{")
    write(cwd / ".gemini/settings.json", [])
    assert read("codex") == {"local"}
    assert read("claude") == {"settings"}
    assert read("gemini") == {"gemini"}
    assert not read("custom") and not read("dsh")


@pytest.mark.parametrize("frozen", [False, True])
def test_builtin_and_stdio(tmp_path, monkeypatch, frozen):
    ws = tmp_path / "workspace"
    monkeypatch.setattr(sys, "frozen", frozen, raising=False)
    mcp = resolve_session_host_mcp("codex", ws, tmp_path).deliverable["memcanvas"]
    prefix = ["--mcp"] if frozen else ["-m", "memcanvas_mcp.cli"]
    assert mcp["command"] == sys.executable
    assert mcp["args"] == [*prefix, "--workspace-dir", str(ws), "--profile", "slim"]
    args = ["-m", "memcanvas_server.main"] if frozen else []
    response = subprocess.run(
        [sys.executable, *args, *mcp["args"]],
        cwd=tmp_path,
        capture_output=True,
        check=True,
        text=True,
        timeout=10,
        input='{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n',
    )
    tools = json.loads(response.stdout)["result"]["tools"]
    assert len(tools) == 6 and {"memcanvas_compile", "memcanvas_thread_read"} <= {
        t["name"] for t in tools
    }
    assert (ws / "memcanvas.db").is_file()


def test_registry_crud(desk, registry, tmp_path, caplog):
    client, _ = desk
    assert client.get(API).json()["builtin_memcanvas_enabled"] and not registry.exists()
    for invalid in [
        {**STDIO, "name": "../x"},
        {**STDIO, "name": "memcanvas"},
        {**STDIO, "command": " "},
        {**HTTP, "url": "https://"},
        {**HTTP, "url": "file:///private"},
        {**HTTP, "headers": {"auth": [SECRET]}},
        {**STDIO, "enabled": "false"},
    ]:
        response = client.post(API, json=invalid)
        assert response.status_code == 422 and SECRET not in response.text
    for server in [STDIO, HTTP]:
        response = client.post(API, json=server)
        assert response.is_success and SECRET not in response.text
        assert client.post(API, json=server).status_code == 409
    if os.name == "posix":
        assert stat.S_IMODE(registry.stat().st_mode) == 0o600
    assert client.delete(API + "/memcanvas").status_code == 409
    assert client.patch(API + "/docs-mcp", json={"command": ""}).status_code == 422
    write(tmp_path / "repo/.mcp.json", servers("docs-mcp"))
    response = client.get(API)
    assert SECRET not in response.text and "keep-private" not in response.text
    assert response.json()["shadowed_by_agent"]["claude"] == ["docs-mcp"]
    local, remote = response.json()["servers"]
    assert "env" not in local and local["env_keys"] == ["KEEP", "TOKEN"]
    assert "headers" not in remote and remote["header_keys"] == ["Authorization"]
    patch = {"env": {"ADDED": "new-private"}, "remove_env_keys": ["KEEP"]}
    assert SECRET not in client.patch(API + "/docs-mcp", json=patch).text
    client.patch(API + "/docs.http", json={"headers": {"Next": "new-private"}}).raise_for_status()
    client.put(API + "/builtin/memcanvas", json={"enabled": False}).raise_for_status()
    resolved = resolve_session_host_mcp("codex", tmp_path, tmp_path)
    assert "memcanvas" not in resolved.deliverable and SECRET not in repr(resolved)
    assert resolved.deliverable["docs-mcp"]["env"] == {"TOKEN": SECRET, "ADDED": "new-private"}
    assert resolved.deliverable["docs.http"]["headers"] == {
        "Authorization": SECRET,
        "Next": "new-private",
    }
    client.patch(API + "/docs.http", json={"remove_header_keys": ["Next"]}).raise_for_status()
    assert client.get(API).json()["servers"][1]["header_keys"] == ["Authorization"]
    assert client.delete(API + "/docs-mcp").is_success
    assert client.delete(API + "/docs.http").json()["servers"] == []
    assert SECRET not in caplog.text and "new-private" not in caplog.text


def test_scoped_change_and_resume(desk, tmp_path, monkeypatch):
    client, base = desk
    state = client.app.state.memcanvas
    client.post(API, json=STDIO).raise_for_status()

    def turn(**kwargs):
        run = wait(client, launch(desk, "basic", **kwargs))
        assert run["status"] == "completed", run
        return run

    def status(sid):
        return client.get(f"/api/agent/sessions/{sid}/mcp-status").json()

    first = turn()["session_id"]
    assert set(status(first)["delivered"]) == {"memcanvas", "docs-mcp"}
    write(tmp_path / "repo/.codex/config.toml", "[mcp_servers.docs-mcp]")
    second = turn()["session_id"]
    assert status(second)["shadowed"] == ["docs-mcp"]
    cid = base.rsplit("/", 1)[1]
    for agent in ["dsh", "custom"]:
        state.run_manager.host_mcp.record(
            agent, cid, resolve_session_host_mcp(agent, tmp_path, tmp_path)
        )
        assert status(agent)["ignored"] and not status(agent)["delivered"]
    events = []
    monkeypatch.setattr(state.hub, "publish_raw", events.append)
    result = client.patch(API + "/docs-mcp", json={"command": "new-docs"}).json()
    assert result["affected_session_ids"] == [first]
    assert events[-1]["event_type"] == "mcp.updated" and events[-1]["canvas_id"] == cid
    assert events[-1]["payload"] == dict(
        server="docs-mcp", action="changed", affected_session_ids=[first]
    )
    assert status(first)["changed_since_launch"] == {"docs-mcp": "changed"}
    assert client.delete(API + "/docs-mcp").json()["affected_session_ids"] == [first]
    assert status(first)["changed_since_launch"] == {"docs-mcp": "removed"}
    assert all(not status(s)["changed_since_launch"] for s in [second, "custom", "dsh"])
    rows = state.workspace.store._conn.execute(
        "SELECT session_id FROM session_ride_along WHERE kind='mcp_changed'"
    )
    assert [row[0] for row in rows] == [first]
    assert turn(session_id=first)["config"]["ride_along"][0]["kind"] == "mcp_changed"
    assert not status(first)["changed_since_launch"]
    result = client.put(API + "/builtin/memcanvas", json={"enabled": False}).json()
    assert set(result["affected_session_ids"]) == {first, second}


def test_lru(tmp_path):
    resolved = resolve_session_host_mcp("claude", tmp_path, tmp_path)
    tracker = HostMcpTracker()
    for i in range(2000):
        tracker.record(str(i), "canvas", resolved)
    tracker.status("0")
    tracker.record("new", "canvas", resolved)
    assert tracker.status("0").delivered and not tracker.status("1").delivered


def test_claude_both_modes_and_purity(desk, tmp_path, monkeypatch):
    client, _ = desk
    client.post(API, json=STDIO).raise_for_status()
    client.post(API, json=HTTP).raise_for_status()
    log = tmp_path / "claude-file"
    install(
        tmp_path,
        monkeypatch,
        "claude",
        f"""
from pathlib import Path
import stat
assert "--strict-mcp-config" not in sys.argv
path = Path(sys.argv[sys.argv.index("--mcp-config")+1])
assert stat.S_IMODE(path.stat().st_mode) == 0o600
servers = json.loads(path.read_text())["mcpServers"]
assert servers["docs-mcp"]["env"]["TOKEN"] == {SECRET!r}
assert servers["docs.http"]["type"] == "http"
assert "memcanvas" in servers
with open({str(log)!r}, "a") as f: print(path, file=f)
if "--input-format" in sys.argv:
    sys.exit(0)
sys.stdin.read()
print({SECRET!r}, file=sys.stderr)
print(json.dumps(dict(type="result", result="done", session_id="native")))
""",
    )
    run = wait(client, launch(desk, "sonnet", coding_agent="claude"))
    assert run["status"] == "completed" and SECRET not in json.dumps(run), run
    files = log.read_text().splitlines()
    assert len(files) == 2 and all(not Path(f).parent.exists() for f in files)
    for args in (_ARGS, ClaudeCodeAdapter().planner_args(None)):
        assert "--strict-mcp-config" in args
        assert args[args.index("--mcp-config") + 1] == '{"mcpServers":{}}'


def test_codex_exec_private_config(desk, tmp_path):
    client, _ = desk
    for server in [
        HTTP,
        {
            **STDIO,
            "command": sys.executable,
            "args": ["-c", "import os; print(os.environ['TOKEN'])"],
        },
    ]:
        client.post(API, json=server).raise_for_status()
    resolved = resolve_session_host_mcp("codex", tmp_path, tmp_path)
    argv = ["codex", "exec", "-c", "model_reasoning_effort=high", "resume", "native", "-"]
    with launch_config("codex", "stream-json", argv, resolved) as (cmd, environment):
        assert SECRET not in str(cmd) and cmd.index("resume") == 6
        servers = tomllib.loads(cmd[5])["mcp_servers"]
        assert environment[servers["docs.http"]["env_http_headers"]["Authorization"]] == SECRET
        docs = servers["docs-mcp"]
        config_path = Path(docs["args"][-1])
        assert stat.S_IMODE(config_path.stat().st_mode) == 0o600
        assert (
            subprocess.check_output(
                [docs["command"], *docs["args"]],
                text=True,
                timeout=10,
            ).strip()
            == SECRET
        )
    assert not config_path.exists()


def test_codex_fallback(desk, tmp_path, monkeypatch):
    client, _ = desk
    client.post(API, json=STDIO).raise_for_status()
    cli = Path("apps/desktop/e2e/fixtures/codex_cli.py").resolve()
    body = cli.read_text().replace(
        'params = request["params"]',
        f"""
params = request["params"]
assert params["config"]["mcp_servers"]["docs-mcp"]["env"]["TOKEN"] == {SECRET!r}
send(id=request["id"],error={{"code":-32602,"message":"invalid mcp_servers schema"}})
retry = receive()
assert retry["method"] == request["method"]
request = retry
params = request["params"]
assert "mcp_servers" not in params["config"]
""",
    )
    install(tmp_path, monkeypatch, "codex", f"sys.path.insert(0, {str(cli.parent)!r})\n" + body)
    sid = None
    for _ in range(2):
        run = wait(client, launch(desk, "basic", session_id=sid))
        assert run["status"] == "completed" and SECRET not in json.dumps(run), run
        sid = run["session_id"]
        data = client.get(f"/api/agent/sessions/{sid}/mcp-status").json()
        assert data["ignored"] and not data["delivered"]
    assert client.delete(API + "/docs-mcp").json()["affected_session_ids"] == []


@pytest.mark.parametrize("agent", ["agy", "gemini"])
def test_acp_new_and_load(agent, desk, tmp_path, monkeypatch):
    client, _ = desk
    client.post(API, json=STDIO).raise_for_status()
    client.post(API, json=HTTP).raise_for_status()
    log = tmp_path / "acp-methods"
    install(
        tmp_path,
        monkeypatch,
        agent,
        f"""
def reply(req, result):
    print(json.dumps(dict(jsonrpc="2.0", id=req["id"], result=result)), flush=True)
reply(json.loads(input()), dict(protocolVersion=1))
req = json.loads(input())
with open({str(log)!r}, "a") as f: print(req["method"], file=f)
servers = {{s["name"]: s for s in req["params"]["mcpServers"]}}
assert servers["docs-mcp"] == dict(name="docs-mcp", command="docs", args=["--stdio"],
    env=[dict(name="TOKEN", value={SECRET!r}),dict(name="KEEP", value="keep-private")])
assert servers["docs.http"] == dict(type="http", name="docs.http", url="https://example.test/mcp",
    headers=[dict(name="Authorization",value={SECRET!r})])
assert "memcanvas" in servers
reply(req, dict(sessionId="native"))
req = json.loads(input())
assert req["method"] == "session/prompt"
reply(req, dict(stopReason="end_turn"))
""",
    )
    sid = None
    for _ in range(2):
        run = wait(client, launch(desk, None, session_id=sid, coding_agent=agent, transport="acp"))
        assert run["status"] == "completed", run
        sid = run["session_id"]
        data = client.get(f"/api/agent/sessions/{sid}/mcp-status").json()
        assert set(data["delivered"]) == {"docs-mcp", "docs.http", "memcanvas"}
    assert log.read_text().splitlines() == ["session/new", "session/load"]
