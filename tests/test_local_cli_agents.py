"""All probes and prompts use disposable scripts, never a user's configured agents."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from memcanvas_server.app import create_app
from memcanvas_server.coding.accounts import account_summary
from memcanvas_server.orchestration.cli_draft import generate_cli, planner_command, planner_scope


def install(tmp_path, monkeypatch, agent, body):
    cli = tmp_path / agent
    cli.write_text("#!/usr/bin/env python3\nimport json, sys, os\n" + body)
    cli.chmod(0o755)
    monkeypatch.setenv("MEMCANVAS_" + agent.upper() + "_BIN", str(cli))
    return cli


def test_account_queries_are_explicit_and_do_not_need_gateway(tmp_path, monkeypatch):
    old = tmp_path / "providers.toml"
    old.write_text("[invalid")
    monkeypatch.setenv("MEMCANVAS_PROVIDERS_TOML", str(old))
    mock = Path("apps/desktop/e2e/fixtures/codex_cli.py").resolve()
    monkeypatch.setenv("MEMCANVAS_CODEX_BIN", str(mock))
    install(
        tmp_path,
        monkeypatch,
        "claude",
        """
assert sys.argv[1:] == ['auth', 'status', '--json']
print(json.dumps(dict(loggedIn=True, email='dev@example.test', subscriptionType='pro',
                      accessToken='never-forward', organization='private')))
""",
    )
    app = create_app(tmp_path / "ws", auto_seed_demo=False)
    with TestClient(app) as client:
        assert client.get("/api/workspace").is_success
        assert client.get("/api/coding-agents/custom/account").status_code == 422
        codex = client.get("/api/coding-agents/codex/account")
        assert codex.headers["cache-control"] == "no-store"
        assert codex.json() == {
            "status": "signed_in",
            "email": "developer@example.test",
            "plan": "Plus",
            "usage": [{"minutes": 300, "used_percent": 0}, {"minutes": 10080, "used_percent": 31}],
        }
        assert client.get("/api/coding-agents/claude/account").json() == {
            "status": "signed_in",
            "email": "dev@example.test",
            "plan": "pro",
        }
        assert "gateway" not in vars(app.state.memcanvas)


@pytest.mark.parametrize(
    ("account", "status"),
    [
        (None, {"status": "signed_out"}),
        ({"type": "apiKey", "key": "never-forward"}, {"status": "signed_in", "plan": "API Key"}),
        ({"type": "chatgpt"}, {"status": "signed_in", "plan": None, "email": None}),
    ],
)
def test_account_status_survives_missing_usage(tmp_path, monkeypatch, account, status):
    install(
        tmp_path,
        monkeypatch,
        "codex",
        f"""
def reply(result):
    print(json.dumps(dict(id=json.loads(input())['id'], result=result)), flush=True)
reply({{}})
assert json.loads(input())['method'] == 'initialized'
reply(dict(account={account!r}))
""",
    )
    assert asyncio.run(account_summary("codex", {})) == status


def test_never_probe_project_executable_or_relay_raw_errors(tmp_path, monkeypatch):
    marker = tmp_path / "started"
    cli = install(
        tmp_path,
        monkeypatch,
        "claude",
        f"""
open({str(marker)!r}, 'w').close()
print('diagnostic includes private account data')
""",
    )
    assert asyncio.run(account_summary("claude", {"claude": str(cli)})) == {"status": "custom"}
    assert not marker.exists()
    assert asyncio.run(account_summary("claude", {})) == {"status": "unavailable"}
    assert marker.exists()
    monkeypatch.setenv("MEMCANVAS_CLAUDE_BIN", str(tmp_path / "missing"))
    assert asyncio.run(account_summary("claude", {})) == {"status": "not_installed"}


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_proposal_uses_selected_cli_without_project_access(tmp_path, monkeypatch, agent):
    state = SimpleNamespace(coding_preferences=lambda: SimpleNamespace(cli_overrides={}))
    cli = install(
        tmp_path,
        monkeypatch,
        agent,
        """
args = sys.argv[1:]
assert not os.listdir('.')
assert args[args.index('--model') + 1] == 'fixture-model'
if args[0] == 'exec':
    assert '--ephemeral' in args and 'read-only' in args and '--ignore-user-config' in args
    assert 'shell_tool' in args and 'multi_agent' in args
else:
    assert args[0] == '-p' and '--no-session-persistence' in args
    assert args[args.index('--tools') + 1] == ''
    assert '--strict-mcp-config' in args
assert 'draft this' in sys.stdin.read()
print(json.dumps(dict(items=[])))
""",
    )
    context = {
        "model_processing_scope": planner_scope(state, agent, "fixture-model"),
        "context_summary": {"goal": "draft this"},
    }
    result = asyncio.run(generate_cli(planner_command(state, context), context))
    assert json.loads(result) == {"items": []}
    monkeypatch.setenv("MEMCANVAS_" + agent.upper() + "_BIN", str(cli) + "-changed")
    with pytest.raises(RuntimeError, match="unavailable or changed"):
        planner_command(state, context)
