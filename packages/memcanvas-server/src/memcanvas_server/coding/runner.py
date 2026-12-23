"""Stream an external coding process through the shared AgentEvent lifecycle."""

from __future__ import annotations

import asyncio
import os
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
from .events import _stderr_tail, _stream_json_output, _write_stdin
from .host_mcp import HostMcpResolution
from .host_mcp_wire import launch_config, redactor
from .output import _Output
from .process_group import (
    _PROCESS_GROUPS,
    _finish_process,
    _kill_windows_tree,
)
from .process_group import (
    _terminate_group as _terminate_process_group,
)


async def _terminate_group(process: asyncio.subprocess.Process) -> None:
    await _terminate_process_group(
        process, os_module=os, kill_windows_tree=_kill_windows_tree
    )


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
    host_mcp: HostMcpResolution | None = None,
    on_mcp: Callable[[], None] | None = None,
    external_session_id: str | None = None,
    on_thread=None,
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

    def phase(name: str) -> AgentEvent:
        return AgentEvent(run_id=run_id, step=1, event_type="coding.phase", payload={"phase": name})

    resolved = host_mcp or HostMcpResolution()
    redact = redactor(resolved)
    with launch_config(adapter.id, transport, argv, resolved) as (argv, extra_env):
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
                claude.command(argv, reasoning_effort, control=control is not None)
                if claude
                else argv
            )
            from .instances import agy_cli_env

            spawn_env = {**adapter.process_env(checkout_environment()), **extra_env}
            if transport != "acp":
                spawn_env = agy_cli_env(adapter, spawn_env)
            yield phase("connecting")
            spawn = asyncio.create_task(
                asyncio.create_subprocess_exec(
                    *command,
                    cwd=str(env.workdir),
                    env=spawn_env,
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
            if transport == "stream-json" and on_mcp:
                on_mcp()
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
                    host_mcp=resolved,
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
                    host_mcp=resolved,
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
                    if transport == "stream-json" and not control:
                        yield phase("waiting_first_token")
                    async for item in items:
                        if item.kind == "phase":
                            yield phase(item.text)
                            continue
                        if item.kind == "session" and item.session_id and on_thread:
                            on_thread(item.session_id)
                        if item.kind == "session" and transport != "stream-json" and on_mcp:
                            on_mcp()
                        item = item.model_copy(
                            update={
                                "text": redact(item.text),
                                "output": redact(item.output),
                                "args": redact(item.args),
                            }
                        )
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
                        graceful=(
                            transport != "stream-json" or bool(control and not control.fallback)
                        )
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
        error=redact(error),
        exit_code=exit_code,
        stderr_tail=redact(stderr_tail),
    )
