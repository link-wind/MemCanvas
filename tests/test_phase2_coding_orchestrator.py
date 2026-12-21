"""Phase 2 coding adapters, direct execution and subprocess integration."""

from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from memcanvas.domain.errors import InvalidReferenceError
from memcanvas.domain.models import Attachment, CapsuleContract
from memcanvas.engine.repo_sync import bind_workspace_repo
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_server.app import create_app
from memcanvas_server.coding.adapters import (
    AntigravityAdapter,
    ClaudeCodeAdapter,
    CodexAdapter,
    CodingAgentId,
    DshAdapter,
    NormalizedStreamEvent,
    get_coding_adapter,
)
from memcanvas_server.coding.checkout import collect_execution_diff, prepare_execution_env
from memcanvas_server.coding.packet import CapsuleCaveat, EdgeCaveat, build_coding_task_packet


def _git(repo: Path, *args: str, input_text: str | None = None) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        input=input_text,
        text=True,
        capture_output=True,
        check=True,
        timeout=10,
    ).stdout.strip()


def _save_git_tree(repo: Path, parent: str | None = None) -> str:
    _git(repo, "add", "--all")
    tree = _git(repo, "write-tree")
    parents = ("-p", parent) if parent else ()
    commit = _git(
        repo,
        "-c",
        "user.name=MemCanvas Test",
        "-c",
        "user.email=tests@example.invalid",
        "commit-tree",
        tree,
        *parents,
        input_text="Fixture version\n",
    )
    _git(repo, "update-ref", "HEAD", commit)
    return commit


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    directory = (tmp_path / "repo").resolve()
    directory.mkdir()
    (directory / "source.py").write_text("value = 1\n", encoding="utf-8")
    (directory / "notes.txt").write_text("initial\n", encoding="utf-8")
    _git(directory, "init", "--initial-branch=main")
    _save_git_tree(directory)
    return directory


def _code_ref(path: str, start: int = 1, end: int = 1) -> Attachment:
    return Attachment(
        type="code_ref", title=Path(path).name, uri=path, line_start=start, line_end=end
    )


def test_task_packet_preserves_contracts_outside_working_budget(repo: Path) -> None:
    directory = repo.parent / "workspace"
    bind_workspace_repo(directory, repo)
    (directory / "MEMORY.md").write_text(
        "Use optimistic locking.\n" + "Workspace rule.\n" * 250, encoding="utf-8"
    )
    with MemCanvasWorkspace() as ws:
        target = ws.canvas.create_canvas("human", "Application", canvas_id="application")
        source = ws.canvas.create_canvas("human", "Storage", canvas_id="storage")
        _, rev = ws.canvas.upsert_nodes_batch(
            "human",
            source.id,
            expected_rev=source.working_rev,
            nodes=[
                {
                    "node_id": "limit",
                    "kind": "decision",
                    "title": "Keep writes atomic",
                    "content": "Require a transaction across both tables.",
                },
                {"node_id": "design", "kind": "module", "title": "Storage adapter"},
            ],
        )
        _, rev = ws.canvas.link_nodes(
            "human",
            source.id,
            expected_rev=rev,
            src_ref="storage@HEAD:limit",
            dst_ref="storage@HEAD:design",
            relation="qualifies",
        )
        capsule, _ = ws.composition.pack_canvas(
            "human", source.id, CapsuleContract(purpose="Storage API"), expected_rev=rev
        )
        assert capsule.system_caveat_refs == ["storage@v1:limit"]
        _, rev = ws.canvas.upsert_nodes_batch(
            "human",
            target.id,
            expected_rev=target.working_rev,
            nodes=[
                {
                    "node_id": "z-focus",
                    "kind": "module",
                    "title": "Transaction API",
                    "content": "Keep writes synchronous during migration. " * 20,
                    "attachments": [_code_ref(str(repo / "source.py"), 3, 12)],
                },
                {
                    "node_id": "y-neighbor",
                    "kind": "decision",
                    "title": "Existing API contract",
                    "content": "Keep the public response shape.",
                    "attachments": [_code_ref("notes.txt", 1, 7)],
                },
                {
                    "node_id": "a-other",
                    "kind": "module",
                    "title": "Other module",
                    "attachments": [_code_ref("elsewhere.py")],
                },
            ],
        )
        _, rev = ws.canvas.link_nodes_batch(
            "human",
            target.id,
            expected_rev=rev,
            links=[
                {
                    "src_ref": "application@HEAD:y-neighbor",
                    "dst_ref": "application@HEAD:z-focus",
                    "relation": relation,
                    "rationale": f"Active {relation} redline",
                }
                for relation in ("qualifies", "contradicts", "supersedes")
            ]
            + [
                {
                    "src_ref": "application@HEAD:a-other",
                    "dst_ref": "application@HEAD:z-focus",
                    "relation": "contradicts",
                    "status": "archived",
                    "rationale": "Archived redline",
                }
            ],
        )
        _, rev = ws.composition.import_capsule("human", target.id, capsule.id, expected_rev=rev)
        packet = build_coding_task_packet(
            ws,
            directory,
            "human",
            target.id,
            prompt="Add retries",
            focused_node_id="z-focus",
            working_budget=1,
        )
        with pytest.raises(InvalidReferenceError, match="bound Git repository"):
            build_coding_task_packet(ws, directory / "unbound", "human", target.id, prompt="Task")

    assert (packet.canvas_id, packet.canvas_title, packet.working_rev, packet.repo_root) == (
        target.id,
        "Application",
        rev,
        repo,
    )
    assert packet.focused_node_id == "z-focus"
    assert packet.compiled_context.token_budget == 1
    assert [ref.location for ref in packet.code_refs] == [
        "source.py:3-12",
        "notes.txt:1-7",
        "elsewhere.py:1",
    ]
    assert packet.budget.context_budget == 1
    assert packet.budget.rendered_tokens > packet.budget.compiled_context_tokens
    assert packet.budget.caveat_tokens > 0
    assert packet.budget.code_ref_tokens > 0
    assert packet.budget.memory_tokens > 0 and packet.budget.memory_truncated
    assert {c.relation for c in packet.caveats if isinstance(c, EdgeCaveat)} == {
        "contradicts",
        "qualifies",
        "supersedes",
    }
    (caveat,) = [c for c in packet.caveats if isinstance(c, CapsuleCaveat)]
    assert caveat.ref == "storage@v1:limit"
    assert "Require a transaction across both tables." in caveat.summary
    for text in (
        "Add retries",
        "Transaction API",
        "Keep the public response shape.",
        "MUST NOT violate",
        "Use optimistic locking.",
        "MEMORY.md",
        "storage@v1:limit",
        "Active qualifies redline",
    ):
        assert text in packet.rendered_prompt
    assert "Archived redline" not in packet.rendered_prompt


