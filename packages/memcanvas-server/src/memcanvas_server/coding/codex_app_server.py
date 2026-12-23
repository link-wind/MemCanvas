"""One Codex app-server process per live turn. A checkout-scoped thread survives it."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any

from memcanvas.runtime import AgentEvent

from .adapters import NormalizedStreamEvent, PermissionMode
from .context_handoff import inject
from .context_usage import codex_context_usage
from .dialects.codex_interactions import Pending, handle_request, remove, reply
from .dialects.codex_policy import AUTO, start_thread, start_turn
from .host_mcp_wire import CodexRpcError

if TYPE_CHECKING:
    from memcanvas_server.run_manager import ActiveRun

Frame = dict[str, Any]
_TOOLS = {"commandExecution", "fileChange", "mcpToolCall", "webSearch", "collabAgentToolCall"}


class CodexAppServer:
    def __init__(
        self,
        active: ActiveRun,
        emit: Callable[[AgentEvent], None],
        *,
        allow_steer: bool,
        location: str,
        allow_questions: bool = True,
    ):
        self.active = active
        self.emit = emit
        self.allow_steer = allow_steer
        self.allow_questions = allow_questions
        self.location = location
        self.permission: PermissionMode = "read-only"
        self.thread_id = ""
        self.turn_id = ""
        self.pending: dict[int | str, Pending] = {}
        self.seen: set[int | str] = set()
        self.items: dict[str, Frame] = {}
        self.streamed: dict[str, list[str]] = {}
        self.closed_items: set[str] = set()
        self.reader: asyncio.StreamReader
        self.writer: asyncio.StreamWriter
        self.stop: asyncio.Task[bool]
        self.steering: dict[str, tuple[str, asyncio.Future]] = {}
        self.accepted: list[str] = []
        self.handoff = None
        self.ready = False
        self.model = ""
        self.requested_effort = self.resolved_effort = self.reasoning_effort = None

    def snapshot(self) -> Frame:
        return dict(
            turn_id=self.turn_id,
            model=self.model,
            reasoning_effort=self.reasoning_effort,
            requested_effort=self.requested_effort, resolved_effort=self.resolved_effort,
            can_steer=self.allow_steer,
            permission_mode=self.permission,
            execution_location=self.location,
            accepted_inputs=list(self.accepted),
        )

    def publish(self, event_type, **payload):
        self.emit(
            AgentEvent(run_id=self.active.run_id, step=1, event_type=event_type, payload=payload)
        )

    async def send(self, **frame):
        self.writer.write((json.dumps(frame, ensure_ascii=False) + "\n").encode())
        await asyncio.wait_for(self.writer.drain(), timeout=5)

    async def steer(self, text: str) -> None:
        if not self.ready or not self.allow_steer or self.active.cancel_event.is_set():
            raise ValueError("No matching active Codex turn")
        if self.pending or self.steering:
            raise ValueError("Resolve the pending Codex request first")
        key = uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self.steering[key] = (text, future)
        try:
            await self.send(
                id=key,
                method="turn/steer",
                params={
                    "threadId": self.thread_id,
                    "expectedTurnId": self.turn_id,
                    "input": [{"type": "text", "text": text}],
                },
            )
            if not await asyncio.wait_for(asyncio.shield(future), timeout=15):
                raise ValueError("Codex did not accept input for this turn")
        except (TimeoutError, OSError) as exc:
            raise ValueError(
                "Codex did not acknowledge input. Check the turn before retrying."
            ) from exc
        # The read loop retains unknown outcomes until reply or process teardown.

    def _steer_response(self, msg: Frame):
        entry = self.steering.pop(msg.get("id"), None)
        if not entry:
            return
        text, future = entry
        if msg.get("error") or (msg.get("result") or {}).get("turnId") != self.turn_id:
            future.set_result(False)
            return
        self.accepted.append(text)
        self.publish("coding.input_accepted", text=text, turn_id=self.turn_id)
        future.set_result(True)

    async def _read(self) -> Frame:
        read = asyncio.create_task(self.reader.readline())
        try:
            while True:
                done, _ = await asyncio.wait(
                    {read, self.stop, *(req.future for req in self.pending.values())},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if self.stop in done or self.active.cancel_event.is_set():
                    raise asyncio.CancelledError
                if read in done:
                    line = read.result()
                    if not line:
                        raise RuntimeError("Codex app-server disconnected before turn completion")
                    msg = json.loads(line)
                    if not isinstance(msg, dict):
                        raise ValueError("Invalid Codex JSON-RPC frame")
                    return msg
                for rid, req in list(self.pending.items()):
                    if req.future in done:
                        await reply(self, rid, req)
        finally:
            read.cancel()
            await asyncio.gather(read, return_exceptions=True)

    async def _rpc(self, number: int, method: str, params: Frame) -> Frame:
        async with asyncio.timeout(30):
            await self.send(id=number, method=method, params=params)
            while True:
                msg = await self._read()
                if "method" in msg:
                    if method == "turn/start":
                        self.early.append(msg)
                    elif "id" in msg:
                        await handle_request(self, msg, "read-only")
                    continue
                if msg.get("id") == number:
                    if "error" in msg:
                        raise CodexRpcError(
                            f"Codex {method}: {msg['error'].get('message', 'failed')} "
                            f"({msg['error'].get('code')})"
                        )
                    return msg["result"]

    async def _start(self, prompt, resume, permission, model, attachments=(), host_mcp=None):
        self.publish("coding.phase", phase="initializing")
        await self._rpc(
            1,
            "initialize",
            {
                "clientInfo": {"name": "memcanvas", "title": "MemCanvas", "version": "0.3.0"},
            },
        )
        await self.send(method="initialized", params={})
        read_only = permission == "read-only"
        policy = {"read-only": "never", "ask": "untrusted", "auto": AUTO}[permission]
        params = dict(
            cwd=str(self.cwd),
            approvalPolicy=policy,
            approvalsReviewer="user",
            sandbox="read-only" if read_only else "workspace-write",
            config={"features.default_mode_request_user_input": self.allow_questions},
        )
        if model:
            params["model"] = model
        if resume:
            self.publish("coding.phase", phase="resuming_thread")
            params.update(threadId=resume, excludeTurns=True)
        result = await start_thread(
            self._rpc, "thread/resume" if resume else "thread/start", params, host_mcp
        )
        thread = result["thread"]
        if not thread["id"] or (resume and thread["id"] != resume):
            raise ValueError("Codex returned a different thread")
        if Path(result["cwd"]).resolve() != self.cwd or (
            thread.get("cwd") and Path(thread["cwd"]).resolve() != self.cwd
        ):
            raise ValueError("Codex returned a different checkout")
        sandbox = result["sandbox"]
        accepted = [AUTO, "never"] if permission == "auto" else [policy]
        if (
            sandbox["type"] != ("readOnly" if read_only else "workspaceWrite")
            or result["approvalPolicy"] not in accepted
            or (permission == "ask" and result.get("approvalsReviewer") != "user")
            or sandbox.get("networkAccess")
            or sandbox.get("writableRoots")
        ):
            raise ValueError("Codex did not honor the requested sandbox or approval policy")
        self.thread_id = thread["id"]
        self.model = result["model"]
        if self.handoff and not resume:
            self.publish("coding.phase", phase="injecting_handoff")
            prompt = await inject(self, prompt, *self.handoff)
        self.publish("coding.phase", phase="starting_turn")
        turn = await start_turn(self, prompt, attachments, read_only)
        self.turn_id = turn["turn"]["id"]
        self.resolved_effort = (
            turn["turn"].get("reasoningEffort") or turn["turn"].get("effort")
            or turn.get("reasoningEffort") or turn.get("effort")
            or (result.get("reasoningEffort") if not self.requested_effort else None)
        )
        self.reasoning_effort = self.resolved_effort or self.requested_effort
        if not self.turn_id:
            raise ValueError("Missing Codex turn id")
        self.ready = True
        self.publish("coding.turn_ready", **self.snapshot())
        self.publish("coding.phase", phase="waiting_first_token")

    def _item(self, method: str, p: Frame) -> list[NormalizedStreamEvent]:
        item = p.get("item") or {}
        key = item.get("id") or p.get("itemId")
        if not key or key in self.closed_items:
            return []
        if method == "item/agentMessage/delta":
            text = p["delta"]
            self.streamed.setdefault(key, []).append(text)
            return [NormalizedStreamEvent(kind="delta", text=text)]
        if method == "item/reasoning/summaryTextDelta":
            return [NormalizedStreamEvent(kind="reasoning", text=p["delta"])]
        if method == "item/fileChange/patchUpdated" and key in self.items:
            self.items[key]["changes"] = p["changes"]
            return []
        if method not in ("item/started", "item/completed"):
            return []
        completed = method == "item/completed"
        if completed:
            self.closed_items.add(key)
            self.items.pop(key, None)
            # Completion can race a withdrawal while other items are still running.
            for rid, request in list(self.pending.items()):
                if request.item_id == key:
                    remove(self, rid)
        elif key in self.items:
            return []
        else:
            self.items[key] = item
        kind = item.get("type")
        if kind == "agentMessage" and completed:
            text = item.get("text") or ""
            issued = "".join(self.streamed.pop(key, []))
            if issued and text.startswith(issued):
                text = text[len(issued) :]
            return [NormalizedStreamEvent(kind="delta", text=text)] if text else []
        if kind not in _TOOLS:
            return []
        args = {
            k: item[k]
            for k in ("command", "cwd", "tool", "server", "arguments", "query")
            if item.get(k) is not None
        }
        if kind == "fileChange":
            args["paths"] = [c.get("path") for c in item.get("changes", [])]
        output = item.get("aggregatedOutput") or item.get("error") or item.get("result") or ""
        return [
            NormalizedStreamEvent(
                kind="tool_completed" if completed else "tool_called",
                call_id=key,
                tool_name="codex." + kind,
                args=args,
                output=str(output),
                ok=item.get("status") not in ("failed", "declined", "denied", "cancelled")
                and item.get("exitCode") in (0, None),
            )
        ]

    async def events(
        self,
        process,
        *,
        cwd: Path,
        prompt: str,
        resume: str | None,
        permission: PermissionMode,
        model: str | None,
        reasoning_effort: str | None = None,
        host_mcp=None,
        attachments: list[Any] = (),  # type: ignore[assignment]
    ) -> AsyncIterator[NormalizedStreamEvent]:
        self.reader, self.writer = process.stdout, process.stdin
        self.requested_effort = self.reasoning_effort = reasoning_effort
        self.resolved_effort = None
        self.permission = permission
        self.cwd = cwd.resolve()
        self.stop = asyncio.create_task(self.active.cancel_event.wait())
        self.early: list[Frame] = []
        try:
            await self._start(prompt, resume, permission, model, attachments, host_mcp)
            yield NormalizedStreamEvent(kind="session", session_id=self.thread_id)
            while True:
                msg = self.early.pop(0) if self.early else await self._read()
                if self.active.cancel_event.is_set():
                    raise asyncio.CancelledError
                method = msg.get("method")
                if not method:
                    self._steer_response(msg)
                    continue
                if "id" in msg:
                    await handle_request(self, msg, permission)
                    continue
                p = msg.get("params") or {}
                if p.get("threadId") != self.thread_id:
                    continue
                if method == "thread/tokenUsage/updated":
                    if event := codex_context_usage(p):
                        yield event
                    continue
                if method == "serverRequest/resolved":
                    remove(self, p["requestId"])
                    continue
                if method == "turn/completed" and p["turn"]["id"] == self.turn_id:
                    turn = p["turn"]
                    if effort := turn.get("reasoningEffort") or turn.get("effort"):
                        self.resolved_effort = self.reasoning_effort = effort
                    if turn["status"] == "interrupted":
                        self.active.cancel_event.set()
                    elif turn["status"] != "completed":
                        raise RuntimeError(
                            (turn.get("error") or {}).get("message") or "Codex turn failed"
                        )
                    return
                if p.get("turnId") == self.turn_id:
                    for event in self._item(method, p):
                        yield event
        except TimeoutError as exc:
            raise RuntimeError("Codex app-server handshake or turn start timed out") from exc
        except asyncio.CancelledError:
            if self.turn_id:
                with suppress(TimeoutError, OSError):
                    async with asyncio.timeout(1):
                        await self.send(
                            id=4,
                            method="turn/interrupt",
                            params={"threadId": self.thread_id, "turnId": self.turn_id},
                        )
                        while line := await self.reader.readline():
                            msg = json.loads(line)
                            if msg.get("id") == 4 or msg.get("method") == "turn/completed":
                                break
            raise
        finally:
            self.ready = False
            for rid in list(self.pending):
                remove(self, rid)
            for _, future in self.steering.values():
                if not future.done():
                    future.set_result(False)
            self.steering.clear()
            self.stop.cancel()
            await asyncio.gather(self.stop, return_exceptions=True)
