"""C0 protocol tests run only disposable local CLI scripts."""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from memcanvas_server.app import create_app
from memcanvas_server.coding import catalog
from memcanvas_server.coding.accounts import account_agents
from memcanvas_server.coding.catalog import service as catalog_service
from memcanvas_server.coding.catalog.probes import process
from memcanvas_server.coding.dialects.claude_session import ClaudeSession
from memcanvas_server.coding.dialects.gemini import sign_in_line
from memcanvas_server.coding.driver import (
    AgentDriver,
    DriverCapabilities,
    get_dialect,
    list_dialects,
    register_dialect,
    resolve_coding_transport,
    unregister_dialect,
)
from test_codex_app_server import desk as desk
from test_codex_app_server import launch, wait
from test_local_cli_agents import install

CATALOG = "/api/coding-agents/catalog"
REFRESH = CATALOG + "/refresh"
LOGIN = (
    "https://accounts.google.com/o/oauth2/v2/auth?client_id=fixture"
    "&redirect_uri=https%3A%2F%2Fcodeassist.google.com%2Fauthcode&state=private"
)


def entries(client):
    response = client.get(CATALOG)
    response.raise_for_status()
    return {item["agent_id"]: item for item in response.json()}


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / ".codex"))
    for key in list_dialects():
        monkeypatch.setenv(f"MEMCANVAS_{key.upper()}_BIN", str(tmp_path / "missing"))
    monkeypatch.delenv("MEMCANVAS_CUSTOM_CODING_CMD", raising=False)


CODEX = """
from pathlib import Path
assert sys.argv[1:] == ["-c","project_root_markers=[]","-c","approval_policy=on-request",
    "-c","features.plugins=false","app-server", "--listen", "stdio://"]
assert Path.home().resolve() != Path.cwd()
assert Path.home()/".codex" == Path(os.environ["CODEX_HOME"])
assert not os.listdir(".")
def respond(method, **reply):
    msg = json.loads(input())
    assert msg['method'] == method
    print(json.dumps(dict(id=msg['id'], **reply)), flush=True)
    return msg
respond("initialize",result={})
assert json.loads(input())["method"] == "initialized"
account = respond("account/read", result=dict(account=dict(type="apiKey")))
assert account["params"]=={"refreshToken":False}
respond("config/read",result=dict(config={}))
"""


def test_catalog_endpoints_and_isolated_codex(tmp_path, monkeypatch):
    marker = tmp_path / "count"
    install(
        tmp_path,
        monkeypatch,
        "codex",
        CODEX
        + f"""
with open({str(marker)!r}, "a") as out:
    out.write("x")
respond("model/list",result=dict(nextCursor="page",data=[dict(
    id="c0",displayName="C0",description="local",isDefault=True,
    supportedReasoningEfforts=[dict(reasoningEffort="low"),dict(reasoningEffort="high")],
    defaultReasoningEffort="high")]))
second=respond("model/list",result=dict(data=[dict(id="c1"),dict(id="hidden",hidden=True)]))
assert second["params"]["cursor"] == "page"
""",
    )
    monkeypatch.setenv("MEMCANVAS_CLAUDE_BIN", sys.executable)
    with TestClient(create_app(tmp_path / "ws", auto_seed_demo=False)) as client:
        assert not marker.exists()
        cold = entries(client)
        assert list(cold) == list(list_dialects())
        assert cold["codex"]["source"] == cold["claude"]["source"] == "unavailable"
        assert cold["codex"]["status"] == "loading" and not cold["claude"]["models"]
        assert cold["claude"]["supports_custom_model"]
        assert cold["gemini"]["source"] == "unavailable"
        assert not cold["gemini"]["available"]
        assert cold["gemini"]["error"] == "not_installed"
        assert client.get("/api/coding-agents/gemini/account").json() == {"status": "not_installed"}
        (live,) = client.post(REFRESH, params={"agent": "codex"}).json()
        assert live["source"] == "live" and live["updated_at"] and live["error"] is None
        assert [m["id"] for m in live["models"]] == ["c0", "c1"]
        assert live["models"][0] == dict(
            id="c0",
            is_legacy=False,
            detail=None,
            resolved_model=None,
            effort_options=[dict(value=x, description=None) for x in ("low", "high")],
            label="C0",
            description="local",
            is_default=True,
            efforts=["low", "high"],
            default_effort="high",
        )
        count = marker.read_text()
        assert entries(client)["codex"] == live and marker.read_text() == count
        assert len(client.post(REFRESH).json()) == len(cold)
        assert marker.read_text() == count + "x"
        assert client.post(REFRESH, params={"agent": "no_such_driver"}).status_code == 422