@pytest.mark.parametrize(
    ("agent_id", "permission_flag", "values", "dangerous"),
    [
        (
            "claude",
            "--permission-mode",
            ("plan", "default", "acceptEdits"),
            "--dangerously-skip-permissions",
        ),
        ("codex", "-s", ("read-only", "workspace-write", "workspace-write"), "--approve-for-me"),
        ("agy", "--mode", ("plan", "accept-edits", "auto"), "--dangerously-skip-permissions"),
        ("dsh", "--profile", ("locked", "editable", "editable"), None),
    ],
)
def test_adapter_commands(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    agent_id: CodingAgentId,
    permission_flag: str,
    values: tuple[str, ...],
    dangerous: str | None,
) -> None:
    monkeypatch.setenv(f"MEMCANVAS_{agent_id.upper()}_BIN", sys.executable)
    monkeypatch.setenv("MEMCANVAS_DSH_READONLY_PROFILE", "locked")
    monkeypatch.setenv("MEMCANVAS_DSH_PROFILE", "editable")
    adapter = get_coding_adapter(agent_id)
    prompt = "A long packet\n" * 15000 if agent_id == "agy" else "A task with spaces"
    for mode, expected in zip(("read-only", "ask", "auto"), values, strict=True):
        if agent_id == "dsh" and mode == "ask":
            with pytest.raises(InvalidReferenceError, match="does not support ask"):
                adapter.build_command(tmp_path, prompt, permission_mode=mode)
            continue
        for allow_dangerous in (True, False):
            command, payload = adapter.build_command(
                tmp_path,
                prompt,
                permission_mode=mode,
                allow_dangerous_auto=allow_dangerous,
            )
            assert command[0] == sys.executable
            assert command[command.index(permission_flag) + 1] == expected
            if dangerous:
                assert (dangerous in command) == (allow_dangerous and mode == "auto")
            if agent_id == "agy":
                assert ("--sandbox" in command) == (mode != "auto")
                assert command[command.index("--input-format") + 1] == "stream-json"
                assert json.loads(payload)["message"]["content"] == prompt
            elif agent_id == "dsh":
                assert command[-1] == prompt and payload is None
            else:
                assert payload == prompt and prompt not in command

    if adapter.supports_resume:
        resume_flag = {"claude": "--resume", "codex": "resume", "agy": "--conversation"}[agent_id]
        model_flag = "-m" if agent_id == "codex" else "--model"
        command, _ = adapter.build_command(tmp_path, prompt, model="m1", resume_session_id="s1")
        assert command[command.index(resume_flag) + 1] == "s1"
        assert command[command.index(model_flag) + 1] == "m1"
        if agent_id == "codex":
            assert command.index("-s") < command.index("resume")
            assert command[command.index("-C") + 1] == str(tmp_path)
            assert command[-1] == "-"


