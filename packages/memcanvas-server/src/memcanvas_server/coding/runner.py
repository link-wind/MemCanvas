"""Stream an external coding process through the shared AgentEvent lifecycle."""

from __future__ import annotations

import asyncio
import atexit
import os
import signal
import subprocess
import time
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from memcanvas.engine.artifacts import load_workspace_repo_root
from memcanvas.engine.repo_sync import analyze_canvas_drift, checkout_environment
from memcanvas.runtime import AgentEvent
from memcanvas.storage.run_repo import AgentSpanRecord
from memcanvas.workspace import MemCanvasWorkspace

from memcanvas_server.coding.acp import run_acp_session
from memcanvas_server.coding.checkout import ExecutionEnv, collect_execution_diff
from memcanvas_server.coding.codex_app_server import CodexAppServer
from memcanvas_server.coding.packet import CodingTaskPacket

from .adapters import CodingAgentAdapter, PermissionMode
from .dialects.claude_session import ClaudeSession, UnsupportedControl
from .events import _discard_stdout, _stderr_tail, _stream_json_output, _write_stdin
from .output import _Output

_PROCESS_GROUPS: set[int] = set()


def _kill_windows_tree(pid: int) -> None:
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    subprocess.run(
        [str(system / "taskkill.exe"), "/PID", str(pid), "/T", "/F"],
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=5,
        check=False,
    )


@atexit.register
def _kill_remaining_process_groups() -> None:
    for pid in _PROCESS_GROUPS:
        with suppress(OSError, subprocess.TimeoutExpired):
            if os.name == "nt":
                _kill_windows_tree(pid)
            else:
                os.killpg(pid, signal.SIGKILL)


async def _signal_group(pid: int, sig: int) -> None:
    try:
        os.killpg(pid, sig)
    except PermissionError:
        # On macOS a group in the middle of exiting can briefly report EPERM.
        # Only ESRCH on a subsequent existence check means cleanup is complete.
        await asyncio.sleep(0.05)
        os.killpg(pid, 0)
        raise