def test_single_flight_expiry_override_and_failed_refresh(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-credential")
    monkeypatch.setenv("MEMCANVAS_CODEX_BIN", sys.executable)
    now = 1000
    monkeypatch.setattr(catalog_service, "time", type("Clock", (), {"monotonic": lambda: now}))
    commands = []

    async def scenario():
        nonlocal now
        gate = asyncio.Event()

        async def discover(driver, command):
            commands.append(command)
            await gate.wait()
            if len(commands) == 3:
                raise TimeoutError
            return process.Listing(catalog.parse_models({"data": [{"id": "fixture"}]}))

        monkeypatch.setitem(catalog_service._PROBES, "codex", discover)
        service = catalog.AgentModelCatalog(ttl=5)

        def current():
            return next(e for e in service.snapshot({}) if e.agent_id == "codex")

        assert current().source == "unavailable"
        tasks = [asyncio.create_task(service.refresh({}, "codex")) for _ in range(12)]
        await asyncio.sleep(0)
        assert len(commands) == 1 and all(not t.done() for t in tasks)
        gate.set()
        await asyncio.gather(*tasks)
        assert len(commands) == 1 and current().source == "live"
        now += 6
        assert current().source == "cached" and current().stale
        await service.refresh({}, "codex")
        assert len(commands) == 2
        (failed,) = await service.refresh({}, "codex")
        assert failed.source == "unavailable" and not failed.models and failed.error == "timeout"
        override = install(tmp_path, monkeypatch, "other", "")
        selected = {"codex": str(override)}
        service.snapshot(selected)
        await asyncio.sleep(0)
        assert len(commands) == 3
        (restored,) = await service.refresh(selected, "codex")
        assert len(commands) == 3 and restored.error == "override_blocked"
        assert current().source == "unavailable"

    asyncio.run(scenario())


def test_codex_signed_out_and_acp_hot_updates(tmp_path, monkeypatch):
    install(
        tmp_path,
        monkeypatch,
        "codex",
        CODEX
        + """
respond("model/list",error=dict(code=401,message="auth missing, private"))
""",
    )
    service = catalog.AgentModelCatalog()
    (entry,) = asyncio.run(service.refresh({}, "codex"))
    assert not entry.models and entry.source == "unavailable" and entry.error == "signed_out"
    agent = get_dialect("agy")
    service.record_live_models(
        agent,
        {
            "models": {
                "currentModelId": "a",
                "availableModels": [{"modelId": "a", "name": "Agent A"}],
            }
        },
        project="A",
    )
    service.record_live_models(agent, {"models": []}, project="A")
    (live,) = asyncio.run(service.refresh({}, "agy", project="A"))
    assert live.source == "live" and live.models[0].is_default and live.models[0].label == "Agent A"
    (cold,) = asyncio.run(service.refresh({}, "agy"))
    assert cold.source == "unavailable"


def test_account_registry_and_contract(tmp_path):
    class Extra(AgentDriver):
        id = "another_cli"
        name = description = "CLI"
        capabilities = DriverCapabilities(account_probe=True)

    register_dialect(Extra)
    try:
        with TestClient(create_app(tmp_path / "ws", auto_seed_demo=False)) as client:
            api = client.app.openapi()
            agents = set(account_agents())
            assert agents == {"another_cli", "codex", "claude", "gemini", "agy"}
            assert set(client.get("/api/coding-agents").json()["account_agents"]) == agents
            path = api["paths"]["/api/coding-agents/{agent}/account"]
            assert set(path["get"]["parameters"][0]["schema"]["enum"]) == agents
            assert set(api["components"]["schemas"]["AccountAgent"]["enum"]) == agents
            assert set(api["components"]["schemas"]["CodingAgentId"]["enum"]) == set(
                list_dialects()
            )
            for name, method in [(CATALOG, "get"), (REFRESH, "post")]:
                body = api["paths"][name][method]["responses"]["200"]["content"]
                assert body["application/json"]["schema"]["items"]["$ref"].endswith(
                    "/AgentModelCatalogEntry"
                )
            assert "another_cli" in entries(client)
            assert client.get("/api/coding-agents/another_cli/account").is_success
            assert client.get("/api/coding-agents/dsh/account").status_code == 422
    finally:
        unregister_dialect(Extra.id)


CLAUDE = """
def send(**msg):
    print(json.dumps(msg), flush=True)
def read():
    return json.loads(input())
def ask(rid, name, args):
    send(type="control_request", request_id=rid, request=dict(
        subtype="can_use_tool", tool_name=name, tool_use_id=rid, input=args))
    msg = read()
    assert msg["type"] == "control_response"
    response = msg["response"]
    assert response["request_id"] == rid and response["subtype"] == "success"
    return response["response"]
assert "-p" in sys.argv and "--verbose" in sys.argv
for flag in ("--input-format", "--output-format"):
    assert sys.argv[sys.argv.index(flag)+1] == "stream-json"
assert sys.argv[sys.argv.index("--permission-prompt-tool")+1] == "stdio"
model = sys.argv[sys.argv.index("--model")+1]
first = read()
assert first["request"]["subtype"] == "initialize"
send(type="control_response",response=dict(request_id=first["request_id"],subtype="success",
     response=dict(models=[dict(value="opus",displayName="Opus",supportedEffortLevels=["high"])])))
user = read()
assert user["type"] == "user" and "Check" in user["message"]["content"]
send(type="system",subtype="init",session_id="thread",model=model,supportedModels=[
    dict(value=model, displayName="Selected", supportedEffortLevels=["low","max"])])
"""


def test_claude_bidirectional_approval_question_steer_usage_and_resume(desk, tmp_path, monkeypatch):
    client, _ = desk
    install(
        tmp_path,
        monkeypatch,
        "claude",
        CLAUDE
        + """
if "--resume" in sys.argv:
    assert sys.argv[sys.argv.index("--resume")+1] == "thread"
    send(type="result",result="resumed",session_id="thread")
    sys.exit(0)
assert sys.argv[sys.argv.index("--permission-mode")+1] == "default"
for delta in [dict(type="thinking_delta",thinking="thinking"),dict(type="text_delta",text="ready")]:
    send(type="stream_event",event=dict(type="content_block_delta",delta=delta))
args = dict(command="git status")
send(type="assistant",message=dict(model=model,content=[
    dict(type="text",text="ready"),dict(type="thinking",thinking="thinking"),
    dict(type="tool_use",name="Bash",id="one",input=args)],
    usage=dict(input_tokens=70,cache_read_input_tokens=20,cache_creation_input_tokens=5,output_tokens=5)))
assert ask("one","Bash",args) == dict(behavior="allow",updatedInput=args)
send(type="user",message=dict(content=[dict(type="tool_result",tool_use_id="one",content="clean")]))
assert ask("two","Write",dict(file_path="example"))["behavior"] == "deny"
questions = [dict(question="Which?",header="Choice",options=[dict(label="A")],multiSelect=True)]
response = ask("three","AskUserQuestion",dict(questions=questions))
assert response["updatedInput"] == dict(questions=questions,answers={"Which?":"A, B"})
send(type="stream_event",event=dict(delta=dict(type="text_delta",text=" answered")))
assert read()["message"]["content"] == "more"
send(type="result",result="ready answered",session_id="thread",
    usage=dict(input_tokens=120,output_tokens=10),modelUsage={model:dict(contextWindow=200000)})
""",
    )
    path = launch(desk, "fixture", coding_agent="claude")
    first = wait(client, path, "pending_approvals")
    assert first["streaming_text"] == "ready"
    row = entries(client)["claude"]
    assert row["source"] == "live" and row["models"][0]["efforts"] == ["low", "max"]
    for verdict, name in [(True, "Bash"), (False, "Write")]:
        current = wait(client, path, "pending_approvals")["pending_approvals"][0]
        assert current["name"] == name
        body = dict(approval_id=current["approval_id"], approved=verdict)
        assert client.post(path + "/approve", json={**body, "approve_all_in_run": True}).is_error
        assert client.post(path + "/approve", json=body).is_success
        assert client.post(path + "/approve", json=body).is_error
    q = wait(client, path, "pending_questions")["pending_questions"][0]
    assert q["questions"][0]["multi_select"]
    answer = dict(question_id=q["question_id"], answers=[])
    assert client.post(path + "/answer", json=answer).is_error
    answer["answers"].append(dict(question="Which?", selected=["A"], other_text="B"))
    assert client.post(path + "/answer", json=answer).is_success
    from test_m2_coordination import _wait_until

    _wait_until(lambda: client.get(path).json().get("streaming_text") == "ready answered")
    sid = first["run"]["session_id"]
    steer = dict(session_id=sid, turn_id=first["codex_turn"]["turn_id"], text="more")
    assert client.post(path + "/steer", json=steer).is_success
    run = wait(client, path)
    assert run["status"] == "completed", run
    assert run["final_answer"] == "ready answered"
    assert run["traces"][0]["tool_calls"][0]["summary"]["output"] == "clean"
    summary = run["cost"]["coding_summary"]
    assert summary["external_session_id"] == "thread" and summary["accepted_inputs"] == ["more"]
    assert summary["usage"]["input_tokens"] == 120
    assert summary["packet_budget"]["context_tokens"] == 95
    assert summary["packet_budget"]["context_window"] == 200000
    assert not client.get("/api/agent/inbox").json()
    events = [
        json.loads(line[6:])
        for line in client.get(path + "/events").text.splitlines()
        if line.startswith("data: ")
    ]
    assert sum(e["payload"].get("reasoning") == "thinking" for e in events) == 1
    assert sum(e["event_type"] == "tool.interaction_resolved" for e in events) == 3
    again = launch(desk, "fixture", coding_agent="claude", session_id=sid)
    assert wait(client, again)["final_answer"] == "resumed"
    assert ClaudeSession.command([], "high")[-2:] == ["--effort", "high"]
    assert "--effort" not in ClaudeSession.command([], "unknown")


def test_claude_interrupt(desk, tmp_path, monkeypatch):
    marker = tmp_path / "interrupt"
    install(
        tmp_path,
        monkeypatch,
        "claude",
        CLAUDE
        + f"""
msg=read()
assert msg["type"]=="control_request" and msg["request"]["subtype"]=="interrupt"
open({str(marker)!r},"w").close()
""",
    )
    client, _ = desk
    path = launch(desk, "fixture", coding_agent="claude")
    wait(client, path, "codex_turn")
    assert client.post(path + "/cancel").json()["cancelled"]
    assert wait(client, path)["status"] == "cancelled" and marker.exists()


@pytest.mark.parametrize("scenario", ["flags", "control", "after_input"])
def test_claude_fallback_never_replays_delivered_input(desk, tmp_path, monkeypatch, scenario):
    log = tmp_path / "attempts"
    install(
        tmp_path,
        monkeypatch,
        "claude",
        f"""
assert sys.argv[sys.argv.index("--effort")+1]=="high"
assert sys.argv[sys.argv.index("--model")+1]=="fixture"
with open({str(log)!r},"a") as out:
    out.write("control " if "--input-format" in sys.argv else "fallback")
if "--input-format" not in sys.argv:
    assert sys.argv[1:4] == ["-p","--output-format","stream-json"]
    assert "Check" in sys.stdin.read()
    print(json.dumps(dict(type="result",result="legacy")))
    sys.exit(0)
if {scenario!r} == "flags":
    sys.exit("unknown option --input-format")
if {scenario!r} == "control":
    print(json.dumps(dict(type="control_response",response=dict(subtype="error"))))
    sys.exit(0)
"""
        + CLAUDE
        + "sys.exit(1)",
    )
    path = launch(desk, "fixture", coding_agent="claude", reasoning_effort="high")
    run = wait(desk[0], path)
    if scenario == "after_input":
        assert run["status"] == "failed" and log.read_text() == "control "
    else:
        assert run["final_answer"] == "legacy" and log.read_text() == "control fallback"
        assert run["cost"]["coding_summary"]["control_fallback"]


GEMINI = """
assert os.environ["NO_BROWSER"]=="true"
if sys.argv[1:]==["--acp","--approval-mode","default"]:
    msg = json.loads(input())
    assert msg["method"]=="initialize"
    print(json.dumps(dict(id=msg["id"],result=dict(loggedIn=True,private="hidden"))))
    sys.exit()
assert sys.argv[1:4]==["--acp","--approval-mode","default"]
assert sys.argv[sys.argv.index("--model")+1]=="fixture"
def send(**msg):
    print(json.dumps(dict(jsonrpc="2.0",**msg)),flush=True)
def recv(method):
    msg=json.loads(input())
    assert msg["method"]==method
    return msg
send(id=recv("initialize")["id"],result=dict(protocolVersion=1))
if "--resume" in sys.argv:
    assert sys.argv[sys.argv.index("--resume")+1]=="native"
    load=recv("session/load")
    assert load["params"]["sessionId"]=="native"
    send(id=load["id"],result={})
else:
    send(id=recv("session/new")["id"],result=dict(sessionId="native",configOptions=[
        dict(category="model",currentValue="fixture",options=[dict(name="Fixture",value="fixture")]),
        dict(category="thought_level",currentValue="high",options=[
            dict(value="low"),dict(value="high")])]))
prompt=recv("session/prompt")
assert prompt["params"]["sessionId"]=="native"
send(method="session/request_permission",id=20,params=dict(sessionId="native",
     toolCall=dict(toolCallId="one",title="Edit",rawInput=dict(path="x")),
     options=[dict(kind=k,optionId=k) for k in ["allow_always","allow_once","reject_once"]]))
decision=json.loads(input())["result"]["outcome"]["optionId"]
send(method="session/update",params=dict(sessionId="native",update=dict(
     sessionUpdate="agent_message_chunk",content=decision)))
send(id=prompt["id"],result=dict(stopReason="end_turn"))
"""


def test_gemini_acp_approval_hot_update_and_native_resume(desk, tmp_path, monkeypatch):
    client, _ = desk
    binary = install(tmp_path, monkeypatch, "gemini", GEMINI)
    monkeypatch.delenv("MEMCANVAS_GEMINI_BIN")
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    driver = get_dialect("gemini")
    assert driver.executable() == [str(binary)] and resolve_coding_transport(driver) == "acp"
    assert get_dialect("gemini", {"gemini": sys.executable}).executable() == [sys.executable]
    assert client.get("/api/coding-agents/gemini/account").json() == {"status": "signed_in"}
    assert entries(client)["gemini"]["error"] == "session_required"
    sid = None
    for mode, allow in [("ask", True), ("ask", False), ("auto", True), ("read-only", False)]:
        path = launch(desk, "fixture", coding_agent="gemini", permission_mode=mode, session_id=sid)
        if mode == "ask":
            item = wait(client, path, "pending_approvals")["pending_approvals"][0]
            assert item["name"] == "Edit" and item["args"] == {"path": "x"}
            assert client.post(
                path + "/approve", json=dict(approval_id=item["approval_id"], approved=allow)
            ).is_success
        run = wait(client, path)
        assert run["status"] == "completed", run
        assert run["final_answer"] == ("allow_once" if allow else "reject_once")
        assert run["cost"]["coding_summary"]["external_session_id"] == "native"
        sid = run["session_id"]
        row = entries(client)["gemini"]
        assert row["source"] == "live" and row["models"][0]["efforts"] == ["low", "high"]
        assert row["models"][0]["default_effort"] == "high"
        assert not client.get("/api/agent/inbox").json()


@pytest.mark.parametrize("pipe", ["stdout", "stderr"])
def test_gemini_oauth_no_hang_or_url_disclosure(desk, tmp_path, monkeypatch, pipe):
    assert sign_in_line(LOGIN) and not sign_in_line(LOGIN.replace("authcode", "other"))
    install(
        tmp_path,
        monkeypatch,
        "gemini",
        f"""
import time
assert os.environ["NO_BROWSER"]=="true"
print({LOGIN!r}, file=sys.{pipe},flush=True)
time.sleep(60)
""",
    )
    client, _ = desk
    assert client.get("/api/coding-agents/gemini/account").json() == {"status": "signed_out"}
    run = wait(client, launch(desk, "fixture", coding_agent="gemini"))
    assert run["status"] == "failed"
    assert "需要登录 Gemini CLI" in run["terminated_reason"]
    assert "state=private" not in json.dumps(run)


def test_claude_read_only_denies_tools_and_auto_honors_remaining_prompts(
    desk, tmp_path, monkeypatch
):
    client, _ = desk
    install(
        tmp_path,
        monkeypatch,
        "claude",
        CLAUDE
        + """
permission = sys.argv[sys.argv.index("--permission-mode")+1]
assert permission in ("plan", "acceptEdits")
assert ask("cmd", "Bash", dict(command="touch example"))["behavior"] == "deny"
send(type="result", result=permission)
""",
    )
    run = wait(client, launch(desk, "fixture", coding_agent="claude", permission_mode="read-only"))
    assert run["final_answer"] == "plan"
    path = launch(desk, "fixture", coding_agent="claude", permission_mode="auto")
    row = wait(client, path, "pending_approvals")["pending_approvals"][0]
    assert client.post(
        path + "/approve", json=dict(approval_id=row["approval_id"], approved=False)
    ).is_success
    assert wait(client, path)["final_answer"] == "acceptEdits"


def test_gemini_cancel_pending_prompt_reaps_process_and_inbox(desk, tmp_path, monkeypatch):
    client, _ = desk
    marker = tmp_path / "stopped"
    install(
        tmp_path,
        monkeypatch,
        "gemini",
        GEMINI.split("decision=json.loads")[0]
        + f"""
assert recv("session/cancel")["params"]["sessionId"] == "native"
open({str(marker)!r},"w").close()
""",
    )
    path = launch(desk, "fixture", coding_agent="gemini")
    row = wait(client, path, "pending_approvals")["pending_approvals"][0]
    assert client.post(path + "/cancel").json()["cancelled"]
    assert wait(client, path)["status"] == "cancelled" and marker.exists()
    assert not client.get("/api/agent/inbox").json()
    assert client.post(
        path + "/approve", json=dict(approval_id=row["approval_id"], approved=True)
    ).is_error


def test_opaque_gemini_initialize_is_not_a_login(tmp_path, monkeypatch):
    from memcanvas_server.coding.accounts import account_summary

    install(
        tmp_path,
        monkeypatch,
        "gemini",
        """
assert sys.argv[1:]==["--acp","--approval-mode","default"]
req=json.loads(input())
assert req["method"]=="initialize"
print(json.dumps(dict(id=req["id"],result=dict(authMethods=[dict(id="oauth")]))), flush=True)
""",
    )
    assert asyncio.run(account_summary("gemini", {})) == {"status": "unavailable"}


def test_stalled_probe_expires_and_reaps_its_isolated_home(tmp_path, monkeypatch):
    marker = tmp_path / "probe"
    install(
        tmp_path,
        monkeypatch,
        "codex",
        CODEX
        + f"""
import time
Path({str(marker)!r}).write_text(str(Path.cwd()))
time.sleep(60)
""",
    )
    monkeypatch.setattr(process, "PROBE_TIMEOUT", 1.0)
    (entry,) = asyncio.run(catalog.AgentModelCatalog().refresh({}, "codex"))
    assert entry.source == "unavailable" and entry.error == "timeout"
    assert not Path(marker.read_text()).exists()