def test_dsh_defaults_and_explicit_npx(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("MEMCANVAS_DSH_BIN", raising=False)
    monkeypatch.delenv("MEMCANVAS_DSH_PROFILE", raising=False)
    monkeypatch.delenv("MEMCANVAS_DSH_READONLY_PROFILE", raising=False)
    monkeypatch.setattr(
        "memcanvas_server.coding.adapters.shutil.which",
        lambda binary, path=None: "/fake/npx" if binary == "npx" else None,
    )
    monkeypatch.setenv("MEMCANVAS_DSH_USE_NPX", "0")
    with pytest.raises(InvalidReferenceError, match="unavailable"):
        DshAdapter().build_command(tmp_path, "text")
    monkeypatch.setenv("MEMCANVAS_DSH_USE_NPX", "1")
    with pytest.raises(InvalidReferenceError, match="does not support read-only"):
        DshAdapter().build_command(tmp_path, "text", permission_mode="read-only")
    assert DshAdapter().build_command(tmp_path, "text", permission_mode="auto") == (
        ["/fake/npx", "--yes", "@deepseek-ai/dsh", "--profile", "headless", "text"],
        None,
    )


def _events(adapter: Any, *frames: dict[str, Any]) -> list[NormalizedStreamEvent]:
    return [event for frame in frames for event in adapter.parse_line(json.dumps(frame))]


@pytest.mark.parametrize("agent_id", ["claude", "codex", "agy", "dsh"])
def test_literal_stdout_fallback(agent_id: CodingAgentId) -> None:
    (event,) = get_coding_adapter(agent_id).parse_line("Plain output\n")
    assert event.kind == "delta" and event.text == "Plain output\n"


def test_claude_ndjson() -> None:
    session, thinking, call, done, delta, final = _events(
        ClaudeCodeAdapter(),
        {"type": "system", "subtype": "init", "session_id": "claude-session"},
        {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "thinking", "thinking": "Planning"},
                    {
                        "type": "tool_use",
                        "name": "Read",
                        "id": "u1",
                        "input": {"path": "source.py"},
                    },
                ]
            },
        },
        {
            "type": "user",
            "message": {
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "u1",
                        "content": "permission denied",
                        "is_error": True,
                    },
                ]
            },
        },
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Finished"}]}},
        {"type": "result", "result": "Finished"},
    )
    assert session.session_id == "claude-session"
    assert thinking.kind == "reasoning" and thinking.text == "Planning"
    assert call.tool_name == "Read" and call.args == {"path": "source.py"}
    assert done.call_id == call.call_id == "u1" and not done.ok
    assert delta.text == final.text == "Finished" and final.final

    retry_session, retry_notice = _events(
        ClaudeCodeAdapter(),
        {
            "type": "system",
            "subtype": "api_retry",
            "attempt": 2,
            "max_retries": 10,
            "error_status": 503,
            "session_id": "claude-session",
        },
    )
    assert retry_session.session_id == "claude-session"
    assert retry_notice.kind == "reasoning"
    assert "2/10" in retry_notice.text and "503" in retry_notice.text


def test_codex_ndjson() -> None:
    session, call, done, changes, mcp, thinking, answer, error = _events(
        CodexAdapter(),
        {"type": "thread.started", "thread_id": "codex-thread"},
        {
            "type": "item.started",
            "item": {
                "type": "command_execution",
                "id": "cmd",
                "command": "pytest",
            },
        },
        {
            "type": "item.completed",
            "item": {
                "type": "command_execution",
                "id": "cmd",
                "command": "pytest",
                "exit_code": 1,
                "aggregated_output": "one failure",
            },
        },
        {
            "type": "item.completed",
            "item": {
                "type": "file_change",
                "id": "diff",
                "changes": [{"path": "source.py"}],
            },
        },
        {
            "type": "item.completed",
            "item": {
                "type": "mcp_tool_call",
                "id": "rpc",
                "tool": "read",
                "server": "local",
                "arguments": {"path": "source.py"},
                "result": {"content": [{"text": "value = 1"}]},
            },
        },
        {"type": "item.completed", "item": {"type": "reasoning", "text": "Inspect source"}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "Done"}},
        {"type": "turn.failed", "error": {"message": "retry exhausted"}},
    )
    assert session.session_id == "codex-thread"
    assert call.kind == "tool_called" and done.kind == "tool_completed"
    assert call.call_id == done.call_id == "cmd" and not done.ok
    assert done.output == "one failure"
    assert changes.args["changes"][0]["path"] == "source.py"
    assert mcp.tool_name == "local.read" and "value = 1" in mcp.output
    assert thinking.kind == "reasoning" and answer.text == "Done"
    assert error.kind == "error" and error.text == "retry exhausted"


