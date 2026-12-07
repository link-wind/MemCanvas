"""Validate managed merges with Git and ACP against an executable stdio server."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from contextlib import aclosing
from pathlib import Path

import pytest
from memcanvas.domain.errors import InvalidReferenceError, NotFoundError, PermissionDeniedError
from memcanvas.engine.repo_sync import bind_workspace_repo, init_canvas_from_repo
from memcanvas.runtime import AgentEvent
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_server.coding.adapters import (
    AntigravityAdapter,
    CodexAdapter,
    PermissionMode,
    resolve_coding_transport,
)
from memcanvas_server.coding.packet import build_coding_task_packet
from memcanvas_server.coding.runner import _PROCESS_GROUPS, stream_coding_run
from memcanvas_server.coding.worktree import (
    ExecutionEnv,
    MergeStrategy,
    list_managed_worktrees,
    merge_worktree,
    prepare_execution_env,
    preview_worktree_merge,
)

_RUN_ID = "run-phase4"
_BRANCH = f"memcanvas/{_RUN_ID}"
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


@pytest.fixture
def managed(repo: Path) -> tuple[Path, ExecutionEnv]:
    workspace_dir = repo.parent / "workspace"
    return workspace_dir, prepare_execution_env(
        workspace_dir, repo, _RUN_ID, execution_mode="worktree"
    )


def _commit_worktree(env: ExecutionEnv) -> str:
    (env.workdir / _SOURCE).write_text(_UPDATE, encoding="utf-8")
    return _commit(env.workdir, "Implement worktree change", env.base_head)


def test_clean_worktree_merge_preview(managed: tuple[Path, ExecutionEnv]) -> None:
    workspace_dir, env = managed
    _commit_worktree(env)
    preview = preview_worktree_merge(workspace_dir, _RUN_ID)
    assert preview == {
        "run_id": _RUN_ID,
        "source_branch": _BRANCH,
        "target_branch": "main",
        "can_merge": True,
        "can_fast_forward": True,
        "has_conflicts": False,
        "conflict_files": [],
        "commits_ahead": 1,
        "commit_subjects": ["Implement worktree change"],
        "changed_files": [_SOURCE],
        "diff_stat": preview["diff_stat"],
        "uncommitted_in_worktree": False,
        "worktree_dirty_files": [],
        "main_repo_dirty": False,
        "main_dirty_files": [],
        "blocking_reasons": [],
    }
    assert _SOURCE in preview["diff_stat"] and "1 insertion" in preview["diff_stat"]
    assert _git(env.repo_root, "rev-parse", "HEAD") == env.base_head
    assert _git(env.repo_root, "status", "--porcelain") == ""


@pytest.mark.parametrize("strategy", ["ff-only", "merge", "squash"])
def test_merge_strategies_and_cleanup(
    managed: tuple[Path, ExecutionEnv], strategy: MergeStrategy
) -> None:
    workspace_dir, env = managed
    source_head = _commit_worktree(env)
    if strategy == "merge":
        _git(env.repo_root, "config", "user.name", "Repository User")
    message = "Squashed change" if strategy == "squash" else None
    result = merge_worktree(
        workspace_dir,
        _RUN_ID,
        strategy=strategy,
        commit_message=message,
        cleanup_after=True,
        delete_branch=True,
    )
    head = _git(env.repo_root, "rev-parse", "HEAD")
    assert result == {
        "run_id": _RUN_ID,
        "merged": True,
        "strategy": strategy,
        "source_branch": _BRANCH,
        "target_branch": "main",
        "merge_commit": head,
        "changed_files": [_SOURCE],
        "cleaned_up": True,
        "branch_deleted": True,
    }
    assert (env.repo_root / _SOURCE).read_text(encoding="utf-8") == _UPDATE
    assert _git(env.repo_root, "status", "--porcelain") == ""
    assert not env.workdir.exists()
    assert not _git(env.repo_root, "branch", "--list", _BRANCH)
    assert list_managed_worktrees(workspace_dir) == []
    if strategy == "ff-only":
        assert head == source_head
    else:
        parents = _git(env.repo_root, "show", "-s", "--format=%P").split()
        assert parents == ([env.base_head, source_head] if strategy == "merge" else [env.base_head])
        assert _git(env.repo_root, "show", "-s", "--format=%s") == (
            f"Merge {_BRANCH} into main" if strategy == "merge" else message
        )
        expected_name = "Repository User" if strategy == "merge" else "MemCanvas"
        assert _git(env.repo_root, "show", "-s", "--format=%an <%ae>") == (
            f"{expected_name} <memcanvas@local>"
        )


def test_conflict_preview_does_not_change_main_repo(managed: tuple[Path, ExecutionEnv]) -> None:
    workspace_dir, env = managed
    # NUL-delimited Git output must preserve tabs, newlines and Unicode in paths.
    name = "conflict\tfile\n冲突.txt"
    (env.repo_root / name).write_text("base\n", encoding="utf-8")
    base = _commit(env.repo_root, "Add conflict fixture", env.base_head)
    _git(env.workdir, "reset", "--hard", base)
    (env.workdir / name).write_text("ours in worktree\n", encoding="utf-8")
    _commit(env.workdir, "Edit in worktree", base)
    (env.repo_root / name).write_text("ours in main\n", encoding="utf-8")
    main = _commit(env.repo_root, "Edit in main", base)

    preview = preview_worktree_merge(workspace_dir, _RUN_ID)
    assert preview["has_conflicts"] and not preview["can_merge"]
    assert not preview["can_fast_forward"]
    assert preview["conflict_files"] == [name]
    with pytest.raises(InvalidReferenceError, match="merge has conflicts") as caught:
        merge_worktree(workspace_dir, _RUN_ID)
    assert name in str(caught.value)
    assert _git(env.repo_root, "rev-parse", "HEAD") == main
    assert _git(env.repo_root, "status", "--porcelain") == ""
    assert not (env.repo_root / ".git" / "MERGE_HEAD").exists()


def test_delete_branch_can_keep_the_managed_worktree(
    managed: tuple[Path, ExecutionEnv],
) -> None:
    workspace_dir, env = managed
    source_head = _commit_worktree(env)
    result = merge_worktree(workspace_dir, _RUN_ID, strategy="ff-only", delete_branch=True)
    assert result["branch_deleted"] and not result["cleaned_up"]
    assert not _git(env.repo_root, "branch", "--list", _BRANCH)
    assert not _git(env.workdir, "branch", "--show-current")
    assert _git(env.workdir, "rev-parse", "HEAD") == source_head
    assert (env.workdir / _SOURCE).read_text(encoding="utf-8") == _UPDATE
    (entry,) = list_managed_worktrees(workspace_dir)
    assert entry["exists"]


@pytest.mark.parametrize("guard", ["main", "worktree", "no-commits", "detached", "no-ff"])
def test_merge_guards(managed: tuple[Path, ExecutionEnv], guard: str) -> None:
    workspace_dir, env = managed
    if guard != "no-commits":
        _commit_worktree(env)
    if guard == "main":
        (env.repo_root / "main.txt").write_text("dirty", encoding="utf-8")
    elif guard == "worktree":
        (env.workdir / "dirty.txt").write_text("dirty", encoding="utf-8")
    elif guard == "detached":
        _git(env.repo_root, "switch", "--detach")
    elif guard == "no-ff":
        (env.repo_root / "main.txt").write_text("diverged", encoding="utf-8")
        _commit(env.repo_root, "Diverge from source", env.base_head)
    preview = preview_worktree_merge(workspace_dir, _RUN_ID)
    assert preview["can_merge"] == (guard == "no-ff")
    if guard == "main":
        assert preview["main_repo_dirty"] and preview["main_dirty_files"] == ["main.txt"]
    elif guard == "worktree":
        assert preview["uncommitted_in_worktree"] and preview["worktree_dirty_files"] == [
            "dirty.txt"
        ]
    elif guard == "no-commits":
        assert preview["commits_ahead"] == 0 and not preview["can_fast_forward"]
    elif guard == "detached":
        assert preview["target_branch"] is None
    else:
        assert not preview["can_fast_forward"] and not preview["has_conflicts"]
    error = {
        "main": "main repository has uncommitted changes",
        "worktree": "worktree has uncommitted changes",
        "no-commits": "no commits ahead",
        "detached": "detached HEAD",
        "no-ff": "cannot be fast-forwarded",
    }[guard]
    with pytest.raises(InvalidReferenceError, match=error):
        merge_worktree(workspace_dir, _RUN_ID, strategy="ff-only")


def test_merge_requires_a_registered_worktree(managed: tuple[Path, ExecutionEnv]) -> None:
    workspace_dir, env = managed
    with pytest.raises(NotFoundError):
        preview_worktree_merge(workspace_dir, "other-run")
    with pytest.raises(PermissionDeniedError):
        preview_worktree_merge(workspace_dir, "../escape")
    registry = env.workdir.parent / "registry.json"
    entries = json.loads(registry.read_text(encoding="utf-8"))
    entries[_RUN_ID]["branch"] = "main"
    registry.write_text(json.dumps(entries), encoding="utf-8")
    with pytest.raises(PermissionDeniedError):
        merge_worktree(workspace_dir, _RUN_ID)


@pytest.mark.parametrize("strategy", ["merge", "squash"])
def test_failed_merge_restores_main_repo(
    managed: tuple[Path, ExecutionEnv], strategy: MergeStrategy
) -> None:
    workspace_dir, env = managed
    _commit_worktree(env)
    _git(env.repo_root, "config", "commit.gpgSign", "true")
    _git(env.repo_root, "config", "gpg.program", str(workspace_dir / "nonexistent-gpg"))
    with pytest.raises(InvalidReferenceError, match="sign"):
        merge_worktree(workspace_dir, _RUN_ID, strategy=strategy, cleanup_after=True)
    assert _git(env.repo_root, "rev-parse", "HEAD") == env.base_head
    assert _git(env.repo_root, "status", "--porcelain") == ""
    assert not (env.repo_root / ".git" / "MERGE_HEAD").exists()
    assert not (env.repo_root / ".git" / "SQUASH_MSG").exists()
    assert env.workdir.is_dir()
    assert len(list_managed_worktrees(workspace_dir)) == 1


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

def update(kind, **update):
    send(method="session/update", params={
        "sessionId": session,
        "update": {"sessionUpdate": kind, **update},
    })

req = receive()
assert (req["method"], req["id"]) == ("initialize", 1)
assert req["params"] == {
    "protocolVersion": 1,
    "clientCapabilities": {
        "fs": {"readTextFile": False, "writeTextFile": False},
        "terminal": False,
    },
    "clientInfo": {"name": "memcanvas", "version": "1.1.0"},
}
print("ACP server starting", flush=True)
send(id=987, result={"protocolVersion": 999})
send(id=1, result={"protocolVersion": 1})

req = receive()
params = {"cwd": str(Path.cwd()), "mcpServers": []}
session = "new-session"
if scenario in {"resume", "resume-fallback", "resume-with-result"}:
    assert (req["method"], req["id"]) == ("session/load", 2)
    assert req["params"] == {"sessionId": "previous-session", **params}
    if scenario == "resume-fallback":
        send(id=2, error={"code": -32000, "message": "Session unavailable"})
        req = receive()
    elif scenario == "resume-with-result":
        session = "loaded-session"
        send(id=2, result={"sessionId": session})
    else:
        session = "previous-session"
        send(id=2, result=None)
if session == "new-session":
    assert (req["method"], req["id"], req["params"]) == ("session/new", 3, params)
    send(id=3, result={"sessionId": session})

req = receive()
assert req["method"] == "session/prompt" and req["params"]["sessionId"] == session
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
elif scenario == "permissions" or scenario == "permissions-no-reject":
    send(id="unknown", method="fs/read_text_file", params={})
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
) -> list[AgentEvent]:
    async def run() -> list[AgentEvent]:
        directory = repo.parent / "workspace"
        bind_workspace_repo(directory, repo)
        with MemCanvasWorkspace() as ws:
            canvas_id = init_canvas_from_repo(ws, directory, "human")["canvas_id"]
            packet = build_coding_task_packet(ws, directory, "human", canvas_id, prompt="Update")
            env = prepare_execution_env(directory, repo, _RUN_ID, execution_mode="direct")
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
    *_, terminal = _run_acp(repo, acp_adapter, resume="previous-session")
    assert terminal.event_type == "run.completed", terminal.payload
    assert terminal.payload["result"]["coding_summary"]["external_session_id"] == session_id


@pytest.mark.parametrize(
    ("mode", "with_reject", "option_id"),
    [("auto", True, "approve"), ("read-only", True, "deny"), ("ask", False, None)],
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
        state = subprocess.run(
            ["ps", "-p", str(pid), "-o", "stat="],
            text=True,
            capture_output=True,
            check=False,
            timeout=5,
        ).stdout.strip()
        assert not state or state.startswith("Z")


def test_acp_transport_resolution_and_command(repo: Path, acp_adapter: AntigravityAdapter) -> None:
    assert resolve_coding_transport(acp_adapter) == "stream-json"
    assert resolve_coding_transport(acp_adapter, "acp") == "acp"
    with pytest.raises(InvalidReferenceError, match="Codex CLI does not support ACP transport"):
        resolve_coding_transport(CodexAdapter(), "acp")
    with pytest.raises(InvalidReferenceError, match="does not support ACP"):
        CodexAdapter().build_acp_command(repo)
    command = [acp_adapter.cli_override, "acp", "--stdio"]
    assert acp_adapter.build_acp_command(repo) == [*command, "--sandbox"]
    assert acp_adapter.build_acp_command(repo, permission_mode="auto") == command
    assert acp_adapter.build_acp_command(
        repo, permission_mode="auto", allow_dangerous_auto=True
    ) == [*command, "--dangerously-skip-permissions"]
