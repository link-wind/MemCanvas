"""Per-run approval and question bridge for interactive stdio drivers."""

from __future__ import annotations

import asyncio
import uuid
from typing import TYPE_CHECKING

from memcanvas.runtime import AgentEvent, HITLDecision

if TYPE_CHECKING:
    from ..runtime.session_runtime import ActiveRun


class Interactions:
    def __init__(self, active: ActiveRun, emit, *, follow_up=False):
        self.active = active
        self.emit = emit
        self.follow_up = follow_up

    def publish(self, event_type, **payload):
        self.emit(
            AgentEvent(run_id=self.active.run_id, step=1, event_type=event_type, payload=payload)
        )

    async def approval(self, call_id, name, args):
        return (await self.approval_decision(call_id, name, args)).approved

    async def approval_decision(
        self, call_id, name, args, *, decline_feedback: bool = False
    ) -> HITLDecision:
        if not self.active.capabilities.approvals:
            return HITLDecision(approval_id=call_id, approved=False)
        return await self._request(
            "approval", call_id, name=name, args=args, decline_feedback=decline_feedback
        )

    async def question(self, call_id, questions):
        if self.follow_up or not self.active.capabilities.questions:
            return None
        result = await self._request("question", call_id, questions=questions)
        if result.skipped:
            return None
        answers = {}
        for row in result.answers:
            selected = list(row.get("selected", []))
            if other := row.get("other_text"):
                selected.append(other)
            answers[row["question"]] = ", ".join(selected)
        if answers and result.attachment_context:
            answers[next(iter(answers))] += "\n\n" + result.attachment_context
        return answers

    async def _request(self, kind, call_id, **data):
        active = self.active
        key = kind + "_" + uuid.uuid4().hex
        meta = {f"{kind}_id": key, "call_id": call_id, **data}
        if kind == "approval":
            pending, metadata = active.pending_approvals, active.pending_approval_meta
        else:
            pending, metadata = active.pending_questions, active.pending_question_meta
        pending[key] = future = asyncio.get_running_loop().create_future()
        metadata[key] = meta
        exited = asyncio.create_task(active.process.wait()) if active.process else None
        result = None
        try:
            self.publish(f"tool.{kind}_required", **meta)
            if exited:
                await asyncio.wait([future, exited], return_when=asyncio.FIRST_COMPLETED)
                if not future.done():
                    raise RuntimeError("CLI exited while waiting for a user decision")
            result = await future
            return result
        finally:
            future.cancel()
            if exited:
                exited.cancel()
                await asyncio.gather(exited, return_exceptions=True)
            pending.pop(key, None)
            metadata.pop(key, None)
            reason = result.reason if isinstance(result, HITLDecision) else ""
            self.publish(
                "tool.interaction_resolved",
                interaction_id=key,
                **({"reason": reason} if reason else {}),
            )
