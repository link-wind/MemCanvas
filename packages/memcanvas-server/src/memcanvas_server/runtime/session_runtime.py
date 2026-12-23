"""Own live processes, replay buffers, checkout locks and pending interactions."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from memcanvas.runtime import (
    AgentEvent,
    HITLDecision,
    UserQuestionResponse,
)

from memcanvas_server.coding.checkout import (
    lock_follow_up,
    lock_repository,
)
from memcanvas_server.coding.codex_app_server import CodexAppServer
from memcanvas_server.coding.dialects.claude_session import ClaudeSession
from memcanvas_server.coding.driver import DriverCapabilities
from memcanvas_server.coding.reasoning import Reasoning


@dataclass
class ActiveRun:
    run_id: str
    canvas_id: str
    session_id: str
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    pending_approvals: dict[str, asyncio.Future[HITLDecision]] = field(default_factory=dict)
    pending_approval_meta: dict[str, dict[str, Any]] = field(default_factory=dict)
    pending_questions: dict[str, asyncio.Future[UserQuestionResponse]] = field(default_factory=dict)
    pending_question_meta: dict[str, dict[str, Any]] = field(default_factory=dict)
    subscribers: set[asyncio.Event] = field(default_factory=set)
    reasoning: Reasoning = field(default_factory=Reasoning)
    max_events: int = 1024
    event_log: list[tuple[int, AgentEvent]] = field(default_factory=list)
    next_seq: int = 0
    done: bool = False
    terminal_status: str = "failed"
    diff_baselines: dict[str, bytes] = field(default_factory=dict, repr=False)
    coordinated: bool = False
    coordination_task_id: str | None = None
    codex: CodexAppServer | None = None
    claude: ClaudeSession | None = None

    task: asyncio.Task[None] | None = None
    process: asyncio.subprocess.Process | None = field(default=None, repr=False)
    capabilities: DriverCapabilities = field(default_factory=DriverCapabilities)
    provider_instance_id: str | None = None

    @property
    def turn(self):
        return self.codex or self.claude

    def attach_process(self, process: asyncio.subprocess.Process) -> None:
        self.process = process


class SessionRuntime:
    """Loop-local state. No workspace, persistence or network transport dependency."""

    def __init__(self) -> None:
        self._active: dict[str, ActiveRun] = {}
        self._scratch: dict[Path, TemporaryDirectory] = {}

    @asynccontextmanager
    async def repository(self, active: ActiveRun, root: Path, *, direct: bool, follow_up: bool):
        async with AsyncExitStack() as locks:
            if direct:
                if follow_up:
                    await locks.enter_async_context(lock_follow_up(root, active.cancel_event))
                else:
                    locks.enter_context(lock_repository(root))
            yield

    def _close_question(self, run_id: str, question_id: str, **decision) -> None:
        """Hook for a coordination service that mirrors pending questions."""

    def _finish(self, active: ActiveRun) -> None:
        active.process = None
        active.done = True
        for wake in active.subscribers:
            wake.set()
        self._prune_completed_runs()

    def _prune_completed_runs(self, max_retained: int = 32) -> None:
        completed = [rid for rid, run in self._active.items() if run.done and not run.subscribers]
        if len(completed) <= max_retained:
            return
        for rid in completed[:-max_retained]:
            self._active.pop(rid, None)

    def _record_event(self, active: ActiveRun, event: AgentEvent) -> None:
        if event.event_type == "step.started":
            active.reasoning = Reasoning()
        elif event.event_type == "llm.delta" and (text := event.payload.get("reasoning")):
            active.reasoning.append(text)
        elif event.event_type in {"tool.called", "tool.completed"} or event.payload.get("content"):
            active.reasoning.finish()
        active.next_seq += 1
        entry = (active.next_seq, event)
        active.event_log.append(entry)
        if len(active.event_log) > active.max_events:
            # Prefer retaining lifecycle and tool milestones under token pressure.
            drop = next(
                (i for i, (_, ev) in enumerate(active.event_log) if ev.event_type == "llm.delta"), 0
            )
            active.event_log.pop(drop)
        for wake in active.subscribers:
            wake.set()

    async def subscribe_sse(
        self, run_id: str, *, after_seq: int = 0, heartbeat_seconds: float = 15.0
    ) -> AsyncIterator[tuple[int, AgentEvent] | None]:
        """A slow reader holds one bounded snapshot, never an unbounded queue."""
        active = self._active.get(run_id)
        if active is None:
            return
        wake = asyncio.Event()
        active.subscribers.add(wake)
        try:
            while True:
                wake.clear()
                done = active.done
                for seq, event in list(active.event_log):
                    if seq > after_seq:
                        after_seq = seq
                        yield seq, event
                if done:
                    break
                try:
                    await asyncio.wait_for(wake.wait(), timeout=heartbeat_seconds)
                except TimeoutError:
                    yield None
        finally:
            active.subscribers.discard(wake)
            if active.done:
                self._prune_completed_runs()

    async def subscribe(self, run_id: str) -> AsyncIterator[AgentEvent]:
        async for entry in self.subscribe_sse(run_id):
            if entry is not None:
                yield entry[1]

    def diff_baseline(self, run_id: str, path: str) -> bytes | None:
        active = self._active.get(run_id)
        return active.diff_baselines.get(path) if active else None

    def output_snapshot(self, run_id: str) -> dict[str, Any]:
        """Read retained deltas at the same event-loop turn as the replay cursor."""
        active = self._active.get(run_id)
        if not active or active.done:
            return {}
        chunks = []
        calls = {}
        for _, event in active.event_log:
            if event.event_type == "step.started":
                chunks.clear()
                calls.clear()
            elif event.event_type in {"tool.called", "tool.completed"}:
                data = event.payload
                running = event.event_type == "tool.called"
                calls[data.get("call_id")] = {
                    **data,
                    "ok": running or bool(data.get("ok")),
                    "status": "running" if running else "ok" if data.get("ok") else "error",
                    "token_cost": data.get("token_cost", 0),
                }
            elif event.event_type == "llm.delta":
                chunks.append(str(event.payload.get("content") or ""))
        return {
            "streaming_text": "".join(chunks),
            "streaming_reasoning": active.reasoning.text,
            "streaming_tools": list(calls.values()),
            "reasoning_duration_ms": active.reasoning.elapsed(),
            "reasoning_active": (
                active.reasoning.duration_ms is None and active.reasoning.started is not None
            ),
            "gap": len(active.event_log) < active.next_seq,
        }

    def event_seq(self, run_id: str) -> int:
        active = self._active.get(run_id)
        return active.next_seq if active and not active.done else 0

    def codex_turn(self, run_id: str) -> dict[str, Any] | None:
        active = self._active.get(run_id)
        if not active or active.done or not active.turn or not active.turn.ready:
            return None
        return active.turn.snapshot()

    def active_for_session(self, sid: str) -> ActiveRun | None:
        return next((r for r in self._active.values() if not r.done and r.session_id == sid), None)

    async def steer(self, run_id: str, session_id: str, turn_id: str, text: str):
        active = self._active.get(run_id)
        if not active or active.done or active.session_id != session_id:
            raise ValueError("No matching active session")
        turn = active.turn
        if (
            not active.capabilities.steering
            or not turn
            or not turn.ready
            or not turn.allow_steer
            or active.cancel_event.is_set()
        ):
            raise ValueError(
                "Live steering is unavailable for this turn. Queue the message instead."
            )
        if turn.turn_id != turn_id or not text.strip():
            raise ValueError("No matching active turn or empty input")
        await turn.steer(text.strip())

    steer_codex = steer  # Compatibility for callers using the original Codex API.

    def pending_questions(self, run_id: str) -> list[dict[str, Any]]:
        active = self._active.get(run_id)
        return list(active.pending_question_meta.values()) if active and not active.done else []

    def inbox(self) -> list[dict[str, Any]]:
        items = []
        for active in self._active.values():
            if active.done:
                continue
            for kind, pending in (
                ("approval", active.pending_approval_meta),
                ("question", active.pending_question_meta),
            ):
                for item in pending.values():
                    items.append(
                        {
                            **item,
                            "kind": kind,
                            "run_id": active.run_id,
                            "session_id": active.session_id,
                            "canvas_id": active.canvas_id,
                        }
                    )
        return items

    def cancel_all_runs(self, *, clear_finished: bool = False) -> int:
        cancelled = 0
        for rid, active in list(self._active.items()):
            if not active.done:
                if self.cancel_run(rid):
                    cancelled += 1
        if clear_finished:
            for rid, active in list(self._active.items()):
                if active.done or active.cancel_event.is_set():
                    self._active.pop(rid, None)
        return cancelled

    def is_run_active(self, run_id: str) -> bool:
        active = self._active.get(run_id)
        return active is not None and not active.done

    async def stop_coding_runs(self) -> None:
        tasks = []
        for active in list(self._active.values()):
            if not active.done and active.task is not None:
                self.cancel_run(active.run_id)
                tasks.append(active.task)
        await asyncio.gather(*tasks, return_exceptions=True)

    async def stop_workspace_runs(self) -> None:
        await self.stop_coding_runs()

    def cancel_run(self, run_id: str) -> bool:
        active = self._active.get(run_id)
        if active is None or active.done:
            return False
        if active.task is not None:
            active.task.get_loop().call_soon_threadsafe(active.cancel_event.set)
        else:
            active.cancel_event.set()
        for fut in list(active.pending_approvals.values()):
            if not fut.done():
                fut.cancel()
        for qfut in list(active.pending_questions.values()):
            if not qfut.done():
                qfut.cancel()
        return True

    def resolve_approval(
        self,
        run_id: str,
        approval_id: str,
        *,
        approved: bool,
        reason: str = "",
        approve_all_in_run: bool = False,
    ) -> bool:
        active = self._active.get(run_id)
        if active is None:
            return False
        fut = active.pending_approvals.get(approval_id)
        if fut is None or fut.done():
            return False
        if active.capabilities.approvals and (approve_all_in_run or active.cancel_event.is_set()):
            return False
        active.pending_approval_meta.pop(approval_id, None)
        fut.set_result(
            HITLDecision(
                approval_id=approval_id,
                approved=approved,
                reason=reason,
                approve_all_in_run=approve_all_in_run,
            )
        )
        return True

    def pending_approvals(self, run_id: str) -> list[dict[str, Any]]:
        active = self._active.get(run_id)
        if active is None or active.done:
            return []
        return list(active.pending_approval_meta.values())

    def resolve_question(
        self,
        run_id: str,
        question_id: str,
        *,
        answers: list[dict[str, Any]],
        skipped: bool = False,
        attachment_context: str = "",
    ) -> bool:
        active = self._active.get(run_id)
        if active is None:
            return False
        fut = active.pending_questions.get(question_id)
        if fut is None or fut.done():
            return False
        if active.turn:
            if active.cancel_event.is_set():
                return False
            questions = active.pending_question_meta[question_id]["questions"]
            if not skipped and (
                len(answers) != len(questions)
                or any(
                    row.get("question") != q["question"]
                    or not isinstance(row.get("other_text", ""), (str, type(None)))
                    or not isinstance(row.get("selected", []), list)
                    or not all(isinstance(v, str) for v in row.get("selected", []))
                    for row, q in zip(answers, questions, strict=True)
                )
            ):
                return False
        meta = active.pending_question_meta.get(question_id, {})
        if meta.get("decision_id"):
            self._close_question(run_id, question_id, answers=answers, skipped=skipped)
        active.pending_question_meta.pop(question_id, None)
        fut.set_result(
            UserQuestionResponse(
                question_id=question_id,
                attachment_context=attachment_context,
                answers=answers,
                skipped=skipped,
            )
        )
        return True
