"""Stream an external coding process through the shared AgentEvent lifecycle."""

from __future__ import annotations

import asyncio
import atexit
import os
import signal
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from memcanvas.engine.artifacts import load_workspace_repo_root
from memcanvas.engine.repo_sync import analyze_canvas_drift
from memcanvas.runtime import AgentEvent, AgentRunResult
from memcanvas.runtime.cost import CostSummary
from memcanvas.runtime.run_types import StepTrace
from memcanvas.storage.run_repo import AgentSpanRecord
from memcanvas.workspace import MemCanvasWorkspace

from memcanvas_server.coding.acp import run_acp_session
from memcanvas_server.coding.adapters import (
    CodingAgentAdapter,
    NormalizedStreamEvent,
    PermissionMode,
)
from memcanvas_server.coding.checkout import ExecutionEnv, collect_execution_diff
from memcanvas_server.coding.packet import CodingTaskPacket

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


async def _write_stdin(writer: asyncio.StreamWriter, payload: str | None) -> None:
    try:
        if payload is not None:
            writer.write(payload.encode("utf-8"))
            await writer.drain()
    except (BrokenPipeError, ConnectionResetError):
        pass
    finally:
        writer.close()
        with suppress(BrokenPipeError, ConnectionResetError):
            await writer.wait_closed()


async def _stderr_tail(reader: asyncio.StreamReader) -> str:
    tail = b""
    while chunk := await reader.read(4096):
        tail = (tail + chunk)[-16384:]
    return tail.decode("utf-8", errors="replace")[-4096:]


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
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        await process.wait()
        return

    # The group can outlive the parent, including children that inherited neither pipe.
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            break
        await asyncio.sleep(0.05)
    else:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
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


async def _stream_json_output(
    process: asyncio.subprocess.Process, adapter: CodingAgentAdapter, cancel_event: asyncio.Event
) -> AsyncIterator[NormalizedStreamEvent]:
    assert process.stdout is not None
    cancel_task = asyncio.create_task(cancel_event.wait())
    read_task = asyncio.create_task(process.stdout.readline())
    try:
        while not cancel_event.is_set():
            done, _ = await asyncio.wait(
                {read_task, cancel_task}, return_when=asyncio.FIRST_COMPLETED
            )
            if cancel_task in done:
                break
            line = read_task.result()
            if not line:
                # A child can close stdout while continuing to run.
                wait_task = asyncio.create_task(process.wait())
                try:
                    await asyncio.wait(
                        {wait_task, cancel_task}, return_when=asyncio.FIRST_COMPLETED
                    )
                finally:
                    wait_task.cancel()
                    await asyncio.gather(wait_task, return_exceptions=True)
                break
            for item in adapter.parse_line(line.decode("utf-8", errors="replace")):
                yield item
            read_task = asyncio.create_task(process.stdout.readline())
    finally:
        cancel_task.cancel()
        read_task.cancel()
        await asyncio.gather(read_task, cancel_task, return_exceptions=True)