def test_antigravity_and_dsh_ndjson() -> None:
    session, thought, call, done, text, duplicate_session, result = _events(
        AntigravityAdapter(),
        {"event": "init", "conversation_id": "agy-session"},
        {"type": "assistant", "content": [{"type": "thought", "text": "Plan"}]},
        {
            "event": "step_update",
            "step_update": {
                "step_type": "tool",
                "step_index": 2,
                "state": "ACTIVE",
                "tool_name": "view_file",
            },
        },
        {
            "event": "step_update",
            "step_update": {
                "step_type": "tool",
                "step_index": 2,
                "state": "DONE",
                "tool_info": {
                    "name": "view_file",
                    "parameters": {"path": "source.py"},
                    "output": "1",
                },
            },
        },
        {
            "event": "step_update",
            "step_update": {
                "step_type": "agent_response",
                "state": "DONE",
                "text_delta": "Fixed",
            },
        },
        {
            "event": "result",
            "result": {
                "status": "SUCCESS",
                "conversation_id": "agy-session",
                "response": "Fixed",
            },
        },
    )
    assert session.session_id == duplicate_session.session_id == "agy-session"
    assert thought.kind == "reasoning" and text.text == result.text == "Fixed"
    assert call.kind == "tool_called" and done.kind == "tool_completed"
    assert call.call_id == done.call_id == "2" and done.output == "1"
    delta, tool = _events(
        DshAdapter(),
        {"type": "delta", "text": "Updated"},
        {
            "type": "tool_result",
            "name": "patch",
            "output": "ok",
            "call_id": "d1",
        },
    )
    assert delta.text == "Updated" and tool.kind == "tool_completed" and tool.ok


def _initialize(client: TestClient, repo: Path, **options: Any) -> str:
    response = client.post(
        "/api/workspace/bind-repo",
        json={
            "repo_root": str(repo),
            "preferred_coding_agent": "custom",
            **options,
        },
    )
    assert response.is_success, response.text
    response = client.post("/api/canvases/init-from-repo", json={})
    assert response.is_success, response.text
    return response.json()["canvas_id"]


def _use_python(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    source: str,
    *args: str,
) -> None:
    script = tmp_path / "mock coding cli.py"
    script.write_text(source, encoding="utf-8")
    monkeypatch.setenv(
        "MEMCANVAS_CUSTOM_CODING_CMD", shlex.join([sys.executable, "-u", str(script), *args])
    )


def _stream(client: TestClient, canvas_id: str, **request: Any) -> list[dict[str, Any]]:
    response = client.post(
        f"/api/canvases/{canvas_id}/coding/stream", json={"prompt": "Update source", **request}
    )
    assert response.is_success, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    events = []
    for block in response.text.strip().split("\n\n"):
        event_line, data_line = block.splitlines()
        event = json.loads(data_line.removeprefix("data: "))
        assert event_line == f"event: {event['event_type']}"
        events.append(event)
    return events


_EDIT_SCRIPT = """
import json
import sys
from pathlib import Path
task = sys.stdin.read()
assert "Mandatory Contractual Caveats" in task and "source.py" in task, task
print(json.dumps({"type": "thread.started", "thread_id": "external-session"}))
print(json.dumps({"type": "tool_use", "name": "write", "id": "tool-1",
                  "input": {"path": "source.py"}}))
Path("source.py").write_text("value = 2\\n", encoding="utf-8")
Path("new file.txt").write_text("added", encoding="utf-8")
print(json.dumps({"type": "tool_result", "tool_use_id": "tool-1", "content": "updated"}))
print("Updated source.")
if len(sys.argv) > 1:
    print("x" * 5000 + "failure detail", file=sys.stderr)
    sys.exit(7)
"""


