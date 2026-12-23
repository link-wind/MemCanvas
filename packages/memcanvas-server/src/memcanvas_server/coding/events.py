from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import suppress
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from .driver import AgentDriver


class NormalizedStreamEvent(BaseModel):
    kind: Literal[
        "delta", "reasoning", "tool_called", "tool_completed", "session", "error", "context_usage",
        "phase",
    ]
    text: str = ""
    tool_name: str = ""
    call_id: str = ""
    args: dict[str, Any] = Field(default_factory=dict)
    output: str = ""
    ok: bool = True
    session_id: str | None = None
    final: bool = False
    context_tokens: int | None = None
    context_window: int | None = None
    usage: dict[str, int] = Field(default_factory=dict)


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(
        isinstance(item, dict) and isinstance(item.get("text"), str) for item in value
    ):
        return "\n".join(item["text"] for item in value)
    return json.dumps(value, ensure_ascii=False) if value is not None else ""


def _session(value: Any) -> list[NormalizedStreamEvent]:
    if isinstance(value, str) and value:
        return [NormalizedStreamEvent(kind="session", session_id=value)]
    return []


def _message_blocks(blocks: Any) -> list[NormalizedStreamEvent]:
    if isinstance(blocks, str):
        return [NormalizedStreamEvent(kind="delta", text=blocks)]
    events: list[NormalizedStreamEvent] = []
    for value in blocks if isinstance(blocks, list) else [blocks]:
        block = _object(value)
        match block.get("type") or block.get("kind"):
            case "text" | "text_delta" | "delta":
                events.append(NormalizedStreamEvent(kind="delta", text=_text(block.get("text"))))
            case "thinking" | "thought" | "reasoning" | "thinking_delta":
                events.append(
                    NormalizedStreamEvent(
                        kind="reasoning",
                        text=_text(
                            block.get("thinking") or block.get("thought") or block.get("text")
                        ),
                    )
                )
            case "tool_use" | "tool_called" | "tool_result" | "tool_completed" as kind:
                called = kind in {"tool_use", "tool_called"}
                events.append(
                    NormalizedStreamEvent(
                        kind="tool_called" if called else "tool_completed",
                        call_id=_text(
                            block.get("tool_use_id") or block.get("call_id") or block.get("id")
                        ),
                        tool_name=_text(block.get("name") or block.get("tool_name")),
                        args=_object(block.get("input") or block.get("args")),
                        output=_text(block.get("output", block.get("content"))),
                        ok=not block.get("is_error") and block.get("ok", True) is not False,
                    )
                )
    return events


def _error(value: Any, *, final: bool = False) -> NormalizedStreamEvent:
    message = _object(value).get("message") or value
    return NormalizedStreamEvent(kind="error", ok=False, text=_text(message), final=final)


def _conversation_frame(frame: dict[str, Any]) -> list[NormalizedStreamEvent]:
    kind = frame.get("type") or frame.get("event") or frame.get("kind")
    match kind:
        case "system" | "init" | "session" | "session.started":
            events = _session(frame.get("session_id") or frame.get("conversation_id"))
            if frame.get("subtype") == "api_retry":
                attempt = frame.get("attempt")
                max_retries = frame.get("max_retries")
                status = frame.get("error_status") or frame.get("error") or "retry"
                label = (
                    f"API retry {attempt}/{max_retries}"
                    if attempt is not None and max_retries is not None
                    else "API retry"
                )
                events.append(NormalizedStreamEvent(kind="reasoning", text=f"{label} ({status})\n"))
            return events
        case "assistant" | "user" | "message":
            message = _object(frame.get("message"))
            return _message_blocks(message.get("content", frame.get("content", frame.get("text"))))
        case "stream_event":
            return _message_blocks(_object(frame.get("event")).get("delta"))
        case "result":
            result = _object(frame.get("result"))
            events = _session(result.get("conversation_id") or frame.get("session_id"))
            error = result.get("error") or frame.get("error")
            text = _text(
                result.get("response") if result else frame.get("result", frame.get("text"))
            )
            if result.get("status") == "ERROR" or frame.get("is_error") or error:
                message = error or frame.get("errors") or text or "CLI reported failure."
                events.append(_error(message, final=True))
            elif text:
                events.append(NormalizedStreamEvent(kind="delta", text=text, final=True))
            return events
        case "error" | "turn.failed":
            return [_error(frame.get("error") or frame.get("message"), final=kind == "turn.failed")]
        case _:
            return _message_blocks(frame)


async def _stream_json_output(
    process: asyncio.subprocess.Process,
    adapter: AgentDriver,
    cancel_event: asyncio.Event,
    auth_failure: asyncio.Future[str] | None = None,
) -> AsyncIterator[NormalizedStreamEvent]:
    assert process.stdout is not None
    cancel_task = asyncio.create_task(cancel_event.wait())
    stops = {cancel_task}
    if auth_failure is not None:
        stops.add(auth_failure)
    read_task = asyncio.create_task(process.stdout.readline())
    try:
        while not cancel_event.is_set():
            done, _ = await asyncio.wait({read_task, *stops}, return_when=asyncio.FIRST_COMPLETED)
            if stops.intersection(done):
                break
            line = read_task.result()
            if not line:
                # A child can close stdout while continuing to run.
                wait_task = asyncio.create_task(process.wait())
                try:
                    await asyncio.wait({wait_task, *stops}, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    wait_task.cancel()
                    await asyncio.gather(wait_task, return_exceptions=True)
                break
            text = line.decode("utf-8", errors="replace")
            if auth_failure is not None and not text.lstrip().startswith("{"):
                if reason := adapter.login_error(text):
                    auth_failure.set_result(reason)
                    break
            for item in adapter.parse_line(text):
                if item.kind == "error" and auth_failure is not None:
                    if reason := adapter.login_error(item.text):
                        auth_failure.set_result(reason)
                        return
                yield item
            read_task = asyncio.create_task(process.stdout.readline())
    finally:
        cancel_task.cancel()
        read_task.cancel()
        await asyncio.gather(read_task, cancel_task, return_exceptions=True)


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


async def _stderr_tail(reader: asyncio.StreamReader, login_error, auth_failure) -> str:
    tail = b""
    while chunk := await reader.read(4096):
        tail = (tail + chunk)[-16384:]
        if not auth_failure.done() and (reason := login_error(tail.decode(errors="replace"))):
            auth_failure.set_result(reason)
    if auth_failure.done():
        return auth_failure.result()
    return tail.decode("utf-8", errors="replace")[-4096:]


async def _discard_stdout(reader: asyncio.StreamReader) -> None:
    while await reader.read(65536):
        pass
