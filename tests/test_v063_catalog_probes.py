"""Real subprocess boundaries with scripted, disposable peers only."""

import asyncio
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from memcanvas_server.app import create_app
from memcanvas_server.coding.accounts import account_summary
from memcanvas_server.coding.catalog import AgentModelCatalog, EffortOption, parse_models
from memcanvas_server.coding.catalog.probes import process
from memcanvas_server.coding.driver import get_dialect, list_dialects
from test_c0_multi_cli_catalog import REFRESH, entries
from test_c1_routing_and_queue import CODEX as TURN
from test_codex_app_server import desk as desk
from test_codex_app_server import wait
from test_composer_attachments import PNG_1X1
from test_local_cli_agents import install


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for key in list_dialects():
        monkeypatch.setenv(f"MEMCANVAS_{key.upper()}_BIN", str(tmp_path / "missing"))
    for name in ("HOME", "CODEX_HOME", "CLAUDE_CONFIG_DIR", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path))
    for name in (
        "GIT_CONFIG",
        "NODE_OPTIONS",
        "PYTHONPATH",
        "MEMCANVAS_PRIVATE",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
    ):
        monkeypatch.setenv(name, "fake-only")
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)


def probe(agent):
    (entry,) = asyncio.run(AgentModelCatalog().refresh({}, agent))
    return entry


CHECK = """
from pathlib import Path
assert Path.cwd().name.startswith("memcanvas-catalog-") and not os.listdir(".")
assert Path.home() == Path(__file__).parent
assert not any(k.startswith(("GIT_","MEMCANVAS_")) for k in os.environ)
assert not {"NODE_OPTIONS","PYTHONPATH","GEMINI_API_KEY"} & os.environ.keys()
"""

CODEX = (
    CHECK
    + """
assert os.environ["OPENAI_API_KEY"]=="fake-only" and "ANTHROPIC_API_KEY" not in os.environ
assert sys.argv[1:5] == ["-c","project_root_markers=[]","-c","approval_policy=on-request"]
assert sys.argv[-3:] == ["app-server","--listen","stdio://"]
def reply(method, result, **params):
    msg=json.loads(input())
    assert msg["method"]==method
    if params: assert msg["params"]==params
    print(json.dumps(dict(method="event",id=msg["id"])),flush=True)
    error=dict(code=-32601,message="private")
    payload=dict(result=result) if result is not None else dict(error=error)
    print(json.dumps(dict(id=msg["id"],**payload)),flush=True)
reply("initialize",{})
assert json.loads(input())["method"]=="initialized"
reply("account/read",ACCOUNT,refreshToken=False)
"""
)

PAGES = """
reply("model/list",dict(data=[dict(id="gpt-6-sol")],nextCursor="p2"),includeHidden=False)
reply("model/list",dict(data=[dict(id="gpt-6.1-sol"),dict(hidden=True,id="private")]),includeHidden=False,cursor="p2")
"""


@pytest.mark.parametrize(
    ("account", "cache", "expected"),
    [
        ({"account": None, "requiresOpenaiAuth": True}, "fresh", "signed_out"),
        ({"account": None, "requiresOpenaiAuth": False}, "missing", "ready"),
        ({"account": {"type": "apiKey"}}, "stale", "ready"),
        ({"account": {"type": "chatgpt"}}, "missing", "offline"),
        ({"account": {"type": "chatgpt"}}, "stale", "offline"),
        ({"account": {"type": "chatgpt"}}, "fresh", "ready"),
        ({"account": {"type": "chatgpt"}}, "local", "ready"),
        ({"account": {"type": "chatgpt"}}, "updated", "ready"),
    ],
)
def test_codex_identity_offline_and_paging(tmp_path, monkeypatch, account, cache, expected):
    path = tmp_path / "models_cache.json"
    if cache in ("fresh", "stale", "updated"):
        path.write_text("{}")
        if cache != "fresh":
            os.utime(path, (1, 1))
    config = {"model": "gpt-6.1-sol", "model_reasoning_effort": "xhigh"}
    if cache == "local":
        config["model_catalog_json"] = "own.json"
    script = f"ACCOUNT={account!r}\n" + CODEX + f'reply("config/read",dict(config={config!r}))\n'
    if cache == "updated":
        script += f'Path({str(path)!r}).write_text("updated")\n'
    install(tmp_path, monkeypatch, "codex", script + PAGES)
    row = probe("codex")
    if expected == "ready":
        assert row.source == "live" and row.status == "ready"
        assert row.configured_model == "gpt-6.1-sol" and row.configured_effort == "xhigh"
        assert [(m.id, m.is_legacy) for m in row.models] == [
            ("gpt-6-sol", True),
            ("gpt-6.1-sol", False),
        ]
    else:
        assert not row.models and row.error == expected and row.source == "unavailable"
        assert row.status == ("signed_out" if expected == "signed_out" else "unavailable")