@pytest.mark.parametrize("fail", [False, True])
def test_direct_sse_persists_diffs_drift_and_otlp(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    fail: bool,
) -> None:
    tmp_path = repo.parent
    _use_python(monkeypatch, tmp_path, _EDIT_SCRIPT, *("fail",) if fail else ())
    app = create_app(tmp_path / "workspace")
    with TestClient(app) as client:
        canvas_id = _initialize(client, repo)
        ws = app.state.memcanvas.workspace
        mounted = next(
            node
            for node in ws.store.list_working_nodes(canvas_id)
            if any(ref.uri == "source.py" for ref in node.attachments)
        )
        downstream, rev = ws.canvas.upsert_node(
            "human",
            canvas_id,
            expected_rev=ws.store.get_canvas(canvas_id).working_rev,
            kind="module",
            title="Consumer",
        )
        ws.canvas.link_nodes(
            "human",
            canvas_id,
            expected_rev=rev,
            relation="depends_on",
            src_ref=f"{canvas_id}@HEAD:{downstream.id}",
            dst_ref=f"{canvas_id}@HEAD:{mounted.id}",
        )
        (repo / "notes.txt").write_text("pre-existing edit", encoding="utf-8")
        events = _stream(client, canvas_id, coding_agent="custom", execution_mode="direct")
        assert [event["event_type"] for event in events] == [
            "run.started",
            "step.started",
            "tool.called",
            "tool.completed",
            "llm.delta",
            "run.failed" if fail else "run.completed",
        ]
        run_id = events[0]["run_id"]
        assert all(event["run_id"] == run_id for event in events)
        result = events[-1]["payload"]["result"]
        summary = result["coding_summary"]
        assert result["final_answer"] == "Updated source."
        assert summary["exit_code"] == (7 if fail else 0)
        if fail:
            assert len(summary["stderr_tail"]) == 4096
            assert summary["stderr_tail"].strip().endswith("failure detail")
        assert summary["external_session_id"] == "external-session"
        assert summary["workdir"] == str(repo) and summary["branch"] == "main"
        assert summary["changed_files"] == ["new file.txt", "source.py"]
        assert "source.py" in summary["diff_stat"] and "notes.txt" not in summary["diff_stat"]

        drift = summary["drift_report"]
        (stale,) = drift["stale_items"]
        assert stale["uri"] == "source.py" and drift["has_drift"]
        assert stale["node_id"] in drift["impact"]["source_node_ids"]
        assert drift["impact"]["affected_node_ids"] == [downstream.id]

        detail = client.get(f"/api/agent/runs/{run_id}").json()
        assert detail["run"]["cost"]["coding_summary"] == summary
        assert detail["run"]["status"] == ("failed" if fail else "completed")
        assert {span["span_type"] for span in detail["spans"]} == {"compile", "process", "tool"}
        listing = client.get(f"/api/canvases/{canvas_id}/agent/runs").json()
        assert listing[0]["cost"]["coding_summary"] == summary
        session = ws.runs.get_session(detail["run"]["session_id"])
        assert session.canvas_id == canvas_id and session.turn_count == 1
        otlp = client.get(f"/api/agent/runs/{run_id}/otlp").json()
        spans = otlp["resourceSpans"][0]["scopeSpans"][0]["spans"]
        assert len(spans) == 4 and any(span["name"] == "memcanvas.tool.write" for span in spans)
        assert all(span["traceId"] == spans[0]["traceId"] for span in spans)


def test_diff_detects_changed_preexisting_and_committed_files(repo: Path) -> None:
    clean = prepare_execution_env(repo, "clean")
    (repo / "source.py").write_text("value = 9\n", encoding="utf-8")
    assert collect_execution_diff(clean)["changed_files"] == ["source.py"]

    dirty = prepare_execution_env(repo, "dirty")
    (repo / "source.py").write_text("value = 99\n", encoding="utf-8")
    assert collect_execution_diff(dirty)["changed_files"] == ["source.py"]

    committed = prepare_execution_env(repo, "committed")
    (repo / "notes.txt").write_text("new note\n", encoding="utf-8")
    _save_git_tree(repo, committed.base_head)
    assert collect_execution_diff(committed)["changed_files"] == ["notes.txt", "source.py"]


def _wait_for(predicate: Callable[[], Any], timeout: float = 8) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := predicate():
            return result
        time.sleep(0.02)
    pytest.fail("Timed out waiting for coding subprocess state.")


def _pid_is_running(pid: int) -> bool:
    state = subprocess.run(
        ["ps", "-p", str(pid), "-o", "stat="],
        text=True,
        capture_output=True,
        check=False,
    ).stdout.strip()
    return bool(state) and not state.startswith("Z")


@pytest.mark.parametrize("shutdown", [False, True])
def test_cancel_run_kills_the_process_group(
    repo: Path, monkeypatch: pytest.MonkeyPatch, shutdown: bool
) -> None:
    tmp_path = repo.parent
    pids = tmp_path / "pids.json"
    _use_python(
        monkeypatch,
        tmp_path,
        """
import json
import os
import subprocess
import sys
import time
from pathlib import Path
sys.stdin.read()
child = subprocess.Popen([
    sys.executable, "-u", "-c",
    "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
    "print('ready', flush=True); time.sleep(60)"
], stdout=subprocess.PIPE)
assert child.stdout.readline() == b"ready\\n"
print("Partial output", flush=True)
Path(sys.argv[1]).write_text(json.dumps([os.getpid(), child.pid]), encoding="utf-8")
time.sleep(60)
""",
        str(pids),
    )
    directory = tmp_path / "workspace"
    parent = child = None
    try:
        with TestClient(create_app(directory)) as client:
            canvas_id = _initialize(client, repo)
            response = client.post(
                f"/api/canvases/{canvas_id}/coding/runs", json={"prompt": "Wait"}
            )
            assert response.is_success
            run_id = response.json()["run_id"]
            _wait_for(lambda: pids.exists() and pids.stat().st_size)
            parent, child = json.loads(pids.read_text(encoding="utf-8"))
            assert _pid_is_running(parent) and _pid_is_running(child)
            if not shutdown:
                assert client.post(f"/api/agent/runs/{run_id}/cancel").json()["cancelled"]

                _wait_for(
                    lambda: (
                        client.get(f"/api/agent/runs/{run_id}").json()["run"]["status"]
                        == "cancelled"
                    )
                )

        with MemCanvasWorkspace(directory / "memcanvas.db") as ws:
            run = ws.runs.get_run(run_id)
            assert run.status == run.terminated_reason == "cancelled"
            assert run.final_answer == "Partial output"
            assert run.cost["coding_summary"]["exit_code"] < 0
        _wait_for(lambda: not _pid_is_running(parent) and not _pid_is_running(child))
    finally:
        for pid in (parent, child):
            if pid is not None and _pid_is_running(pid):
                os.kill(pid, signal.SIGKILL)