async def _terminate_group(process: asyncio.subprocess.Process) -> None:
    if os.name == "nt":
        if process.returncode is None:
            with suppress(OSError, subprocess.TimeoutExpired):
                await asyncio.to_thread(_kill_windows_tree, process.pid)
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.kill()
        await process.wait()
        return

    try:
        await _signal_group(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        await process.wait()
        return

    # The group can outlive the parent, including children that inherited neither pipe.
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        try:
            await _signal_group(process.pid, 0)
        except ProcessLookupError:
            break
        await asyncio.sleep(0.05)
    else:
        with suppress(ProcessLookupError):
            await _signal_group(process.pid, signal.SIGKILL)
    await process.wait()


async def _finish_process(
    process: asyncio.subprocess.Process,
    stdin_task: asyncio.Task[None] | None,
    stderr_task: asyncio.Task[str],
    *,
    graceful: bool,
) -> str:
    assert process.stdout is not None and process.stdin is not None
    drain = asyncio.create_task(_discard_stdout(process.stdout))
    try:
        if stdin_task is None:
            process.stdin.close()
        if graceful:
            with suppress(TimeoutError):
                await asyncio.wait_for(process.wait(), timeout=0.3)
        await _terminate_group(process)
        if stdin_task is not None:
            await asyncio.gather(stdin_task, return_exceptions=True)
        else:
            with suppress(BrokenPipeError, ConnectionResetError):
                await process.stdin.wait_closed()
        (stderr,) = await asyncio.gather(stderr_task, return_exceptions=True)
        return stderr if isinstance(stderr, str) else ""
    finally:
        drain.cancel()
        await asyncio.gather(drain, return_exceptions=True)
        _PROCESS_GROUPS.discard(process.pid)


async def stream_coding_run(
    *,
    workspace: MemCanvasWorkspace,
    workspace_dir: Path,
    actor_id: str,
    packet: CodingTaskPacket,
    env: ExecutionEnv,
    adapter: CodingAgentAdapter,
    argv: list[str],
    stdin_payload: str | None,
    auto_sync_drift: bool,
    cancel_event: asyncio.Event,
    on_span: Callable[[AgentSpanRecord], None],
    external_session_id: str | None = None,
    transport: Literal["stream-json", "acp", "app-server"] = "stream-json",
    codex: CodexAppServer | None = None,
    claude: ClaudeSession | None = None,
    interactions=None,
    record_models=None,
    reasoning_effort: str | None = None,
    on_process: Callable[[asyncio.subprocess.Process], None] | None = None,
    model: str | None = None,
    acp_prompt: str | None = None,
    permission_mode: PermissionMode = "ask",
    attachments: list[Any] = (),  # type: ignore[assignment]
) -> AsyncIterator[AgentEvent]:
    run_id = env.run_id
    started_at = datetime.now(UTC).isoformat()
    clock = time.monotonic()
    output = _Output(run_id, on_span)
    if transport == "stream-json":
        output.session_id = external_session_id
    cancelled = False
    error = ""
    stderr_tail = ""
    process: asyncio.subprocess.Process | None = None
    exit_code: int | None = None

    if transport not in adapter.capabilities.effort_transports:
        reasoning_effort = None
    elif adapter.id == "codex" and transport == "stream-json":
        argv, reasoning_effort = adapter.exec_effort(argv, reasoning_effort)
    elif adapter.id == "agy" and transport == "stream-json":
        argv, reasoning_effort = adapter.exec_effort(argv, model, reasoning_effort)
    elif claude:
        reasoning_effort = claude.reasoning_effort = claude.supported_effort(reasoning_effort)
    for event in output.started(
        adapter, env, packet, transport, started_at, model, reasoning_effort
    ):
        yield event

    for control in [claude, None] if claude else [None]:
        if cancel_event.is_set():
            break
        if claude and claude.fallback:
            yield AgentEvent(
                run_id=run_id,
                event_type="llm.delta",
                step=1,
                payload={"content": "", "reasoning": claude.fallback},
            )
        process = None
        command = (
            claude.command(argv, reasoning_effort, control=control is not None) if claude else argv
        )
        spawn = asyncio.create_task(
            asyncio.create_subprocess_exec(
                *command,
                cwd=str(env.workdir),
                env=adapter.process_env(checkout_environment()),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=os.name == "posix",
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                limit=4 * 1024 * 1024,
            )
        )
        try:
            process = await asyncio.shield(spawn)
        except asyncio.CancelledError:
            cancelled = True
            cancel_event.set()
            with suppress(OSError, ValueError):
                process = await spawn
        except (OSError, ValueError) as exc:
            if control:
                control.fallback = "Claude control launch failed. Using one-way stream-json."
                continue
            error = str(exc)
            break
        if process is None:
            break
        if on_process is not None:
            on_process(process)
        _PROCESS_GROUPS.add(process.pid)
        assert process.stdout is not None and process.stderr is not None
        assert process.stdin is not None
        auth_failure = asyncio.get_running_loop().create_future()
        stderr_task = asyncio.create_task(
            _stderr_tail(process.stderr, adapter.login_error, auth_failure)
        )
        stdin_task = None
        if transport == "app-server":
            assert codex is not None
            items = codex.events(
                process,
                cwd=env.workdir,
                prompt=packet.rendered_prompt,
                resume=external_session_id,
                permission=permission_mode,
                model=model,
                reasoning_effort=reasoning_effort,
                attachments=list(attachments),
            )
        elif transport == "acp":
            items = run_acp_session(
                process,
                workdir=env.workdir,
                prompt=acp_prompt if acp_prompt is not None else packet.rendered_prompt,
                permission_mode=permission_mode,
                cancel_event=cancel_event,
                resume_session_id=external_session_id,
                interactions=interactions,
                record_models=record_models,
                auth_failure=auth_failure,
                login_error=adapter.login_error,
                model=model,
                reasoning_effort=reasoning_effort,
                attachments=list(attachments),
            )
        elif control:
            items = control.events(
                process,
                packet.rendered_prompt,
                permission_mode,
                model,
                external_session_id,
                attachments=list(attachments),
            )
        else:
            stdin_task = asyncio.create_task(_write_stdin(process.stdin, stdin_payload))
            items = _stream_json_output(process, adapter, cancel_event, auth_failure)
        try:
            async with aclosing(items):
                async for item in items:
                    for event in output.consume(item):
                        yield event
        except asyncio.CancelledError:
            cancelled = True
            cancel_event.set()
        except UnsupportedControl:
            control.fallback = (
                "Claude control unavailable. Using one-way stream-json without "
                "approvals, questions or steering."
            )
            continue
        except Exception as exc:
            error = str(exc)
        finally:
            # Drain both pipes while reaping the group, even if the CLI leader has exited.
            finish = asyncio.create_task(
                _finish_process(
                    process,
                    stdin_task,
                    stderr_task,
                    graceful=(transport != "stream-json" or bool(control and not control.fallback))
                    and not cancel_event.is_set()
                    and not error,
                )
            )
            try:
                stderr_tail = await asyncio.shield(finish)
            except asyncio.CancelledError:
                cancel_event.set()
                stderr_tail = await finish
            exit_code = process.returncode
        if auth_failure.done():
            error = auth_failure.result()
        break
    cancelled = cancelled or cancel_event.is_set()
    if not cancelled:
        error = error or output.terminal_error
        # ACP reports completion via the prompt response, then the server is shut down.
        if (
            not error
            and transport == "stream-json"
            and (not claude or claude.fallback)
            and exit_code not in {None, 0}
        ):
            error = output.error or f"{adapter.name} exited with code {exit_code}."
    for event in output.finish_pending(
        "Run cancelled." if cancelled else "The CLI did not return a tool result."
    ):
        yield event

    diff: dict[str, Any] = {
        "workdir": str(env.workdir),
        "branch": env.branch,
        "changed_files": [],
        "diff_stat": "",
    }
    drift_report = None
    try:
        if not env.folder_only:
            diff = await asyncio.to_thread(collect_execution_diff, env)
    except asyncio.CancelledError:
        cancel_event.set()
    except Exception as exc:
        diff["diff_error"] = str(exc)

    if (auto_sync_drift or env.checkout_id) and not cancel_event.is_set():
        try:
            if load_workspace_repo_root(workspace_dir) != env.repo_root:
                drift_report = {"error": "Workspace repository binding changed during the run."}
            else:
                drift_report = await asyncio.to_thread(
                    analyze_canvas_drift,
                    workspace,
                    workspace_dir,
                    actor_id,
                    packet.canvas_id,
                    base_ref=env.base_head,
                    head_ref=diff.get("head_sha"),
                    changed_files=diff["changed_files"],
                    checkout_root=env.worktree_path,
                )
        except asyncio.CancelledError:
            cancel_event.set()
        except Exception as exc:
            drift_report = {"error": str(exc)}

    cancelled = cancelled or cancel_event.is_set()
    yield output.terminal_event(
        adapter=adapter,
        actor_id=actor_id,
        packet=packet,
        env=env,
        transport=transport,
        codex=codex,
        claude=claude,
        diff=diff,
        drift_report=drift_report,
        started_at=started_at,
        clock=clock,
        cancelled=cancelled,
        error=error,
        exit_code=exit_code,
        stderr_tail=stderr_tail,
    )