def test_codex_custom_account_and_legacy_flags(tmp_path, monkeypatch):
    account = "ACCOUNT=dict(account=None,requiresOpenaiAuth=False)\n"
    install(
        tmp_path,
        monkeypatch,
        "codex",
        account
        + CODEX.replace(
            'assert sys.argv[1:5] == ["-c","project_root_markers=[]",'
            '"-c","approval_policy=on-request"]',
            "",
        ),
    )
    assert asyncio.run(account_summary("codex", {})) == {
        "status": "signed_in",
        "plan": "Custom Provider",
    }
    install(
        tmp_path,
        monkeypatch,
        "codex",
        account
        + """
if "features.plugins=false" in sys.argv:
    sys.exit("unknown option features.plugins=false")
"""
        + CODEX
        + 'reply("config/read",None)\n'
        + PAGES,
    )
    assert probe("codex").status == "ready"


def test_legacy_classification_preserves_current_siblings_defaults_and_unknowns():
    rows = [
        {"id": i}
        for i in [
            "gpt-6-sol",
            "gpt-6.1-sol",
            "gpt-6.2-sol",
            "gpt-6-luna",
            "gpt-5-x",
            "gateway/x",
            "gpt-4",
        ]
    ]
    rows[-1]["isDefault"] = True
    assert [m.id for m in parse_models({"data": rows}, "codex") if m.is_legacy] == [
        "gpt-6-sol",
        "gpt-5-x",
    ]


CLAUDE = (
    CHECK
    + """
assert "OPENAI_API_KEY" not in os.environ and os.environ["ANTHROPIC_API_KEY"]=="fake-only"
assert sys.argv[1:]==["-p","--input-format","stream-json","--output-format","stream-json",
    "--verbose","--strict-mcp-config","--mcp-config",'{"mcpServers":{}}',"--no-session-persistence","--setting-sources","user"]
frames=[json.loads(line) for line in sys.stdin]
assert [r["request"]["subtype"] for r in frames]==["list_models","get_settings","initialize"]
assert all(r["type"]=="control_request" for r in frames)
def reply(index,**data):
    print(json.dumps(dict(type="control_response",response=dict(request_id=frames[index]["request_id"],
        subtype="success",response=data))),flush=True)
"""
)


def test_claude_zero_chat_aliases_and_derived_levels(tmp_path, monkeypatch):
    install(
        tmp_path,
        monkeypatch,
        "claude",
        CLAUDE
        + """
reply(1,applied=dict(model="opus",effort="high"))
reply(2,account=dict(tokenSource="oauth"))
reply(0,models=[
    dict(value="default",resolvedModel="claude-opus-5"),
    dict(value="opus",displayName="Opus",resolvedModel="claude-opus-5",supportsEffort=True,
        supportedEffortLevels=["max","other","default","high","low","low","xhigh",dict(value="medium",description="Balanced")]),
    dict(value="claude-opus-5",displayName="Opus",resolvedModel="claude-opus-5"),
    dict(value="sonnet",displayName="Sonnet",resolvedModel="claude-sonnet-5"),
    dict(value="disabled",disabled=True)])
""",
    )
    entry = probe("claude")
    assert entry.status == "ready" and (entry.configured_model, entry.configured_effort) == (
        "opus",
        "high",
    )
    alias, full, other = entry.models
    assert alias.id == "opus" and alias.resolved_model == full.id and full.is_default
    assert alias.detail != full.detail and full.detail and alias.detail and other.detail is None
    assert alias.efforts == ["low", "other", "medium", "high", "xhigh", "max"]
    assert alias.effort_options[2].description == "Balanced"
    alias.effort_options.append(EffortOption(value="persistent"))
    assert alias.model_dump()["efforts"] == [o.value for o in alias.effort_options]


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
@pytest.mark.parametrize(
    ("body", "code"),
    [
        ('print("x" * (2**20+1),flush=True)', "output_limit"),
        ('for i in range(90): print("x"*65536,flush=True)', "output_limit"),
        ("time.sleep(60)", "timeout"),
        ("sys.exit(2)", "unsupported"),
    ],
)
def test_claude_limits_always_reap_group(tmp_path, monkeypatch, body, code):
    marker = tmp_path / "group"
    install(
        tmp_path,
        monkeypatch,
        "claude",
        CLAUDE
        + f"""
import time,subprocess
subprocess.Popen([sys.executable,"-c","import time;time.sleep(60)"],stdout=subprocess.DEVNULL)
Path({str(marker)!r}).write_text(json.dumps([os.getpgrp(),os.getcwd()]))
{body}
""",
    )
    monkeypatch.setattr(process, "PROBE_TIMEOUT", 1.5)
    entry = probe("claude")
    assert not entry.models and entry.error == code
    group, cwd = json.loads(marker.read_text())
    assert not Path(cwd).exists()
    with pytest.raises(ProcessLookupError):
        os.killpg(group, 0)


