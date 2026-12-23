"""Translate normalized driver output into run events and spans."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from memcanvas.runtime import AgentEvent, AgentRunResult
from memcanvas.runtime.cost import CostSummary
from memcanvas.runtime.run_types import StepTrace
from memcanvas.storage.run_repo import AgentSpanRecord

from memcanvas_server.coding.adapters import (
    CodingAgentAdapter,
    NormalizedStreamEvent,
)
from memcanvas_server.coding.bot_offers import extract_bot_offer
from memcanvas_server.coding.checkout import ExecutionEnv
from memcanvas_server.coding.codex_app_server import CodexAppServer
from memcanvas_server.coding.packet import CodingTaskPacket
from memcanvas_server.coding.reasoning import Reasoning


class _Output:
    def __init__(self, run_id: str, on_span: Callable[[AgentSpanRecord], None]) -> None:
        self.run_id = run_id
        self.on_span = on_span
        self.reasoning = Reasoning()
        self.parts: list[str] = []
        self.final_answer: str | None = None
        self.session_id: str | None = None
        self.error: str = ""
        self.terminal_error = ""
        self.pending: dict[str, tuple[str, dict[str, Any], str, float]] = {}
        self.tools: list[dict[str, Any]] = []
        self.context: dict[str, int] = {}
        self.usage: dict[str, int] = {}
        self.model = ""

    def started(self, adapter, env, packet, transport, started_at, model=None, effort=None):
        self.requested_effort = effort
        self.model = model or ""
        run_id, context = self.run_id, packet.compiled_context
        yield AgentEvent(
            run_id=run_id,
            event_type="run.started",
            payload={
                "canvas_id": packet.canvas_id,
                "coding_agent": adapter.id,
                "model": model,
                "reasoning_effort": effort,
                "checkout_id": env.checkout_id,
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
        self.on_span(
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
                    "output": item.output,
                },
                error=error,
            )
        )
        return AgentEvent(run_id=self.run_id, event_type="tool.completed", step=1, payload=payload)

    def consume(self, item: NormalizedStreamEvent) -> list[AgentEvent]:
        if item.kind == "reasoning" and item.text:
            self.reasoning.append(item.text)
        elif item.kind in {"tool_called", "tool_completed", "error"} or (
            item.kind == "delta" and item.text
        ):
            self.reasoning.finish()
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
            if item.final and item.kind == "delta":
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
        elif item.kind == "context_usage":
            if item.usage:
                self.usage.update(item.usage)
            if item.context_tokens and item.context_window:
                prev = (self.context.get("context_tokens"), self.context.get("context_window"))
                nxt = (item.context_tokens, item.context_window)
                self.context["context_tokens"], self.context["context_window"] = nxt
                if nxt != prev:
                    return [
                        AgentEvent(
                            run_id=self.run_id,
                            event_type="coding.context_usage",
                            step=1,
                            payload={
                                "context_tokens": item.context_tokens,
                                "context_window": item.context_window,
                            },
                        )
                    ]
            return []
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

    def terminal_event(
        self,
        *,
        adapter: CodingAgentAdapter,
        actor_id: str,
        packet: CodingTaskPacket,
        env: ExecutionEnv,
        transport: str,
        codex: CodexAppServer | None,
        claude,
        diff: dict[str, Any],
        drift_report: dict | None,
        started_at: str,
        clock: float,
        cancelled: bool,
        error: str,
        exit_code: int | None,
        stderr_tail: str,
    ) -> AgentEvent:
        context = packet.compiled_context
        duration_ms = (time.monotonic() - clock) * 1000
        self.on_span(
            AgentSpanRecord(
                id=uuid.uuid4().hex,
                run_id=self.run_id,
                step=1,
                span_type="process",
                name=adapter.id,
                started_at=started_at,
                duration_ms=duration_ms,
                status="cancelled" if cancelled else "error" if error else "ok",
                attributes={
                    "workdir": str(env.workdir),
                    "exit_code": exit_code,
                    "external_session_id": self.session_id,
                },
                error=error or None,
            )
        )

        self.reasoning.finish()
        summary = {
            **diff,
            "reasoning_text": self.reasoning.text,
            "reasoning_duration_ms": self.reasoning.duration_ms,
            "requested_effort": self.requested_effort,
            "resolved_effort": None,
            "coding_agent": adapter.id,
            "transport": transport,
            "external_session_id": self.session_id,
            "exit_code": exit_code,
            "stderr_tail": stderr_tail,
            "injected_caveats": [item.model_dump(mode="json") for item in packet.caveats],
            "packet_budget": packet.budget.model_dump(),
            "checkout_id": env.checkout_id,
            "execution_location": "worktree" if env.checkout_id else "direct",
            "drift_report": None if env.checkout_id else drift_report,
        }
        if packet.ride_along:
            summary["ride_along"] = packet.ride_along
        if self.context:
            summary["packet_budget"].update(self.context)
        if codex is not None:
            summary.update(
                reasoning_effort=codex.reasoning_effort,
                resolved_effort=codex.resolved_effort,
                turn_id=codex.turn_id, resolved_model=codex.model, accepted_inputs=codex.accepted
            )
        usage = dict(self.usage)
        if claude is not None:
            if claude.fallback:
                summary.update(control_fallback=claude.fallback)
            else:
                usage.update(claude.usage)
                summary.update(
                    reasoning_effort=claude.reasoning_effort,
                    resolved_effort=claude.resolved_effort,
                    turn_id=claude.turn_id,
                    resolved_model=claude.model,
                    accepted_inputs=claude.accepted,
                )
                summary["packet_budget"].update(claude.context)
        if usage:
            summary["usage"] = usage
        if self.model:
            summary.setdefault("resolved_model", self.model)
        if env.checkout_id:
            summary["candidate_drift"] = drift_report
            summary["candidate_impact"] = (drift_report or {}).get("impact", {})
        answer = (self.final_answer or "".join(self.parts)).strip()
        if offer := extract_bot_offer(answer):
            summary["bot_offer"] = offer
        result = AgentRunResult(
            task_id=self.run_id,
            backend_name=adapter.id,
            agent_id=actor_id,
            final_answer=answer,
            steps_taken=1,
            terminated_reason="cancelled" if cancelled else error or "completed",
            cost=CostSummary(
                context_tokens=summary["packet_budget"].get(
                    "context_tokens", packet.budget.rendered_tokens
                ),
                prompt_tokens=usage.get("input_tokens", 0),
                completion_tokens=usage.get("output_tokens", 0),
                cache_hit_tokens=usage.get("cache_read_input_tokens", 0),
                tool_calls=len(self.tools),
                latency_ms=duration_ms,
            ),
            traces=[
                StepTrace(
                    step=1,
                    compiled_tokens=context.estimated_tokens,
                    expansion_hint_count=len(context.expansion_hints),
                    omitted_ref_count=len(context.omitted_refs),
                    tool_calls=self.tools,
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
        return AgentEvent(run_id=self.run_id, event_type=event_type, step=1, payload=payload)
