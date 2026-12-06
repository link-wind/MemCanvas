"""Async agent run lifecycle manager supporting SSE streaming, cancellation, and HITL gates."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from memcanvas.backends import MemCanvasBackend
from memcanvas.runtime import (
    INTERACTIVE_SYSTEM_PROMPT,
    AgentEvent,
    AsyncAgentRuntime,
    ComposableBackend,
    HITLDecision,
    LLMProvider,
    TaskState,
    ToolCall,
    build_epistemic_canvas_tools,
    get_skill,
)
from memcanvas.storage.run_repo import AgentRunRecord, AgentSpanRecord

from memcanvas_server.toolsets import build_desktop_acquisition_tools

if TYPE_CHECKING:
    from memcanvas_server.state import ServerState


@dataclass
class ActiveRun:
    run_id: str
    canvas_id: str
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    pending_approvals: dict[str, asyncio.Future[HITLDecision]] = field(default_factory=dict)
    pending_approval_meta: dict[str, dict[str, Any]] = field(default_factory=dict)
    subscribers: set[asyncio.Queue[AgentEvent | None]] = field(default_factory=set)
    event_log: list[AgentEvent] = field(default_factory=list)
    done: bool = False
    task: asyncio.Task[None] | None = None


class RunManager:
    """Coordinates live async Agent runs, SSE fan-out, cancellation, and HITL approvals."""

    def __init__(self, state: ServerState) -> None:
        self._state = state
        self._active: dict[str, ActiveRun] = {}

    def start_run(
        self,
        *,
        canvas_id: str,
        actor_id: str,
        prompt: str,
        model: str,
        provider_name: str = "magpie",
        reasoning_effort: str | None = None,
        working_budget: int = 800,
        max_steps: int = 6,
        query: str | None = None,
        permission_mode: str = "auto",
        require_approval_for: list[str] | None = None,
        skill_id: str | None = None,
        json_mode: bool = False,
        provider_override: LLMProvider | None = None,
    ) -> str:
        ws = self._state.workspace
        ws.store.get_canvas(canvas_id)
        ws.scope.grant(actor_id, canvas_id, "admin")
        for cvs in ws.store.list_canvases():
            if not ws.scope.has_role(actor_id, cvs.id, "read"):
                ws.scope.grant(actor_id, cvs.id, "read")

        run_id = f"run_{uuid.uuid4().hex[:12]}"
        created_at = datetime.now(UTC).isoformat()
        ws.runs.create_run(
            AgentRunRecord(
                id=run_id,
                canvas_id=canvas_id,
                actor_id=actor_id,
                model=model,
                prompt=prompt,
                status="running",
                config={
                    "provider": provider_name,
                    "working_budget": working_budget,
                    "max_steps": max_steps,
                    "permission_mode": permission_mode,
                    "require_approval_for": list(require_approval_for or []),
                    "skill_id": skill_id,
                    "json_mode": json_mode,
                },
                created_at=created_at,
            )
        )

        active = ActiveRun(run_id=run_id, canvas_id=canvas_id)
        self._active[run_id] = active

        async def _runner() -> None:
            try:
                if provider_override is not None:
                    llm_client = provider_override
                    input_cost = output_cost = cache_cost = 0.0
                else:
                    llm_client, profile = self._state.gateway.resolve(
                        model,
                        provider_name=provider_name,
                        reasoning_effort=reasoning_effort,
                    )
                    input_cost = profile.pricing.input_per_1m
                    output_cost = profile.pricing.output_per_1m
                    cache_cost = profile.pricing.cache_read_per_1m

                base_backend = MemCanvasBackend(ws)
                backend = ComposableBackend(
                    base_backend,
                    extra_tools=[
                        *build_epistemic_canvas_tools(ws),
                        *build_desktop_acquisition_tools(self._state),
                    ],
                    read_only=(permission_mode == "read-only"),
                )
                effective_approval_tools: set[str] = set(require_approval_for or [])
                if permission_mode == "ask":
                    effective_approval_tools |= set(backend.mutating_tool_names())
                effective_system_prompt = INTERACTIVE_SYSTEM_PROMPT
                if skill_id:
                    skill = get_skill(skill_id, workspace_dir=self._state.workspace_dir)
                    if skill is not None:
                        effective_system_prompt = (
                            f"{INTERACTIVE_SYSTEM_PROMPT}\n\n{skill.prompt_guidance}"
                        )
                runtime = AsyncAgentRuntime(
                    backend,
                    llm_client,
                    system_prompt=effective_system_prompt,
                    input_cost_per_1m=input_cost,
                    output_cost_per_1m=output_cost,
                    cache_read_cost_per_1m=cache_cost,
                )

                async def _approval_handler(approval_id: str, call: ToolCall) -> HITLDecision:
                    loop = asyncio.get_running_loop()
                    fut: asyncio.Future[HITLDecision] = loop.create_future()
                    active.pending_approvals[approval_id] = fut
                    active.pending_approval_meta[approval_id] = {
                        "approval_id": approval_id,
                        "call_id": call.id,
                        "name": call.name,
                        "args": call.arguments,
                    }
                    try:
                        return await fut
                    finally:
                        active.pending_approvals.pop(approval_id, None)
                        active.pending_approval_meta.pop(approval_id, None)

                def _record_span(span_dict: dict[str, Any]) -> None:
                    ws.runs.record_span(AgentSpanRecord.model_validate(span_dict))

                async for event in runtime.run_task_stream(
                    run_id=run_id,
                    agent_id=actor_id,
                    task_state=TaskState(
                        task_id=run_id,
                        canvas_id=canvas_id,
                        query=query or prompt,
                    ),
                    task_prompt=prompt,
                    working_budget=working_budget,
                    max_steps=max_steps,
                    cancel_event=active.cancel_event,
                    require_approval_for=effective_approval_tools,
                    approval_handler=_approval_handler,
                    on_span=_record_span,
                    json_mode=json_mode,
                ):
                    self._dispatch(active, event)

                    if event.event_type in {"run.completed", "run.cancelled"}:
                        res = event.payload.get("result", {})
                        ws.runs.update_run(
                            run_id,
                            status="cancelled"
                            if event.event_type == "run.cancelled"
                            else "completed",
                            final_answer=str(res.get("final_answer", "")),
                            steps_taken=int(res.get("steps_taken", 0)),
                            terminated_reason=str(res.get("terminated_reason", "")),
                            cost=dict(res.get("cost") or {}),
                            traces=list(res.get("traces") or []),
                        )
                    elif event.event_type == "run.failed":
                        ws.runs.update_run(
                            run_id,
                            status="failed",
                            terminated_reason=str(event.payload.get("error", "failed")),
                        )
            except Exception as exc:
                fail_ev = AgentEvent(
                    run_id=run_id,
                    event_type="run.failed",
                    payload={"error": str(exc)},
                )
                self._dispatch(active, fail_ev)
                ws.runs.update_run(
                    run_id,
                    status="failed",
                    terminated_reason=str(exc),
                )
            finally:
                active.done = True
                for q in list(active.subscribers):
                    q.put_nowait(None)

        active.task = asyncio.create_task(_runner(), name=f"memcanvas-agent-{run_id}")
        return run_id

    def _dispatch(self, active: ActiveRun, event: AgentEvent) -> None:
        active.event_log.append(event)
        for q in list(active.subscribers):
            q.put_nowait(event)
        # Mirror high-level agent lifecycle events onto the shared WebSocket hub.
        if event.event_type != "llm.delta":
            self._state.hub.publish_raw(
                {
                    "event_type": f"agent.{event.event_type}",
                    "canvas_id": active.canvas_id,
                    "payload": {"run_id": event.run_id, "step": event.step, **event.payload},
                }
            )

    async def subscribe(self, run_id: str) -> AsyncIterator[AgentEvent]:
        active = self._active.get(run_id)
        if active is None:
            return
        queue: asyncio.Queue[AgentEvent | None] = asyncio.Queue()
        # Replay events already emitted before subscriber attached.
        for past in list(active.event_log):
            yield past
        if active.done:
            return
        active.subscribers.add(queue)
        try:
            while True:
                ev = await queue.get()
                if ev is None:
                    break
                yield ev
        finally:
            active.subscribers.discard(queue)

    def cancel_run(self, run_id: str) -> bool:
        active = self._active.get(run_id)
        if active is None or active.done:
            return False
        active.cancel_event.set()
        for fut in list(active.pending_approvals.values()):
            if not fut.done():
                fut.cancel()
        return True

    def resolve_approval(
        self,
        run_id: str,
        approval_id: str,
        *,
        approved: bool,
        reason: str = "",
    ) -> bool:
        active = self._active.get(run_id)
        if active is None:
            return False
        fut = active.pending_approvals.get(approval_id)
        if fut is None or fut.done():
            return False
        fut.set_result(HITLDecision(approval_id=approval_id, approved=approved, reason=reason))
        return True

    def pending_approvals(self, run_id: str) -> list[dict[str, Any]]:
        active = self._active.get(run_id)
        if active is None:
            return []
        return list(active.pending_approval_meta.values())