def test_unsupported_and_override_never_spawn(tmp_path, monkeypatch):
    marker = tmp_path / "executed"
    script = f'open({str(marker)!r},"w").close()'
    executable = install(tmp_path, monkeypatch, "untrusted", script)
    install(tmp_path, monkeypatch, "dsh", script)
    monkeypatch.setenv("MEMCANVAS_CUSTOM_CODING_CMD", str(executable))
    with TestClient(create_app(tmp_path / "ws", auto_seed_demo=False)) as client:
        client.put(
            "/api/workspace/coding-preferences", json={"cli_overrides": {"codex": str(executable)}}
        ).raise_for_status()
        for rows in (entries(client), {e["agent_id"]: e for e in client.post(REFRESH).json()}):
            for agent in ("codex", "dsh", "custom"):
                row = rows[agent]
                assert row["status"] == "unavailable" and row["models"] == []
                assert row["error"] == ("override_blocked" if agent == "codex" else "unsupported")
                (single,) = client.post(REFRESH, params={"agent": agent}).json()
                assert single["error"] == row["error"]
        assert not marker.exists()


def test_agy_variants_and_gemini_never_start_session(tmp_path, monkeypatch):
    install(
        tmp_path,
        monkeypatch,
        "agy",
        CHECK
        + """
assert sys.argv[1:]==["models"]
print("x-low\\tExample Low\\nx-high\\tExample High\\ninvalid\\nx\\ty\\tz")
""",
    )
    assert [(m.id, m.label, m.efforts) for m in probe("agy").models] == [
        ("x-low", "Example Low", []),
        ("x-high", "Example High", []),
    ]
    log = tmp_path / "calls"
    install(
        tmp_path,
        monkeypatch,
        "gemini",
        f"""
assert os.environ["NO_BROWSER"]=="true"
for line in sys.stdin:
    msg=json.loads(line)
    with open({str(log)!r},"a") as out: out.write(msg["method"])
    print(json.dumps(dict(id=msg["id"],result=dict(loggedIn=True))),flush=True)
""",
    )
    assert probe("gemini").error == "session_required" and not log.exists()
    assert asyncio.run(account_summary("gemini", {}))["status"] == "signed_in"
    service = AgentModelCatalog()
    service.record_live_models(get_dialect("gemini"), {"models": ["private"]}, project="A")
    assert asyncio.run(service.refresh({}, "gemini", project="A"))[0].models[0].id == "private"
    for project in ("B", None):
        assert (
            asyncio.run(service.refresh({}, "gemini", project=project))[0].error
            == "session_required"
        )
    assert log.read_text() == "initialize"


