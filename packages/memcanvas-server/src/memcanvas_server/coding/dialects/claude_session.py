"""One Claude print-mode turn over the bidirectional SDK control protocol."""

from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import suppress

from ..attachments import claude_user_content
from ..context_usage import (
    claude_context_tokens,
    claude_window_from_result,
    claude_window_hint,
    nonneg_int,
)
from ..events import NormalizedStreamEvent, _conversation_frame, _object


class UnsupportedControl(Exception):
    """Raised only before delivering any user input to the process."""


class ClaudeSession:
    def __init__(self, interactions, location, record_models):
        self.interactions = interactions
        self.active = interactions.active
        self.location = location
        self.record_models = record_models
        self.turn_id = ""
        self.thread_id = ""
        self.model = ""
        self.init_model = ""
        self.response_model = ""
        self.resolved_effort = self.reasoning_effort = None
        self.ready = False
        self.accepted = []
        self.pending = {}
        self.usage = {}
        self.context = {}
        self.streamed = set()
        self.seen = set()
        self.allow_steer = not (interactions.follow_up or self.active.coordinated)
        self.fallback = None

    @staticmethod
    def supported_effort(value):
        return value if value in ("low", "medium", "high", "xhigh", "max") else None

    @staticmethod
    def command(argv, reasoning_effort=None, *, control=True):
        args = [
            *argv,
            "--input-format",
            "stream-json",
            "--include-partial-messages",
            "--permission-prompt-tool",
            "stdio",
        ] if control else list(argv)
        if ClaudeSession.supported_effort(reasoning_effort):
            args.extend(["--effort", reasoning_effort])
        return args

    def snapshot(self):
        return dict(
            turn_id=self.turn_id,
            model=self.model,
            reasoning_effort=self.reasoning_effort,
            can_steer=self.allow_steer,
            permission_mode=self.permission,
            execution_location=self.location,
            accepted_inputs=list(self.accepted),
        )

    async def send(self, **frame):
        self.writer.write((json.dumps(frame, ensure_ascii=False) + "\n").encode())
        await asyncio.wait_for(self.writer.drain(), 5)

    async def user(self, text, attachments=()):
        await self.send(
            type="user",
            message={"role": "user", "content": claude_user_content(text, list(attachments))},
            parent_tool_use_id=None,
            session_id=self.thread_id,
        )

    async def steer(self, text):
        if (
            not self.ready
            or not self.allow_steer
            or self.active.cancel_event.is_set()
            or self.pending
        ):
            raise ValueError("Claude turn is not ready for input")
        try:
            await self.user(text)
        except (OSError, TimeoutError) as exc:
            raise ValueError("Claude input channel closed") from exc
        self.accepted.append(text)
        self.interactions.publish("coding.input_accepted", turn_id=self.turn_id, text=text)

    async def interrupt(self):
        await self.send(
            type="control_request", request_id=uuid.uuid4().hex, request={"subtype": "interrupt"}
        )

    async def _initialize(self, reader):
        # No prompt until the CLI acknowledges initialize. Retrying after a
        # user frame could duplicate a paid request or a filesystem mutation.
        rid = uuid.uuid4().hex
        try:
            async with asyncio.timeout(6):
                await self.send(
                    type="control_request",
                    request_id=rid,
                    request={"subtype": "initialize", "hooks": {}},
                )
                while line := await reader.readline():
                    msg = _object(json.loads(line))
                    if msg.get("type") == "system":
                        if msg.get("subtype") == "init":
                            self.thread_id = msg.get("session_id") or self.thread_id
                            self._usage(msg)
                            self.record_models(msg)
                        continue
                    if msg.get("type") == "keep_alive":
                        continue
                    response = _object(msg.get("response"))
                    if (
                        msg.get("type") == "control_response"
                        and response.get("request_id") == rid
                        and response.get("subtype") == "success"
                    ):
                        self.record_models(_object(response.get("response")))
                        return
                    break
        except (OSError, ValueError, TimeoutError) as exc:
            raise UnsupportedControl from exc
        raise UnsupportedControl

    async def _decision(self, rid, req):
        name, args = req.get("tool_name"), _object(req.get("input"))
        call_id = req.get("tool_use_id") or rid
        deny = {"behavior": "deny", "message": "Permission declined"}
        if req.get("subtype") != "can_use_tool" or not name:
            return deny
        if name == "AskUserQuestion":
            questions = args.get("questions")
            if not isinstance(questions, list) or not questions:
                return deny
            rows = []
            for q in questions:
                if not _object(q).get("question") or q.get("isSecret"):
                    return deny
                rows.append(
                    dict(
                        question=q["question"],
                        header=q.get("header", ""),
                        options=q.get("options") or [],
                        multi_select=bool(q.get("multiSelect")),
                    )
                )
            answers = await self.interactions.question(call_id, rows)
            if not answers:
                return deny
            args = {**args, "answers": answers}
        elif self.permission == "read-only":
            return deny
        # In acceptEdits mode the CLI already handles safe edits. Any remaining
        # prompt (e.g. Bash) must not silently become skip-permissions.
        else:
            decision = await self.interactions.approval_decision(
                call_id, name, args, decline_feedback=True
            )
            if not decision.approved:
                if decision.reason:
                    deny["message"] = f"The user denied this action and said:\n{decision.reason}"
                return deny
        return {"behavior": "allow", "updatedInput": args}

    async def _respond(self, rid, req):
        if req.get("subtype") != "can_use_tool":
            response = dict(subtype="error", request_id=rid, error="Unsupported control request")
        else:
            response = dict(
                subtype="success", request_id=rid, response=await self._decision(rid, req)
            )
        if not self.active.cancel_event.is_set():
            await self.send(type="control_response", response=response)

    def _usage(self, frame):
        effort = frame.get("effort") or frame.get("reasoning_effort")
        if isinstance(effort, str) and effort:
            self.resolved_effort = self.reasoning_effort = effort
        if frame.get("parent_tool_use_id") is not None:
            return None
        kind = frame.get("type")
        subtype = frame.get("subtype")
        if (kind == "system" and subtype == "compact_boundary") or kind == "conversation_reset":
            self.context.pop("context_tokens", None)
            return None
        message = _object(frame.get("message"))
        model = frame.get("model") or message.get("model")
        if isinstance(model, str) and model.strip():
            self.model = model
            if kind == "system" and subtype == "init":
                self.init_model = model
                if hint := claude_window_hint(model):
                    self.context.setdefault("context_window", hint)
            elif kind in ("assistant", "message_start"):
                self.response_model = model
        usage = _object(frame.get("usage") or message.get("usage"))
        if window := claude_window_from_result(
            frame, self.init_model or self.model, self.response_model
        ):
            self.context["context_window"] = window
        counts = {
            k: v
            for k in (
                "input_tokens",
                "output_tokens",
                "cache_read_input_tokens",
                "cache_creation_input_tokens",
            )
            if (v := nonneg_int(usage.get(k))) is not None
        }
        if counts:
            self.usage.update(counts)
            # Result aggregates across tool calls; prefer the newest root assistant occupancy.
            if (kind != "result" or "context_tokens" not in self.context) and (
                tokens := claude_context_tokens(usage)
            ):
                self.context["context_tokens"] = tokens
        if counts or ("context_tokens" in self.context and "context_window" in self.context):
            return NormalizedStreamEvent(
                kind="context_usage",
                context_tokens=self.context.get("context_tokens"),
                context_window=self.context.get("context_window"),
                usage=counts,
            )
        return None

    def _events(self, frame):
        kind = frame.get("type")
        if event := self._usage(frame):
            yield event
        if kind == "system" and frame.get("subtype") == "init":
            self.record_models(frame)
        if session := frame.get("session_id"):
            if isinstance(session, str) and session != self.thread_id:
                self.thread_id = session
                if kind not in ("system", "result"):
                    yield NormalizedStreamEvent(kind="session", session_id=session)
        if not self.ready and kind in ("system", "assistant", "stream_event", "control_request"):
            self.turn_id = uuid.uuid4().hex
            self.ready = True
            self.interactions.publish("coding.turn_ready", **self.snapshot())
        if kind == "stream_event":
            event = _object(frame.get("event"))
            if event.get("type") == "message_start":
                self.streamed.clear()
                if usage_event := self._usage(event):
                    yield usage_event
        if kind == "control_request":
            rid = frame["request_id"]
            if rid not in self.seen:
                self.seen.add(rid)
                self.pending[rid] = asyncio.create_task(
                    self._respond(rid, _object(frame.get("request")))
                )
        elif kind == "control_cancel_request":
            if task := self.pending.pop(frame.get("request_id"), None):
                task.cancel()
        for item in _conversation_frame(frame):
            if kind == "stream_event" and item.text and item.kind in ("delta", "reasoning"):
                self.streamed.add(item.kind)
            if kind == "assistant" and item.kind in self.streamed:
                continue
            if kind == "user" and item.kind != "tool_completed":
                continue
            yield item
        if kind == "assistant":
            self.streamed.clear()

    async def events(self, process, prompt, permission, model, resume, attachments=()):
        self.permission, self.model, self.thread_id = permission, model or "", resume or ""
        self.writer, reader = process.stdin, process.stdout
        stop = asyncio.create_task(self.active.cancel_event.wait())
        self.interactions.publish("coding.phase", phase="initializing")
        read = asyncio.create_task(self._initialize(reader))
        try:
            await asyncio.wait([stop, read], return_when=asyncio.FIRST_COMPLETED)
            if stop.done():
                return
            read.result()
            self.interactions.publish(
                "coding.phase", phase="resuming_thread" if resume else "starting_turn"
            )
            await self.user(prompt, attachments)
            self.interactions.publish("coding.phase", phase="waiting_first_token")
            if self.thread_id:
                yield NormalizedStreamEvent(kind="session", session_id=self.thread_id)
            read = asyncio.create_task(reader.readline())
            while True:
                done, _ = await asyncio.wait(
                    [read, stop, *self.pending.values()], return_when=asyncio.FIRST_COMPLETED
                )
                if stop in done:
                    return
                for rid, task in list(self.pending.items()):
                    if task in done:
                        del self.pending[rid]
                        task.result()
                if read not in done:
                    continue
                if not (line := read.result()):
                    raise RuntimeError("Claude closed stdout before result")
                frame = _object(json.loads(line))
                for event in self._events(frame):
                    yield event
                if frame.get("type") == "result":
                    return
                read = asyncio.create_task(reader.readline())
        except asyncio.CancelledError:
            self.active.cancel_event.set()
            raise
        finally:
            self.ready = False
            tasks = [stop, read, *self.pending.values()]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.pending.clear()
            if self.active.cancel_event.is_set():
                with suppress(OSError, TimeoutError):
                    async with asyncio.timeout(0.3):
                        await self.interrupt()
                        await process.wait()
