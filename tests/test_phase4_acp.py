"""Validate ACP against an executable stdio server."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from contextlib import aclosing
from pathlib import Path

import pytest
from coding_process_checks import pid_is_running
from memcanvas.domain.errors import InvalidReferenceError
from memcanvas.engine.repo_sync import bind_workspace_repo, init_canvas_from_repo
from memcanvas.runtime import AgentEvent
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_server.coding.adapters import (
    AntigravityAdapter,
    CodexAdapter,
    PermissionMode,
    resolve_coding_transport,
)
from memcanvas_server.coding.checkout import prepare_execution_env
from memcanvas_server.coding.packet import build_coding_task_packet
from memcanvas_server.coding.runner import _PROCESS_GROUPS, stream_coding_run

_RUN_ID = "run-phase4"
_SOURCE = "source.py"
_UPDATE = "value = 2\n"


def _git(repo: Path, *args: str, input_text: str | None = None) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        input=input_text,
        text=True,
        capture_output=True,
        check=True,
        timeout=10,
    ).stdout.strip()


def _commit(repo: Path, message: str, parent: str | None = None) -> str:
    _git(repo, "add", "--all")
    tree = _git(repo, "write-tree")
    commit = _git(
        repo,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit-tree",
        tree,
        *(("-p", parent) if parent else ()),
        input_text=message + "\n",
    )
    _git(repo, "update-ref", "HEAD", commit)
    return commit


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for role in ("AUTHOR", "COMMITTER"):
        for field in ("NAME", "EMAIL"):
            monkeypatch.delenv(f"GIT_{role}_{field}", raising=False)
    repo = tmp_path.resolve() / "repo"
    repo.mkdir()
    _git(repo, "init", "--initial-branch=main")
    (repo / _SOURCE).write_text("value = 1\n", encoding="utf-8")
    _commit(repo, "Initial commit")
    return repo


_ACP_SERVER = """
import json
import os
import subprocess
import sys
import time
from pathlib import Path

assert sys.argv[1:3] == ["acp", "--stdio"]
assert "--model" not in sys.argv
scenario = os.environ["MEMCANVAS_TEST_ACP_SCENARIO"]

def receive():
    frame = json.loads(sys.stdin.readline())
    assert frame["jsonrpc"] == "2.0"
    return frame

def send(**message):
    print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)

def update(event_kind, **fields):
    send(method="session/update", params={
        "sessionId": session,
        "update": {"sessionUpdate": event_kind, **fields},
    })

req = receive()
assert (req["method"], req["id"]) == ("initialize", 1)
assert req["params"] == {
    "protocolVersion": 1,
    "clientCapabilities": {
        "fs": {"readTextFile": True, "writeTextFile": False},
        "terminal": False,
    },
    "clientInfo": {"name": "memcanvas", "version": "1.1.0"},
}
print("ACP server starting", flush=True)
send(id=987, result={"protocolVersion": 999})
init_result = {"protocolVersion": 1}
if scenario in {"modes-new", "modes-load"}:
    init_result["agentCapabilities"] = {
        "_meta": {"antigravity": {"systemPrompt": {"append": True}}}
    }
send(id=1, result=init_result)

req = receive()
params = {"cwd": str(Path.cwd()), "mcpServers": []}
session = "new-session"
if scenario in {"auth-load", "auth-new"}:
    assert req["method"] == ("session/load" if scenario == "auth-load" else "session/new")
    send(id=req["id"], error={"code": -32000, "message": "Login needed"})
    time.sleep(60)
if scenario in {"resume", "resume-fallback", "resume-with-result", "modes-load"}:
    assert (req["method"], req["id"]) == ("session/load", 2)
    assert req["params"] == {"sessionId": "previous-session", **params}
    if scenario == "resume-fallback":
        send(id=2, error={"code": -32001, "message": "Session unavailable"})
        req = receive()
    elif scenario == "resume-with-result":
        session = "loaded-session"
        send(id=2, result={"sessionId": session})
    elif scenario == "modes-load":
        session = "previous-session"
        send(id=2, result={
            "sessionId": session,
            "modes": {
                "currentModeId": "plan",
                "availableModes": [{"id": "default"}, {"id": "auto"}, {"id": "plan"}],
            },
        })
        req = receive()
        assert req["method"] == "session/set_mode"
        assert req["params"] == {"sessionId": session, "modeId": "auto"}
        send(id=req["id"], result={})
    else:
        session = "previous-session"
        send(id=2, result=None)