def test_exec_new_resume_folder_and_image(tmp_path, monkeypatch):
    log = tmp_path / "argv"
    install(
        tmp_path,
        monkeypatch,
        "codex",
        f"""
assert sys.argv[1]=="exec" and sys.argv[-1]=="-"
assert "Check" in sys.stdin.read()
with open({str(log)!r},"a") as out: out.write(json.dumps(sys.argv)+"\\n")
print(json.dumps(dict(type="thread.started",thread_id="native")))
print(json.dumps(dict(type="item.completed",item=dict(type="agent_message",text="done"))))
""",
    )
    with TestClient(create_app(tmp_path / "ws", auto_seed_demo=False)) as client:
        cid = client.post("/api/canvases", json={"title": "Test"}).json()["id"]
        base = f"/api/canvases/{cid}"
        image = client.post(
            base + "/composer-attachments", files={"file": ("bug.png", PNG_1X1, "image/png")}
        ).json()
        sid = None
        for effort in ("medium", "high"):
            payload = dict(
                prompt="Check",
                coding_agent="codex",
                permission_mode="read-only",
                transport="stream-json",
                model="custom",
                reasoning_effort=effort,
                session_id=sid,
                attachments=[{"id": image["id"]}],
            )
            res = client.post(base + "/coding/runs", json=payload)
            res.raise_for_status()
            run = wait(client, "/api/agent/runs/" + res.json()["run_id"])
            assert run["status"] == "completed", run
            argv = json.loads(log.read_text().splitlines()[-1])
            assert "--skip-git-repo-check" in argv and argv[argv.index("-m") + 1] == "custom"
            assert argv[argv.index("-c") + 1] == "model_reasoning_effort=" + effort
            assert Path(argv[argv.index("-i") + 1]).is_file()
            if sid:
                assert argv[argv.index("resume") + 1] == "native"
            else:
                assert "resume" not in argv
            sid = run["session_id"]


def test_launch_inherits_only_omitted_and_patch_clears(desk, tmp_path, monkeypatch):
    client, base = desk
    install(tmp_path, monkeypatch, "codex", TURN)
    sid = client.post(
        base + "/sessions", json=dict(executor="codex", model="own", reasoning_effort="high")
    ).json()["id"]
    for overrides, expected in [
        ({}, ("own", "high")),
        ({"model": None}, (None, "high")),
        ({"reasoning_effort": ""}, ("own", None)),
        ({"model": "", "reasoning_effort": None}, (None, None)),
    ]:
        res = client.post(
            base + "/coding/runs", json=dict(session_id=sid, prompt="Check", **overrides)
        )
        res.raise_for_status()
        run = wait(client, "/api/agent/runs/" + res.json()["run_id"])
        assert run["status"] == "completed", run
        assert (run["config"]["model"], run["config"]["reasoning_effort"]) == expected
        summary = run["cost"]["coding_summary"]
        assert summary["requested_effort"] == expected[1]
        assert summary["resolved_effort"] == (None if expected[1] else "low")
    url = "/api/agent/sessions/" + sid
    assert client.patch(url, json={"title": "keep"}).json()["model"] == "own"
    assert client.patch(url, json={"model": None}).json()["reasoning_effort"] == "high"
    cleared = client.patch(url, json={"reasoning_effort": None}).json()
    assert cleared["model"] == "" and cleared["reasoning_effort"] is None


def test_codex_noisy_legacy_config_and_runnable_id(tmp_path, monkeypatch):
    install(
        tmp_path,
        monkeypatch,
        "codex",
        "ACCOUNT=dict(account=dict(type='apiKey'))\n"
        + CODEX
        + """
assert json.loads(input())["method"]=="config/read"
sys.stderr.write("x" * (2**21+1))
sys.stderr.flush()
reply("model/list",dict(data=[dict(id="listing",model="runnable")]),includeHidden=False)
""",
    )
    row = probe("codex")
    assert row.status == "ready" and row.models[0].id == "runnable"


def test_claude_signed_out_and_model_limit(tmp_path, monkeypatch):
    install(
        tmp_path,
        monkeypatch,
        "claude",
        CLAUDE
        + """
reply(2,account=dict(tokenSource="none",apiProvider="firstParty"))
reply(1,effective={})
reply(0,models=["placeholder"])
""",
    )
    row = probe("claude")
    assert row.status == "signed_out" and row.models == []
    install(tmp_path, monkeypatch, "agy", 'for i in range(513): print(f"variant-{i}\\tModel")')
    assert probe("agy").error == "model_limit"


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
def test_close_cancels_pending_probe_and_reaps_children(tmp_path, monkeypatch):
    marker = tmp_path / "child"
    install(
        tmp_path,
        monkeypatch,
        "claude",
        CLAUDE
        + f"""
import time,subprocess
subprocess.Popen([sys.executable,"-c","import time;time.sleep(60)"])
Path({str(marker)!r}).write_text(str(os.getpgrp()))
time.sleep(60)
""",
    )

    async def scenario():
        service = AgentModelCatalog()
        service.snapshot({})
        try:
            async with asyncio.timeout(4):
                while not marker.exists():
                    await asyncio.sleep(0.01)
        finally:
            await service.close()
        with pytest.raises(ProcessLookupError):
            os.killpg(int(marker.read_text()), 0)

    asyncio.run(scenario())