def test_get_coding_agents(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("claude", "codex", "agy", "dsh", "gemini"):
        monkeypatch.setenv(f"MEMCANVAS_{name.upper()}_BIN", sys.executable)
    _use_python(monkeypatch, repo.parent, "")
    with TestClient(create_app(repo.parent / "workspace")) as client:
        defaults = client.get("/api/coding-agents").json()
        assert defaults["preferred_coding_agent"] == "codex"
        monkeypatch.delenv("MEMCANVAS_DSH_READONLY_PROFILE", raising=False)
        _initialize(client, repo)
        payload = client.get("/api/coding-agents").json()
        assert payload["preferred_coding_agent"] == "custom"
        agents = {info["id"]: info for info in payload["agents"]}
        assert set(agents) == {"claude", "codex", "agy", "dsh", "custom", "gemini"}
        assert all(info["available"] and info["executable"] for info in agents.values())
        assert agents["agy"]["supports_acp"] and agents["agy"]["supports_resume"]
        assert agents["codex"]["version"].startswith("Python ")
        assert agents["codex"]["supports_read_only"] and agents["codex"]["supports_model_override"]
        assert "read-only" not in agents["agy"]["acp_supported_permissions"]
        assert not agents["agy"]["acp_supports_model_override"]
        for agent_id in ("dsh", "custom"):
            assert agents[agent_id]["supported_permissions"] == ["auto"]
            assert not agents[agent_id]["supports_read_only"]
            assert not agents[agent_id]["supports_model_override"]
            assert agents[agent_id]["permission_notes"]
        monkeypatch.setenv("MEMCANVAS_DSH_READONLY_PROFILE", "audit-only")
        agents = {info["id"]: info for info in client.get("/api/coding-agents").json()["agents"]}
        assert agents["dsh"]["supports_read_only"]
        assert "read-only" in agents["dsh"]["supported_permissions"]


def test_same_repo_rejects_overlapping_runs_and_releases_lock(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started, release = repo.parent / "started", repo.parent / "release"
    _use_python(
        monkeypatch,
        repo.parent,
        """
import sys
import time
from pathlib import Path
sys.stdin.read()
started, release = map(Path, sys.argv[1:])
if not started.exists():
    Path("first.txt").write_text("first")
    started.touch()
    while not release.exists():
        time.sleep(0.02)
else:
    Path("second.txt").write_text("second")
""",
        str(started),
        str(release),
    )
    with TestClient(create_app(repo.parent / "workspace")) as client:
        canvas_id = _initialize(client, repo)
        base = f"/api/canvases/{canvas_id}/coding"
        try:
            first = client.post(f"{base}/runs", json={"prompt": "First"}).json()["run_id"]
            _wait_for(started.exists)
            blocked = _stream(client, canvas_id)
            assert blocked[-1]["event_type"] == "run.failed"
            assert "already active" in blocked[-1]["payload"]["error"]
            assert not (repo / "second.txt").exists()
        finally:
            release.touch()
        first_summary = _wait_for(
            lambda: client.get(f"/api/agent/runs/{first}").json()["run"]["cost"].get(
                "coding_summary"
            )
        )
        assert first_summary["changed_files"] == ["first.txt"]
        final = _stream(client, canvas_id)[-1]
        assert final["event_type"] == "run.completed"
        assert final["payload"]["result"]["coding_summary"]["changed_files"] == ["second.txt"]


def test_coding_session_retry_executes_once(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _use_python(monkeypatch, repo.parent,
                'from pathlib import Path\nwith Path("calls").open("a") as f: f.write("x")')
    with TestClient(create_app(repo.parent / "workspace")) as client:
        base = f"/api/canvases/{_initialize(client, repo)}"
        sid = client.post(base+"/sessions", json={"executor":"custom"}).json()["id"]
        body = {"prompt":"test", "session_id":sid, "idempotency_key":"retry"}
        url = base+"/coding/runs"
        rid = client.post(url, json=body).json()["run_id"]
        assert client.post(url, json=body).json()["run_id"] == rid
        assert "run.completed" in client.get(f"/api/agent/runs/{rid}/events").text
        assert client.post(url, json=body).json()["status"] == "completed"
        assert (repo/"calls").read_text() == "x"


def test_parallel_worktrees_isolate_changes_and_canvas(repo: Path, monkeypatch) -> None:
    _use_python(
        monkeypatch,
        repo.parent,
        """
import sys, time, json
from pathlib import Path
sys.stdin.read()
here = Path.cwd()
Path("source.py").write_text(here.name)
print(json.dumps({"type":"system", "subtype":"init", "session_id":here.name}))
for _ in range(400):
    if len(list(here.parent.glob("*/ready"))) == 2:
        break
    Path("ready").touch()
    time.sleep(.025)
else:
    raise SystemExit("Runs did not overlap")
""",
    )
    app = create_app(repo.parent / "workspace")
    with TestClient(app) as client:
        cid = _initialize(client, repo)
        ws = app.state.memcanvas.workspace
        original = ws.store.list_working_nodes(cid)
        ids = [
            client.post(
                f"/api/canvases/{cid}/coding/runs",
                json={
                    "prompt": "Edit",
                    "execution_location": "worktree",
                },
            ).json()["run_id"]
            for _ in range(2)
        ]
        for run_id in ids:
            _wait_for(lambda run_id=run_id: ws.runs.get_run(run_id).status != "running", timeout=15)
            run = ws.runs.get_run(run_id)
            assert run.status == "completed", run.terminated_reason
            summary = run.cost["coding_summary"]
            assert summary["checkout_id"] == run.checkout_id
            assert summary["candidate_drift"]["stale_items"][0]["uri"] == "source.py"
            assert summary["candidate_impact"]["source_node_ids"]
            assert not summary["drift_report"]
            assert sorted(summary["changed_files"]) == ["ready", "source.py"]
            path = Path(summary["workdir"])
            assert path.name == run.checkout_id
            assert (path / "source.py").read_text() == run.checkout_id
            session = ws.runs.get_session(run.session_id)
            assert list(session.external_session) == [
                json.dumps(["custom", str(repo), run.checkout_id])
            ]
        assert len(ws.runs.list_checkouts(repo_root=str(repo))) == 2
        assert ws.store.list_working_nodes(cid) == original
        assert not _git(repo, "status", "--porcelain")


@pytest.mark.parametrize("outcome", ["merge", "diverge", "discard", "redirect"])
def test_checkout_lifecycle(repo: Path, monkeypatch, outcome: str) -> None:
    _use_python(monkeypatch, repo.parent, _EDIT_SCRIPT)
    app = create_app(repo.parent / "workspace")
    with TestClient(app) as client:
        cid = _initialize(client, repo)
        events = _stream(client, cid, execution_location="worktree")
        assert events[-1]["event_type"] == "run.completed", events[-1]
        (item,) = client.get("/api/checkouts").json()
        assert "error" not in item, item
        assert item["dirty"] and item["commit_count"] == 0 and item["target_branch"] == "main"
        path = Path(item["worktree_path"])
        checkout_id = item["id"]
        endpoint = f"/api/checkouts/{checkout_id}"
        assert client.get("/api/checkouts/unknown/diff").status_code == 404
        params = {"checkout_id": checkout_id, "path": "source.py", "canvas_id": cid}
        assert "value = 2" in client.get("/api/repo/file", params=params).json()["content"]
        assert "+value = 2" in client.get("/api/repo/git/diff", params=params).json()["diff"]
        params["canvas_id"] = "other"
        assert client.get("/api/repo/file", params=params).status_code == 404
        diff = client.get(f"{endpoint}/diff").json()
        assert "+added" in diff["diff"]
        assert "source.py" in diff["uncommitted_files"] and not diff["committed_files"]
        assert client.post(f"{endpoint}/merge").json()["details"]["reason"] == "dirty_worktree"
        assert client.post(f"{endpoint}/discard").status_code == 409
        assert (path / "new file.txt").exists()
        if outcome == "redirect":
            path.rename(path.with_name("backup"))
            path.symlink_to(repo, target_is_directory=True)
            assert client.post(f"{endpoint}/discard?force=true").is_error
            assert client.post(f"{endpoint}/merge").is_error
            assert client.get(f"{endpoint}/diff").is_error
            assert (repo / "source.py").exists()
            return
        if outcome == "discard":
            assert client.post(f"{endpoint}/discard", json={"force": True}).is_success
        else:
            base = _git(repo, "rev-parse", "HEAD")
            source = _save_git_tree(path, base)
            assert client.get("/api/checkouts").json()[0]["commit_count"] == 1
            diff = client.get(f"{endpoint}/diff").json()
            assert "source.py" in diff["committed_files"] and not diff["uncommitted_files"]
            assert "+value = 2" in diff["diff"]
            dirty = repo / "local"
            dirty.touch()
            assert client.post(f"{endpoint}/merge").json()["details"]["reason"] == "dirty_target"
            assert _git(repo, "rev-parse", "HEAD") == base and dirty.exists()
            if outcome == "diverge":
                target = _save_git_tree(repo, base)
                result = client.post(f"{endpoint}/merge")
                assert result.json()["details"]["reason"] == "non_fast_forward"
                assert _git(repo, "rev-parse", "HEAD") == target
                assert _git(path, "rev-parse", "HEAD") == source
                return
            dirty.unlink()
            marker = repo / ".git" / "MERGE_HEAD"
            marker.write_text(source)
            assert client.post(f"{endpoint}/merge").json()["details"]["reason"] == "git_operation"
            marker.unlink()
            result = client.post(f"{endpoint}/merge")
            assert result.is_success, result.text
            assert result.json()["drift_report"]["has_drift"]
            assert _git(repo, "rev-parse", "HEAD") == source
            assert (repo / "source.py").read_text() == "value = 2\n"
            assert client.get("/api/checkouts").json()[0]["status"] == "merged"
            assert path.exists()
            assert client.post(f"{endpoint}/discard").is_success
        assert not path.exists()
        assert not _git(repo, "branch", "--list", item["branch_name"])
        assert client.get("/api/checkouts").json() == []


@pytest.mark.parametrize("name", ["../x", "CON", "NUL.txt", "c:\\foo", "a:b", "x. ", "a/b"])
def test_managed_component_is_portable(tmp_path, name):
    from memcanvas_server.coding.worktree import managed_path

    with pytest.raises(InvalidReferenceError):
        managed_path(tmp_path, name)


def test_preflight_rechecks_heads_and_registration(repo: Path, monkeypatch) -> None:
    from memcanvas_server.coding import worktree

    _use_python(monkeypatch, repo.parent, _EDIT_SCRIPT)
    app = create_app(repo.parent / "workspace")
    with TestClient(app) as client:
        cid = _initialize(client, repo)
        _stream(client, cid, execution_location="worktree")
        (item,) = client.get("/api/checkouts").json()
        endpoint = f"/api/checkouts/{item['id']}"
        path = Path(item["worktree_path"])
        base = _git(repo, "rev-parse", "HEAD")
        source = _save_git_tree(path, base)
        _git(repo, "switch", "--detach")
        assert client.post(f"{endpoint}/merge").json()["details"]["reason"] == "wrong_target"
        _git(repo, "switch", "main")
        original_git = worktree._git

        def move_source(root, *args, **kwargs):
            result = original_git(root, *args, **kwargs)
            if args[0] == "merge-tree":
                _save_git_tree(path, source)
            return result

        monkeypatch.setattr(worktree, "_git", move_source)
        response = client.post(f"{endpoint}/merge")
        assert response.json()["details"]["reason"] == "head_changed"
        assert _git(repo, "rev-parse", "HEAD") == base
        assert (path / "source.py").read_text() == "value = 2\n"
        with TestClient(create_app(repo.parent / "other")) as other:
            _initialize(other, repo)
            assert other.get(f"{endpoint}/diff").status_code == 404
            assert other.post(f"{endpoint}/discard?force=true").status_code == 404
        assert path.exists()


def test_cli_resume_and_git_environment_are_checkout_scoped(repo: Path, monkeypatch) -> None:
    script = repo.parent / "cli.py"
    script.write_text("""
from pathlib import Path
import sys, json, subprocess
sys.stdin.read()
root = subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip()
assert Path(root).resolve() == Path.cwd()
assert ("--resume" in sys.argv) == Path("ran").exists()
Path("ran").touch()
print(json.dumps({"type": "system", "subtype": "init", "session_id": Path.cwd().name}))
""")
    monkeypatch.setattr(ClaudeCodeAdapter, "executable", lambda self: [sys.executable, str(script)])
    app = create_app(repo.parent / "workspace")
    with TestClient(app) as client:
        cid = _initialize(client, repo)
        monkeypatch.setenv("GIT_DIR", str(repo / ".git"))
        monkeypatch.setenv("GIT_WORK_TREE", str(repo))
        ws = app.state.memcanvas.workspace
        session = ws.runs.create_session("s", cid, executor="claude")
        for location in ("direct", "worktree", "direct"):
            result = _stream(
                client,
                cid,
                session_id=session.id,
                execution_location=location,
                transport="stream-json",
                permission_mode="ask",
            )
            assert result[-1]["event_type"] == "run.completed", result[-1]
        ids = ws.runs.get_session(session.id).external_session
        (checkout,) = ws.runs.list_checkouts(repo_root=str(repo))
        assert ids == {
            json.dumps(["claude", str(repo), None]): repo.name,
            json.dumps(["claude", str(repo), checkout.id]): checkout.id,
        }
        assert client.post(f"/api/checkouts/{checkout.id}/merge").status_code == 409
        (Path(checkout.worktree_path) / "ran").unlink()
        response = client.post(f"/api/checkouts/{checkout.id}/merge")
        assert response.json()["details"]["reason"] == "dirty_target"
        (repo / "ran").unlink()
        response = client.post(f"/api/checkouts/{checkout.id}/merge")
        assert response.json()["details"]["reason"] == "no_commits"