if session == "new-session":
    if scenario == "modes-new":
        assert req["method"] == "session/new" and req["id"] == 3
        host_append = req["params"]["_meta"]["antigravity"]["systemPrompt"]["append"]
        assert "NEVER call run_command" in host_append
        send(id=3, result={
            "sessionId": session,
            "modes": {
                "currentModeId": "default",
                "availableModes": [{"id": "default"}, {"id": "auto"}, {"id": "plan"}],
            },
        })
        req = receive()
        assert req["method"] == "session/set_mode"
        assert req["params"] == {"sessionId": session, "modeId": "plan"}
        send(id=req["id"], result={})
    elif scenario == "new-folder":
        assert req["method"] == "session/new" and req["id"] == 3
        assert req["params"]["cwd"] == str(Path.cwd())
        send(id=3, result={"sessionId": session})
    else:
        assert (req["method"], req["id"], req["params"]) == ("session/new", 3, params)
        if scenario in {"config", "fallback"}:
            if scenario == "config":
                send(id=3, result=dict(sessionId=session, configOptions=[
                    dict(id="model",currentValue="other",options=[dict(options=[
                        dict(value="family:low"),dict(value="family:high")])]),
                    dict(id="thought_level",currentValue="low",options=["low"])]))
                req = receive()
                assert req["method"] == "session/set_config_option"
                assert req["params"] == dict(
                    sessionId=session, configId="model", value="family:high"
                )
            else:
                send(id=3, result=dict(sessionId=session, models=dict(currentModelId="other",
                    availableModels=[dict(modelId="family-low"),dict(modelId="family-high")])))
                req = receive()
                assert req["method"] == "session/set_model"
                assert req["params"] == dict(sessionId=session, modelId="family-high")
            send(id=req["id"], result=dict(configOptions=[
                dict(id="thought_level", currentValue="low",options=["low","high"])]))
            req = receive()
            assert req["method"] == "session/set_config_option"
            assert req["params"] == dict(sessionId=session, configId="thought_level", value="high")
            send(id=req["id"], result={})
        else:
            send(id=3, result={"sessionId": session})

req = receive()
assert req["method"] == "session/prompt" and req["params"]["sessionId"] == session
if scenario != "new-folder":
    assert req["params"]["prompt"] == [{"type": "text", "text": "更新 source.py"}]
prompt_id = req["id"]
if scenario == "cancel":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    Path("pids.json").write_text(json.dumps([os.getpid(), child.pid]), encoding="utf-8")
    update("agent_message_chunk", content="Partial")
    Path("cancel.json").write_text(json.dumps(receive()), encoding="utf-8")
    time.sleep(60)
elif scenario == "prompt-error":
    send(id=prompt_id, error={"code": -32001, "message": "Prompt rejected"})
elif scenario == "prompt-eof":
    sys.exit(0)
elif scenario == "abort-after-deny":
    update(
        "tool_call",
        toolCallId="cmd-1",
        title="ls -la",
        kind="execute",
        rawInput={"CommandLine": "ls -la"},
    )
    send(
        id="permission",
        method="session/request_permission",
        params={
            "sessionId": session,
            "toolCall": {"toolCallId": "cmd-1", "title": "ls -la", "kind": "execute"},
            "options": [
                {"kind": "allow_once", "optionId": "allow"},
                {"kind": "reject_once", "optionId": "deny"},
            ],
        },
    )
    response = receive()
    assert response["result"]["outcome"] == {"outcome": "selected", "optionId": "deny"}
    update("tool_call_update", toolCallId="cmd-1", title="ls -la", status="failed")
elif scenario == "permissions" or scenario == "permissions-no-reject":
    send(id="read", method="fs/read_text_file", params={"path": "../secret"})
    assert receive()["error"]["code"] == -32602
    send(id="unknown", method="fs/write_text_file", params={})
    assert receive() == {
        "jsonrpc": "2.0", "id": "unknown",
        "error": {"code": -32601, "message": "Method not found"},
    }
    options = [{"kind": "allow_once", "optionId": "approve"}]
    if scenario == "permissions":
        options.insert(0, {"kind": "reject_once", "optionId": "deny"})
    send(id="permission", method="session/request_permission", params={"options": options})
    response = receive()
    assert response["id"] == "permission"
    update("agent_message_chunk", content=json.dumps(response["result"]["outcome"]))
