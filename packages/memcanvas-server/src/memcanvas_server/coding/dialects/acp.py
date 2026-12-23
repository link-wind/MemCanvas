"""ACP client for a single prompt over newline-delimited JSON-RPC on stdio."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Coroutine
from contextlib import suppress
from pathlib import Path
from typing import Any

from memcanvas.domain.errors import InvalidReferenceError

from ..attachments import acp_prompt_blocks
from ..context_usage import acp_context_usage, acp_prompt_usage
from ..driver import PermissionMode
from ..events import NormalizedStreamEvent, _object, _text
from ..host_mcp_wire import acp_servers
from .acp_files import read_text_file
from .acp_options import antigravity_host_meta, effort_change, mode_change, model_change


class _SessionCancelled(Exception):
    pass


async def _wait_for_io[T](operation: Coroutine[Any, Any, T], cancelled: asyncio.Task[bool]) -> T:
    task = asyncio.create_task(operation)
    try:
        done, _ = await asyncio.wait({task, cancelled}, return_when=asyncio.FIRST_COMPLETED)
        if cancelled in done:
            raise _SessionCancelled
        return task.result()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def _write(writer: asyncio.StreamWriter, **message: Any) -> None:
    line = json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False, separators=(",", ":"))
    writer.write((line + "\n").encode("utf-8"))
    await writer.drain()


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(_content_text(item) for item in content)
    block = _object(content)
    if block.get("type") == "text" and isinstance(block.get("text"), str):
        return block["text"]
    return ""


def _update_event(params: dict[str, Any]) -> NormalizedStreamEvent | None:
    update = _object(params.get("update"))
    match update.get("sessionUpdate"):
        case "agent_message_chunk" | "agent_thought_chunk" as kind:
            return NormalizedStreamEvent(
                kind="delta" if kind == "agent_message_chunk" else "reasoning",
                text=_content_text(update.get("content")),
            )
        case "tool_call":
            return NormalizedStreamEvent(
                kind="tool_called",
                call_id=str(update.get("toolCallId") or ""),
                tool_name=str(update.get("title") or update.get("kind") or "tool"),
                args=_object(update.get("rawInput")),
            )
        case "tool_call_update" if update.get("status") in (
            "completed",
            "failed",
            "error",
            "cancelled",
        ):
            return NormalizedStreamEvent(
                kind="tool_completed",
                call_id=str(update.get("toolCallId") or ""),
                tool_name=str(update.get("title") or update.get("kind") or "tool"),
                output=_text(update.get("rawOutput", update.get("content"))),
                ok=update.get("status") == "completed",
            )
        case "usage_update":
            return acp_context_usage(update)
    return None


def _permission_outcome(params: dict[str, Any], mode: PermissionMode) -> dict[str, str]:
    options = params.get("options")
    valid = (
        [
            option
            for option in options
            if isinstance(option, dict) and isinstance(option.get("optionId"), str)
        ]
        if isinstance(options, list)
        else []
    )
    kind = "allow_once" if mode == "auto" else "reject_once"
    selected = next((option for option in valid if option.get("kind") == kind), None)
    if selected is None:
        return {"outcome": "cancelled"}
    return {"outcome": "selected", "optionId": selected["optionId"]}


async def run_acp_session(
    process: asyncio.subprocess.Process,
    *,
    workdir: Path,
    prompt: str,
    permission_mode: PermissionMode,
    cancel_event: asyncio.Event,
    resume_session_id: str | None = None,
    host_mcp=None,
    model: str | None = None,
    reasoning_effort: str | None = None,
    interactions=None,
    record_models=None,
    login_error=None,
    auth_failure=None,
    attachments: list[Any] = (),  # type: ignore[assignment]
) -> AsyncIterator[NormalizedStreamEvent]:
    """Run the protocol while the caller owns the process group and stderr."""
    reader, writer = process.stdout, process.stdin
    assert reader is not None and writer is not None

    async def stopped():
        if auth_failure is None:
            return await cancel_event.wait()
        stop = asyncio.create_task(cancel_event.wait())
        try:
            await asyncio.wait([stop, auth_failure], return_when=asyncio.FIRST_COMPLETED)
            return True
        finally:
            stop.cancel()
            await asyncio.gather(stop, return_exceptions=True)

    cancelled = asyncio.create_task(stopped())

    async def send(**message: Any) -> None:
        await _wait_for_io(_write(writer, **message), cancelled)

    session_id = None
    init_result: dict[str, Any] = {}
    config_options = []
    pending_mode = None
    auto_denied: list[str] = []
    denied_notes: dict[str, str] = {}
    text_after_denial = True
    request_id, method = 1, "initialize"
    session_params = {"cwd": str(workdir), "mcpServers": acp_servers(host_mcp) if host_mcp else []}
    try:
        yield NormalizedStreamEvent(kind="phase", text="initializing")
        await send(
            id=request_id,
            method=method,
            params={
                "protocolVersion": 1,
                "clientCapabilities": {
                    "fs": {"readTextFile": True, "writeTextFile": False},
                    "terminal": False,
                },
                "clientInfo": {"name": "memcanvas", "version": "1.1.0"},
            },
        )
        deadline = asyncio.get_running_loop().time() + 15
        while True:
            async with asyncio.timeout_at(deadline):
                line = await _wait_for_io(reader.readline(), cancelled)
            if not line:
                break
            try:
                message = _object(json.loads(line))
            except ValueError:
                if login_error and (reason := login_error(line.decode(errors="replace"))):
                    raise InvalidReferenceError(reason) from None
                continue
            if message.get("jsonrpc") != "2.0":
                continue

            if "method" in message:
                incoming_method = message["method"]
                params = _object(message.get("params"))
                if "id" not in message:
                    if (
                        method == "session/prompt"
                        and incoming_method == "session/update"
                        and (event := _update_event(params))
                    ):
                        if event.kind == "delta" and event.text.strip():
                            text_after_denial = True
                        elif (
                            event.kind == "tool_completed"
                            and not event.ok
                            and not event.output
                            and event.call_id in denied_notes
                        ):
                            event = event.model_copy(
                                update={"output": denied_notes.pop(event.call_id)}
                            )
                        yield event
                elif incoming_method == "fs/read_text_file":
                    reply = await asyncio.to_thread(read_text_file, workdir, params)
                    await send(id=message["id"], **reply)
                elif incoming_method == "session/request_permission":
                    mode = permission_mode
                    user_declined = False
                    if (
                        method != "session/prompt"
                        or params.get("sessionId", session_id) != session_id
                    ):
                        mode = "read-only"
                    tool = _object(params.get("toolCall"))
                    if (
                        mode == "ask"
                        and interactions
                        and interactions.active.capabilities.approvals
                    ):
                        if tool and _permission_outcome(params, "auto")["outcome"] == "selected":
                            decision = await _wait_for_io(
                                interactions.approval_decision(
                                    str(tool.get("toolCallId") or message["id"]),
                                    tool.get("title") or tool.get("kind") or "ACP tool",
                                    _object(tool.get("rawInput")) or tool,
                                    decline_feedback=False,
                                ),
                                cancelled,
                            )
                            mode = "auto" if decision.approved else "read-only"
                            user_declined = not decision.approved
                    outcome = _permission_outcome(params, mode)
                    await send(id=message["id"], result={"outcome": outcome})
                    if mode != "auto":
                        label = str(
                            tool.get("title") or tool.get("name") or tool.get("kind") or "tool"
                        ).strip()
                        call_id = str(tool.get("toolCallId") or "")
                        if user_declined:
                            if call_id:
                                denied_notes[call_id] = "用户拒绝了此次工具权限请求。"
                        else:
                            auto_denied.append(label)
                            text_after_denial = False
                            if call_id:
                                denied_notes[call_id] = (
                                    "只读模式已拦截此权限请求（切换为「询问」或「自动」以允许执行）。"
                                )
                        yield NormalizedStreamEvent(
                            kind="reasoning", text="Denied a headless ACP permission request.\n"
                        )
                else:
                    await send(
                        id=message["id"], error={"code": -32601, "message": "Method not found"}
                    )
                continue

            if message.get("id") != request_id:
                continue
            error = message.get("error")
            if error is not None:
                detail = _text(_object(error).get("message") or error)
                reason = login_error and login_error(detail)
                if method in ("session/new", "session/load") and (
                    _object(error).get("code") == -32000
                    or "authentication required" in detail.lower()
                    or "sign in" in detail.lower()
                ):
                    reason = reason or (login_error and login_error("Authentication required"))
                    raise InvalidReferenceError(
                        reason or "ACP authentication required. Please sign in."
                    )
                if reason or method != "session/load":
                    raise InvalidReferenceError(reason or f"ACP {method} failed: {detail}")
            if method == "session/prompt":
                if event := acp_prompt_usage(_object(message.get("result"))):
                    yield event
                if auto_denied and not text_after_denial:
                    names = "、".join(dict.fromkeys(auto_denied))[:160]
                    raise InvalidReferenceError(
                        f"只读模式拦截了工具权限请求（{names}），Agent 提前终止而未完成回复。"
                        "请点击左下角权限按钮切换为「询问」或「自动」后重试。"
                    )
                return
            if method == "initialize":
                init_result = _object(message.get("result"))
            if method == "initialize" and resume_session_id:
                yield NormalizedStreamEvent(kind="phase", text="resuming_thread")
                request_id, method = 2, "session/load"
                await send(
                    id=request_id,
                    method=method,
                    params={**session_params, "sessionId": resume_session_id},
                )
            elif method == "initialize" or error is not None:
                request_id, method = 3, "session/new"
                host_meta = antigravity_host_meta(init_result)
                new_params = (
                    {**session_params, "_meta": host_meta} if host_meta else session_params
                )
                await send(id=request_id, method=method, params=new_params)
            else:
                result = _object(message.get("result"))
                config_options = result.get("configOptions", config_options)
                change = None
                if method in ("session/load", "session/new"):
                    if record_models:
                        record_models(result)
                    session_id = result.get("sessionId")
                    if not session_id and method == "session/load":
                        session_id = resume_session_id
                    if not isinstance(session_id, str) or not session_id:
                        raise InvalidReferenceError(f"ACP {method} did not return a session ID.")
                    yield NormalizedStreamEvent(kind="session", session_id=session_id)
                    pending_mode = mode_change(result, permission_mode)
                    change = model_change(result, model, reasoning_effort)
                # Switching models can replace the entire set of effort choices.
                if not change:
                    change = effort_change(config_options, reasoning_effort)
                    reasoning_effort = None
                if not change and pending_mode:
                    change, pending_mode = pending_mode, None
                request_id += 1
                if change:
                    method, params = change
                    await send(
                        id=request_id, method=method, params={"sessionId": session_id, **params}
                    )
                    continue
                deadline = None
                yield NormalizedStreamEvent(kind="phase", text="starting_turn")
                method = "session/prompt"
                await send(
                    id=request_id,
                    method=method,
                    params={
                        "sessionId": session_id,
                        "prompt": acp_prompt_blocks(prompt, list(attachments)),
                    },
                )
                yield NormalizedStreamEvent(kind="phase", text="waiting_first_token")
        raise InvalidReferenceError(f"ACP process closed stdout before replying to {method}.")
    except _SessionCancelled:
        if auth_failure and auth_failure.done():
            raise InvalidReferenceError(auth_failure.result()) from None
    except TimeoutError:
        raise InvalidReferenceError(f"ACP {method} timed out") from None
    except asyncio.CancelledError:
        cancel_event.set()
        raise
    finally:
        cancelled.cancel()
        await asyncio.gather(cancelled, return_exceptions=True)
        if cancel_event.is_set() and session_id:
            with suppress(TimeoutError, BrokenPipeError, ConnectionResetError):
                async with asyncio.timeout(0.3):
                    await _write(writer, method="session/cancel", params={"sessionId": session_id})
                    await process.wait()