class _Output:
    def __init__(self, run_id: str, on_span: Callable[[AgentSpanRecord], None]) -> None:
        self.run_id = run_id
        self.on_span = on_span
        self.parts: list[str] = []
        self.final_answer: str | None = None
        self.session_id: str | None = None
        self.error: str = ""
        self.terminal_error = ""
        self.pending: dict[str, tuple[str, dict[str, Any], str, float]] = {}
        self.tools: list[dict[str, Any]] = []

    def _called(self, item: NormalizedStreamEvent, call_id: str) -> AgentEvent:
        name = item.tool_name or "external_tool"
        self.pending[call_id] = (
            name,
            item.args,
            datetime.now(UTC).isoformat(),
            time.monotonic(),
        )
        return AgentEvent(
            run_id=self.run_id,
            event_type="tool.called",
            step=1,
            payload={"call_id": call_id, "name": name, "args": item.args},
        )

    def _completed(self, item: NormalizedStreamEvent, call_id: str) -> AgentEvent:
        name, args, started, clock = self.pending.pop(call_id)
        duration = (time.monotonic() - clock) * 1000
        output = item.output[-4096:]
        error = (output or "External tool failed.") if not item.ok else None
        payload = {
            "call_id": call_id,
            "name": name,
            "args": args or item.args,
            "ok": item.ok,
            "duration_ms": round(duration, 1),
            "error": error,
            "summary": {"output": output} if output else {},
        }
        self.tools.append(payload)
        self.on_span(
            AgentSpanRecord(
                id=uuid.uuid4().hex,
                run_id=self.run_id,
                step=1,
                span_type="tool",
                name=name,
                status="ok" if item.ok else "error",
                started_at=started,
                duration_ms=duration,
                attributes={
                    "call_id": call_id,
                    "args": payload["args"],
                    "output": output,
                },
                error=error,
            )
        )
        return AgentEvent(run_id=self.run_id, event_type="tool.completed", step=1, payload=payload)

    def consume(self, item: NormalizedStreamEvent) -> list[AgentEvent]:
        if item.kind == "session":
            self.session_id = item.session_id or self.session_id
        elif item.kind == "error":
            self.error = item.text or "Coding CLI reported an error."
            if item.final:
                self.terminal_error = self.error
            return [
                AgentEvent(
                    run_id=self.run_id,
                    event_type="llm.delta",
                    step=1,
                    payload={"content": "", "reasoning": "", "error": self.error},
                )
            ]
        elif item.kind in {"delta", "reasoning"} and item.text:
            text = item.text
            if item.final:
                self.final_answer = text
                streamed = "".join(self.parts)
                if streamed.rstrip().endswith(text.rstrip()):
                    text = ""
                elif text.startswith(streamed):
                    text = text[len(streamed) :]
            if not text:
                return []
            if item.kind == "delta":
                self.parts.append(text)
            return [
                AgentEvent(
                    run_id=self.run_id,
                    event_type="llm.delta",
                    step=1,
                    payload={
                        "content": text if item.kind == "delta" else "",
                        "reasoning": text if item.kind == "reasoning" else "",
                    },
                )
            ]
        elif item.kind in {"tool_called", "tool_completed"}:
            call_id = item.call_id
            if not call_id and item.kind == "tool_completed":
                call_id = next(reversed(self.pending), "")
            call_id = call_id or uuid.uuid4().hex
            events = []
            if call_id not in self.pending:
                events.append(self._called(item, call_id))
            if item.kind == "tool_completed":
                events.append(self._completed(item, call_id))
            return events
        return []

    def finish_pending(self, reason: str) -> list[AgentEvent]:
        return [
            self._completed(
                NormalizedStreamEvent(kind="tool_completed", ok=False, output=reason), call_id
            )
            for call_id in list(self.pending)
        ]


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
    transport: Literal["stream-json", "acp"] = "stream-json",
    acp_prompt: str | None = None,
    permission_mode: PermissionMode = "ask",
) -> AsyncIterator[AgentEvent]:
    run_id = env.run_id
    context = packet.compiled_context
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

    yield AgentEvent(
        run_id=run_id,
        event_type="run.started",
        payload={
            "canvas_id": packet.canvas_id,
            "coding_agent": adapter.id,
            "workdir": str(env.workdir),
            "transport": transport,
        },
    )
    step_metadata = {
        "compiled_tokens": context.estimated_tokens,
        "token_budget": context.token_budget,
        "expansion_hint_count": len(context.expansion_hints),
        "omitted_ref_count": len(context.omitted_refs),
        "injected_caveat_count": len(packet.caveats),
        "packet_budget": packet.budget.model_dump(),
    }
    on_span(
        AgentSpanRecord(
            id=uuid.uuid4().hex,
            run_id=run_id,
            step=1,
            span_type="compile",
            name="build_coding_task_packet",
            started_at=started_at,
            token_out=packet.budget.rendered_tokens,
            attributes=step_metadata,
        )
    )
    yield AgentEvent(run_id=run_id, event_type="step.started", step=1, payload=step_metadata)

    if not cancel_event.is_set():
        spawn = asyncio.create_task(
            asyncio.create_subprocess_exec(
                *argv,
                cwd=str(env.workdir),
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
            error = str(exc)

    if process is not None:
        _PROCESS_GROUPS.add(process.pid)
        assert process.stdout is not None and process.stderr is not None
        assert process.stdin is not None
        stderr_task = asyncio.create_task(_stderr_tail(process.stderr))
        stdin_task = None
        if transport == "acp":
            items = run_acp_session(
                process,
                workdir=env.workdir,
                prompt=acp_prompt if acp_prompt is not None else packet.rendered_prompt,
                permission_mode=permission_mode,
                cancel_event=cancel_event,
                resume_session_id=external_session_id,
            )
        else:
            stdin_task = asyncio.create_task(_write_stdin(process.stdin, stdin_payload))
            items = _stream_json_output(process, adapter, cancel_event)
        try:
            async with aclosing(items):
                async for item in items:
                    for event in output.consume(item):
                        yield event
        except asyncio.CancelledError:
            cancelled = True
            cancel_event.set()
        except Exception as exc:
            error = str(exc)
        finally:
            # Drain both pipes while reaping the group, even if the CLI leader has exited.
            finish = asyncio.create_task(
                _finish_process(
                    process,
                    stdin_task,
                    stderr_task,
                    graceful=transport == "acp" and not cancel_event.is_set() and not error,
                )
            )
            try:
                stderr_tail = await asyncio.shield(finish)
            except asyncio.CancelledError:
                cancel_event.set()
                stderr_tail = await finish
            exit_code = process.returncode
    cancelled = cancelled or cancel_event.is_set()
    if not cancelled:
        error = error or output.terminal_error
        # ACP reports completion via the prompt response, then the server is shut down.
        if not error and transport == "stream-json" and exit_code not in {None, 0}:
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
        diff = await asyncio.to_thread(collect_execution_diff, env)
    except asyncio.CancelledError:
        cancel_event.set()
    except Exception as exc:
        diff["diff_error"] = str(exc)

    if auto_sync_drift and not cancel_event.is_set():
        try:
            if load_workspace_repo_root(workspace_dir) != env.repo_root:
                drift_report = {"error": "Workspace repository binding changed during the run."}
            else:
                drift_report = await asyncio.to_thread(
                    analyze_canvas_drift, workspace, workspace_dir, actor_id, packet.canvas_id,
                    base_ref=env.base_head, head_ref=diff.get("head_sha"),
                    changed_files=diff["changed_files"],
                )
        except asyncio.CancelledError:
            cancel_event.set()
        except Exception as exc:
            drift_report = {"error": str(exc)}

    cancelled = cancelled or cancel_event.is_set()
    duration_ms = (time.monotonic() - clock) * 1000
    on_span(
        AgentSpanRecord(
            id=uuid.uuid4().hex,
            run_id=run_id,
            step=1,
            span_type="process",
            name=adapter.id,
            started_at=started_at,
            duration_ms=duration_ms,
            status="cancelled" if cancelled else "error" if error else "ok",
            attributes={
                "workdir": str(env.workdir),
                "exit_code": exit_code,
                "external_session_id": output.session_id,
            },
            error=error or None,
        )
    )

    summary = {
        **diff,
        "coding_agent": adapter.id,
        "transport": transport,
        "external_session_id": output.session_id,
        "exit_code": exit_code,
        "stderr_tail": stderr_tail,
        "injected_caveats": [item.model_dump(mode="json") for item in packet.caveats],
        "packet_budget": packet.budget.model_dump(),
        "drift_report": drift_report,
    }
    answer = (output.final_answer or "".join(output.parts)).strip()
    result = AgentRunResult(
        task_id=run_id,
        backend_name=adapter.id,
        agent_id=actor_id,
        final_answer=answer,
        steps_taken=1,
        terminated_reason="cancelled" if cancelled else error or "completed",
        cost=CostSummary(
            context_tokens=packet.budget.rendered_tokens,
            tool_calls=len(output.tools),
            latency_ms=duration_ms,
        ),
        traces=[
            StepTrace(
                step=1,
                compiled_tokens=context.estimated_tokens,
                expansion_hint_count=len(context.expansion_hints),
                omitted_ref_count=len(context.omitted_refs),
                tool_calls=output.tools,
                assistant_content=answer,
            )
        ],
    ).model_dump(mode="json")
    result["coding_summary"] = summary
    payload = {"result": result}
    if cancelled:
        event_type = "run.cancelled"
    elif error:
        event_type = "run.failed"
        payload.update({"error": error, "coding_summary": summary})
    else:
        event_type = "run.completed"
    yield AgentEvent(run_id=run_id, event_type=event_type, step=1, payload=payload)


async def _discard_stdout(reader: asyncio.StreamReader) -> None:
    while await reader.read(65536):
        pass