else:
    update("agent_thought_chunk", content={"type": "text", "text": "Inspecting"})
    update("tool_call", toolCallId="write-1", title="Write",
           rawInput={"path": "source.py"})
    update("tool_call_update", toolCallId="write-1", status="in_progress")
    Path("source.py").write_text("value = 2\\n", encoding="utf-8")
    update("tool_call_update", toolCallId="write-1", status="completed", rawOutput="updated")
    update("agent_message_chunk", content=["Up", {"type": "text", "text": "dated"}])
send(id=prompt_id, result={"stopReason": "end_turn"})
assert sys.stdin.read() == ""
"""


@pytest.fixture
def acp_adapter(tmp_path: Path) -> AntigravityAdapter:
    mock = tmp_path / "mock acp server"
    mock.write_text(f"#!{sys.executable}\n" + _ACP_SERVER, encoding="utf-8")
    mock.chmod(0o700)
    return AntigravityAdapter(cli_override=str(mock))


def _run_acp(
    repo: Path,
    adapter: AntigravityAdapter,
    *,
    mode: PermissionMode = "ask",
    resume: str | None = None,
    cancel: bool = False,
    model: str | None = None,
) -> list[AgentEvent]:
    async def run() -> list[AgentEvent]:
        directory = repo.parent / "workspace"
        bind_workspace_repo(directory, repo)
        with MemCanvasWorkspace() as ws:
            canvas_id = init_canvas_from_repo(ws, directory, "human")["canvas_id"]
            packet = build_coding_task_packet(ws, directory, "human", canvas_id, prompt="Update")
            env = prepare_execution_env(repo, _RUN_ID)
            cancel_event = asyncio.Event()
            stream = stream_coding_run(
                workspace=ws,
                workspace_dir=directory,
                actor_id="human",
                packet=packet,
                env=env,
                adapter=adapter,
                argv=adapter.build_acp_command(repo, permission_mode=mode),
                stdin_payload=None,
                auto_sync_drift=True,
                cancel_event=cancel_event,
                on_span=lambda span: None,
                external_session_id=resume,
                transport="acp",
                model=model,
                reasoning_effort="high" if model else None,
                acp_prompt="更新 source.py",
                permission_mode=mode,
            )
            events = []
            async with asyncio.timeout(10), aclosing(stream):
                async for event in stream:
                    events.append(event)
                    if cancel and event.payload.get("content") == "Partial":
                        cancel_event.set()
            return events

    return asyncio.run(run())


def test_acp_handshake_streams_events_and_detects_drift(
    repo: Path, acp_adapter: AntigravityAdapter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEMCANVAS_TEST_ACP_SCENARIO", "new")
    events = _run_acp(repo, acp_adapter)
    assert [e.payload["phase"] for e in events if e.event_type == "coding.phase"] == [
        "connecting", "initializing", "starting_turn", "waiting_first_token",
    ]
    events = [e for e in events if e.event_type != "coding.phase"]
    assert [event.event_type for event in events] == [
        "run.started",
        "step.started",
        "llm.delta",
        "tool.called",
        "tool.completed",
        "llm.delta",
        "run.completed",
    ], events[-1].payload
    assert events[0].payload["transport"] == "acp"
    assert events[2].payload == {"content": "", "reasoning": "Inspecting"}
    assert events[3].payload == {
        "call_id": "write-1",
        "name": "Write",
        "args": {"path": "source.py"},
    }
    assert events[4].payload["ok"] and events[4].payload["summary"] == {"output": "updated"}
    result = events[-1].payload["result"]
    assert result["final_answer"] == "Updated"
    summary = result["coding_summary"]
    assert summary["exit_code"] == 0 and summary["external_session_id"] == "new-session"
    assert summary["transport"] == "acp" and summary["changed_files"] == [_SOURCE]
    assert summary["drift_report"]["has_drift"]


@pytest.mark.parametrize(
    ("scenario", "session_id"),
    [
        ("resume", "previous-session"),
        ("resume-fallback", "new-session"),
        ("resume-with-result", "loaded-session"),
    ],
)
def test_acp_resume_and_fallback(
    repo: Path,
    acp_adapter: AntigravityAdapter,
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
    session_id: str,
) -> None:
    monkeypatch.setenv("MEMCANVAS_TEST_ACP_SCENARIO", scenario)
    *handshake, terminal = _run_acp(repo, acp_adapter, resume="previous-session")
    assert any(e.payload.get("phase") == "resuming_thread" for e in handshake)
    assert terminal.event_type == "run.completed", terminal.payload
    assert terminal.payload["result"]["coding_summary"]["external_session_id"] == session_id


@pytest.mark.parametrize(
    ("mode", "with_reject", "option_id"),
    [("auto", True, "approve"), ("ask", True, "deny"), ("ask", False, None)],
)
def test_acp_permission_requests(
    repo: Path,
    acp_adapter: AntigravityAdapter,
    monkeypatch: pytest.MonkeyPatch,
    mode: PermissionMode,
    with_reject: bool,
    option_id: str | None,
) -> None:
    scenario = "permissions" if with_reject else "permissions-no-reject"
    monkeypatch.setenv("MEMCANVAS_TEST_ACP_SCENARIO", scenario)
    events = _run_acp(repo, acp_adapter, mode=mode)
    terminal = events[-1]
    assert terminal.event_type == "run.completed", terminal.payload
    assert json.loads(terminal.payload["result"]["final_answer"]) == (
        {"outcome": "selected", "optionId": option_id} if option_id else {"outcome": "cancelled"}
    )
    reasoning = [event.payload["reasoning"] for event in events if event.payload.get("reasoning")]
    assert reasoning == ([] if mode == "auto" else ["Denied a headless ACP permission request.\n"])


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [("prompt-error", "Prompt rejected"), ("prompt-eof", "before replying to session/prompt")],
)
def test_acp_fails_if_prompt_cannot_complete(
    repo: Path,
    acp_adapter: AntigravityAdapter,
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
    expected: str,
) -> None:
    monkeypatch.setenv("MEMCANVAS_TEST_ACP_SCENARIO", scenario)
    *_, terminal = _run_acp(repo, acp_adapter)
    assert terminal.event_type == "run.failed"
    assert expected in terminal.payload["error"]


def test_acp_cancel_notifies_server_and_terminates_group(
    repo: Path, acp_adapter: AntigravityAdapter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEMCANVAS_TEST_ACP_SCENARIO", "cancel")
    *_, terminal = _run_acp(repo, acp_adapter, cancel=True)
    assert terminal.event_type == "run.cancelled", terminal.payload
    assert terminal.payload["result"]["final_answer"] == "Partial"
    assert json.loads((repo / "cancel.json").read_text(encoding="utf-8")) == {
        "jsonrpc": "2.0",
        "method": "session/cancel",
        "params": {"sessionId": "new-session"},
    }
    group, child = json.loads((repo / "pids.json").read_text(encoding="utf-8"))
    assert group not in _PROCESS_GROUPS
    for pid in (group, child):
        assert not pid_is_running(pid)


def test_acp_transport_resolution_and_command(repo: Path, acp_adapter: AntigravityAdapter) -> None:
    assert resolve_coding_transport(acp_adapter) == "acp"
    assert resolve_coding_transport(acp_adapter, "stream-json") == "stream-json"
    assert resolve_coding_transport(acp_adapter, "acp") == "acp"
    with pytest.raises(InvalidReferenceError, match="Codex CLI does not support ACP transport"):
        resolve_coding_transport(CodexAdapter(), "acp")
    with pytest.raises(InvalidReferenceError, match="does not support ACP"):
        CodexAdapter().build_acp_command(repo)
    command = [acp_adapter.cli_override, "acp", "--stdio"]
    assert acp_adapter.build_acp_command(repo, permission_mode="read-only", model="family") == [
        *command,
        "--sandbox",
    ]
    assert acp_adapter.build_acp_command(repo) == command
    assert acp_adapter.build_acp_command(repo, permission_mode="auto") == command
    assert acp_adapter.build_acp_command(
        repo, permission_mode="auto", allow_dangerous_auto=True
    ) == [*command, "--dangerously-skip-permissions"]


@pytest.mark.parametrize(
    ("scenario", "mode", "resume"),
    [("modes-new", "read-only", None), ("modes-load", "auto", "previous-session")],
)
def test_acp_sets_mode_and_injects_host_rule_only_on_new(
    repo, acp_adapter, monkeypatch, scenario, mode, resume
):
    monkeypatch.setenv("MEMCANVAS_TEST_ACP_SCENARIO", scenario)
    terminal = _run_acp(repo, acp_adapter, mode=mode, resume=resume)[-1]
    assert terminal.event_type == "run.completed", terminal.payload


def test_acp_reports_error_when_headless_denial_aborts_turn_empty(
    repo: Path, acp_adapter: AntigravityAdapter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEMCANVAS_TEST_ACP_SCENARIO", "abort-after-deny")
    events = _run_acp(repo, acp_adapter, mode="read-only")
    terminal = events[-1]
    assert terminal.event_type == "run.failed", terminal.payload
    assert "ls -la" in terminal.payload["error"]
    assert "询问" in terminal.payload["error"]
    completed_tools = [e for e in events if e.event_type == "tool.completed"]
    assert completed_tools and "只读模式" in completed_tools[0].payload["error"]


def test_bound_non_git_folder_supports_ask_and_auto_direct_only(
    tmp_path: Path, acp_adapter: AntigravityAdapter, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient
    from memcanvas_server.app import create_app

    monkeypatch.setenv("MEMCANVAS_TEST_ACP_SCENARIO", "new-folder")
    monkeypatch.setenv("MEMCANVAS_AGY_BIN", str(acp_adapter.cli_override))
    folder = tmp_path / "plain_app"
    folder.mkdir()
    with TestClient(create_app(tmp_path / "ws", auto_seed_demo=False)) as client:
        # Unbound workspace stays strictly read-only.
        unbound_cid = client.post("/api/canvases", json={"title": "Virtual"}).json()["id"]
        denied = client.post(
            f"/api/canvases/{unbound_cid}/coding/runs",
            json={"prompt": "Hi", "coding_agent": "agy", "permission_mode": "ask"},
        )
        assert denied.status_code == 422

        # Bound non-Git local folder permits direct ask/auto, while worktree still requires Git.
        proj = client.post("/api/projects", json={"root_path": str(folder)}).json()
        cid = proj["default_canvas_id"]
        wt = client.post(
            f"/api/canvases/{cid}/coding/runs",
            json={
                "prompt": "Hi",
                "coding_agent": "agy",
                "permission_mode": "ask",
                "execution_location": "worktree",
            },
        )
        assert wt.status_code == 422
        ok = client.post(
            f"/api/canvases/{cid}/coding/runs",
            json={"prompt": "Hi", "coding_agent": "agy", "permission_mode": "auto"},
        )
        assert ok.status_code == 200, ok.text
        run_id = ok.json()["run_id"]
        for _ in range(80):
            run = client.get(f"/api/agent/runs/{run_id}").json()["run"]
            if run["status"] != "running":
                break
            import time

            time.sleep(0.05)
        assert run["status"] == "completed", run
        assert run["config"]["permission_mode"] == "auto"


@pytest.mark.parametrize("scenario", ["config", "fallback", "unadvertised"])
def test_acp_model_before_effort(repo, acp_adapter, monkeypatch, scenario):
    monkeypatch.setenv("MEMCANVAS_TEST_ACP_SCENARIO", scenario)
    terminal = _run_acp(repo, acp_adapter, model="family")[-1]
    assert terminal.event_type == "run.completed", terminal.payload


@pytest.mark.parametrize("scenario", ["auth-load", "auth-new"])
def test_acp_authentication_stops_before_retry(repo, acp_adapter, monkeypatch, scenario):
    monkeypatch.setenv("MEMCANVAS_TEST_ACP_SCENARIO", scenario)
    resume = "previous-session" if scenario == "auth-load" else None
    terminal = _run_acp(repo, acp_adapter, resume=resume)[-1]
    assert terminal.event_type == "run.failed"
    assert "agy login" in terminal.payload["error"]
