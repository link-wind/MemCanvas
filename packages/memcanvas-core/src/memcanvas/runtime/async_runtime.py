"""Async streaming AgentRuntime with concurrent tool scheduling, cancellation, and HITL."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from memcanvas.engine.composition import estimate_tokens
from memcanvas.runtime.agent_runtime import (
    _DEFAULT_SYSTEM_PROMPT,
    _EXPAND_TOOLS,
    _MAINTENANCE_TOOLS,
    _SEARCH_TOOLS,
    AgentRunResult,
    StepTrace,
    _extract_json_object,
)
from memcanvas.runtime.cost import CostTracker
from memcanvas.runtime.llm import ChatMessage, LLMProvider, LLMResponse, StreamChunk, ToolCall
from memcanvas.runtime.protocol import MemoryBackend, TaskState, ToolResult, ToolSpec

INTERACTIVE_SYSTEM_PROMPT = (
    "You are MemCanvas Copilot, an autonomous progressive project, architecture, and research "
    "memory agent.\n"
    "Adapt your tool use naturally to the user's intent across software engineering, scientific "
    "research, or hybrid projects:\n"
    "1. Ground conclusions and designs in explicit node citations ([node_id]), source_ref, or "
    "mounted attachments (UI mockups, figures, code_ref files, open-source repos, papers).\n"
    "2. Inspect caveats, contradictions, stale code drift warnings, and capsule expansion hints "
    "before recommending or modifying downstream work.\n"
    "3. When planning, researching, or progressively constructing a project on the canvas: first "
    "inspect `get_canvas_overview`, gather external references when needed (`search_github`, "
    "`fetch_webpage`, `search_corpus`, `search_arxiv`, `ingest_arxiv`), then persist structured "
    "nodes (`module`, `artifact`, `reference`, `decision`, `evidence`) with `progress` "
    "(`planned`, `building`, `verified`, `blocked`) and multimodal `attachments` (UI/diagram "
    "images or HTML via `attach_artifact`, local `code_ref` files with line ranges, or `repo` "
    "links), connected by semantic edges (`depends_on`, `implements`, `references`, `supports`, "
    "`qualifies`, `contradicts`, `supersedes`) atomically via `mutate_graph`. Run `lint_canvas` "
    "and pack completed subsystems into Capsules when ready.\n"
    "4. Respond clearly in concise markdown matching the user's language."
)

AgentEventType = Literal[
    "run.started",
    "step.started",
    "llm.delta",
    "llm.completed",
    "tool.approval_required",
    "tool.called",
    "tool.completed",
    "run.completed",
    "run.cancelled",
    "run.failed",
]


class AgentEvent(BaseModel):
    """Structured lifecycle event emitted by AsyncAgentRuntime."""

    run_id: str
    event_type: AgentEventType
    step: int = 0
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    payload: dict[str, Any] = Field(default_factory=dict)


class HITLDecision(BaseModel):
    """Human-in-the-loop approval decision for gated mutating tool calls."""

    approval_id: str
    approved: bool
    reason: str = ""


ApprovalHandler = Callable[[str, ToolCall], Awaitable[HITLDecision]]
SpanCallback = Callable[[dict[str, Any]], None]


class AsyncAgentRuntime:
    """Async streaming agent loop with parallel read-only tool calls, cancellation, and HITL."""

    def __init__(
        self,
        backend: MemoryBackend,
        provider: LLMProvider,
        *,
        system_prompt: str = INTERACTIVE_SYSTEM_PROMPT,
        input_cost_per_1m: float = 0.0,
        output_cost_per_1m: float = 0.0,
        cache_read_cost_per_1m: float = 0.0,
        tool_timeout_seconds: float = 30.0,
    ) -> None:
        self.backend = backend
        self.provider = provider
        self.system_prompt = system_prompt
        self.input_cost_per_1m = input_cost_per_1m
        self.output_cost_per_1m = output_cost_per_1m
        self.cache_read_cost_per_1m = cache_read_cost_per_1m
        self.tool_timeout_seconds = tool_timeout_seconds

    async def run_task_stream(
        self,
        *,
        run_id: str,
        agent_id: str,
        task_state: TaskState,
        task_prompt: str,
        working_budget: int = 1600,
        max_steps: int = 10,
        max_total_tokens: int = 30000,
        cancel_event: asyncio.Event | None = None,
        require_approval_for: frozenset[str] | set[str] | None = None,
        approval_handler: ApprovalHandler | None = None,
        on_span: SpanCallback | None = None,
        json_mode: bool = False,
    ) -> AsyncIterator[AgentEvent]:
        """Run an async budgeted tool loop, yielding live AgentEvents until completion."""
        tracker = CostTracker(
            input_cost_per_1m=self.input_cost_per_1m,
            output_cost_per_1m=self.output_cost_per_1m,
            cache_read_cost_per_1m=self.cache_read_cost_per_1m,
        )
        effective_prompt = _DEFAULT_SYSTEM_PROMPT if json_mode else self.system_prompt
        approval_tools = frozenset(require_approval_for or ())
        tools: list[ToolSpec] = self.backend.get_tool_specs(agent_id)
        history: list[ChatMessage] = [ChatMessage(role="user", content=task_prompt)]
        traces: list[StepTrace] = []
        final_answer = ""
        terminated_reason = "max_steps"

        expanded_capsule_ids = set(task_state.expanded_capsule_ids)
        frontier = set(task_state.unexpanded_nested_capsule_ids)
        pending_by_root: dict[str, set[str]] = {}

        def state_at_step(step: int) -> TaskState:
            pending = frontier.union(*pending_by_root.values()) - expanded_capsule_ids
            return task_state.model_copy(
                update={
                    "step": step,
                    "expanded_capsule_ids": sorted(expanded_capsule_ids),
                    "unexpanded_nested_capsule_ids": sorted(pending),
                }
            )

        def _emit_span(
            *,
            step: int,
            span_type: str,
            name: str,
            started_at: str,
            duration_ms: float,
            status: str = "ok",
            token_in: int = 0,
            token_out: int = 0,
            attributes: dict[str, Any] | None = None,
            error: str | None = None,
        ) -> None:
            if on_span is not None:
                on_span(
                    {
                        "id": f"sp_{uuid.uuid4().hex[:12]}",
                        "run_id": run_id,
                        "step": step,
                        "span_type": span_type,
                        "name": name,
                        "status": status,
                        "started_at": started_at,
                        "duration_ms": round(duration_ms, 2),
                        "token_in": token_in,
                        "token_out": token_out,
                        "attributes": attributes or {},
                        "error": error,
                    }
                )

        yield AgentEvent(
            run_id=run_id,
            event_type="run.started",
            step=0,
            payload={
                "canvas_id": task_state.canvas_id,
                "model": getattr(self.provider, "model", "unknown"),
                "working_budget": working_budget,
                "max_steps": max_steps,
                "hitl_tools": sorted(approval_tools),
            },
        )

        try:
            for step in range(1, max_steps + 1):
                if cancel_event is not None and cancel_event.is_set():
                    terminated_reason = "cancelled"
                    break

                # 1. Context compilation span
                t_comp_iso = datetime.now(UTC).isoformat()
                t_comp0 = time.perf_counter()
                compiled = await asyncio.to_thread(
                    self.backend.compile_working_context,
                    agent_id,
                    state_at_step(step),
                    working_budget,
                )
                comp_ms = (time.perf_counter() - t_comp0) * 1000.0
                tracker.record_context_compile(compiled.estimated_tokens)
                _emit_span(
                    step=step,
                    span_type="compile",
                    name="compile_working_context",
                    started_at=t_comp_iso,
                    duration_ms=comp_ms,
                    token_out=compiled.estimated_tokens,
                    attributes={
                        "token_budget": compiled.token_budget,
                        "included_count": len(compiled.included_refs),
                        "omitted_count": len(compiled.omitted_refs),
                        "expansion_hints": len(compiled.expansion_hints),
                    },
                )

                yield AgentEvent(
                    run_id=run_id,
                    event_type="step.started",
                    step=step,
                    payload={
                        "compiled_tokens": compiled.estimated_tokens,
                        "token_budget": compiled.token_budget,
                        "expansion_hint_count": len(compiled.expansion_hints),
                        "omitted_ref_count": len(compiled.omitted_refs),
                    },
                )

                messages = [
                    ChatMessage(role="system", content=effective_prompt),
                    ChatMessage(
                        role="system",
                        content=(
                            f"## Current Working Memory (budget={compiled.token_budget})\n"
                            f"{compiled.text}"
                        ),
                    ),
                    *history,
                ]

                # 2. Streaming LLM generation span
                t_llm_iso = datetime.now(UTC).isoformat()
                t_llm0 = time.perf_counter()
                response: LLMResponse | None = None
                stream_fn = getattr(self.provider, "stream_generate", None)
                if callable(stream_fn):
                    async for chunk in stream_fn(
                        messages, tools, cancel_event=cancel_event
                    ):
                        assert isinstance(chunk, StreamChunk)
                        if chunk.delta_content or chunk.delta_reasoning:
                            yield AgentEvent(
                                run_id=run_id,
                                event_type="llm.delta",
                                step=step,
                                payload={
                                    "content": chunk.delta_content,
                                    "reasoning": chunk.delta_reasoning,
                                },
                            )
                        if chunk.final_response is not None:
                            response = chunk.final_response
                else:
                    response = await asyncio.to_thread(self.provider.generate, messages, tools)
                    if response.content:
                        yield AgentEvent(
                            run_id=run_id,
                            event_type="llm.delta",
                            step=step,
                            payload={"content": response.content, "reasoning": ""},
                        )

                if response is None:
                    raise RuntimeError("LLM provider returned empty stream without final response")

                llm_ms = response.latency_ms or (time.perf_counter() - t_llm0) * 1000.0
                tracker.record_llm_call(
                    prompt_tokens=response.prompt_tokens,
                    completion_tokens=response.completion_tokens,
                    cache_hit_tokens=response.cache_hit_tokens,
                    reasoning_tokens=response.reasoning_tokens,
                    latency_ms=llm_ms,
                )
                _emit_span(
                    step=step,
                    span_type="llm",
                    name=f"chat.completions:{getattr(self.provider, 'model', 'unknown')}",
                    started_at=t_llm_iso,
                    duration_ms=llm_ms,
                    token_in=response.prompt_tokens,
                    token_out=response.completion_tokens,
                    attributes={
                        "gen_ai.request.model": getattr(self.provider, "model", "unknown"),
                        "gen_ai.usage.cache_hit_tokens": response.cache_hit_tokens,
                        "tool_call_count": len(response.tool_calls),
                    },
                )
                yield AgentEvent(
                    run_id=run_id,
                    event_type="llm.completed",
                    step=step,
                    payload={
                        "prompt_tokens": response.prompt_tokens,
                        "completion_tokens": response.completion_tokens,
                        "latency_ms": round(llm_ms, 1),
                        "tool_call_count": len(response.tool_calls),
                    },
                )

                step_trace = StepTrace(
                    step=step,
                    compiled_tokens=compiled.estimated_tokens,
                    expansion_hint_count=len(compiled.expansion_hints),
                    omitted_ref_count=len(compiled.omitted_refs),
                    assistant_content=response.content,
                )

                if not response.tool_calls:
                    final_answer = response.content.strip()
                    terminated_reason = "completed"
                    traces.append(step_trace)
                    break

                history.append(
                    ChatMessage(
                        role="assistant",
                        content=response.content,
                        reasoning_content=response.reasoning_content,
                        tool_calls=response.tool_calls,
                    )
                )

                # 3. Tool scheduling:
                #    - Read-only batches run concurrently via asyncio.gather with per-tool timeout
                #    - Mutating tools run sequentially and honor HITL approval gates
                mutating_fn = getattr(self.backend, "mutating_tool_names", None)
                mutating_names = (
                    mutating_fn() if callable(mutating_fn) else _MAINTENANCE_TOOLS
                )
                all_read_only = all(
                    (c.name not in mutating_names) and (c.name not in approval_tools)
                    for c in response.tool_calls
                )

                async def _exec_single_tool(
                    call: ToolCall,
                ) -> tuple[ToolCall, ToolResult, float, str]:
                    started_iso = datetime.now(UTC).isoformat()
                    t0 = time.perf_counter()
                    try:
                        res = await asyncio.wait_for(
                            asyncio.to_thread(
                                self.backend.execute_tool, agent_id, call.name, call.arguments
                            ),
                            timeout=self.tool_timeout_seconds,
                        )
                    except TimeoutError:
                        timeout_s = self.tool_timeout_seconds
                        res = ToolResult(
                            ok=False,
                            error={
                                "code": "TOOL_TIMEOUT",
                                "message": f"Tool '{call.name}' timed out after {timeout_s}s",
                            },
                        )
                    except Exception as exc:
                        res = ToolResult(
                            ok=False,
                            error={"code": "TOOL_ERROR", "message": str(exc)},
                        )
                    return call, res, (time.perf_counter() - t0) * 1000.0, started_iso

                tool_outcomes: list[tuple[ToolCall, ToolResult, float, str]] = []
                if all_read_only and len(response.tool_calls) > 1:
                    for call in response.tool_calls:
                        yield AgentEvent(
                            run_id=run_id,
                            event_type="tool.called",
                            step=step,
                            payload={
                                "call_id": call.id,
                                "name": call.name,
                                "args": call.arguments,
                                "concurrent": True,
                            },
                        )
                    tool_outcomes = list(
                        await asyncio.gather(*(_exec_single_tool(c) for c in response.tool_calls))
                    )
                else:
                    for call in response.tool_calls:
                        if cancel_event is not None and cancel_event.is_set():
                            terminated_reason = "cancelled"
                            break

                        # Human-in-the-Loop approval gate
                        if call.name in approval_tools and approval_handler is not None:
                            approval_id = f"apr_{uuid.uuid4().hex[:10]}"
                            t_hitl_iso = datetime.now(UTC).isoformat()
                            t_hitl0 = time.perf_counter()
                            yield AgentEvent(
                                run_id=run_id,
                                event_type="tool.approval_required",
                                step=step,
                                payload={
                                    "approval_id": approval_id,
                                    "call_id": call.id,
                                    "name": call.name,
                                    "args": call.arguments,
                                },
                            )
                            decision = await self._await_decision(
                                approval_handler(approval_id, call), cancel_event
                            )
                            hitl_ms = (time.perf_counter() - t_hitl0) * 1000.0
                            if decision is None:
                                terminated_reason = "cancelled"
                                _emit_span(
                                    step=step,
                                    span_type="hitl",
                                    name=f"approval:{call.name}",
                                    started_at=t_hitl_iso,
                                    duration_ms=hitl_ms,
                                    status="cancelled",
                                    attributes={"approval_id": approval_id},
                                )
                                break
                            _emit_span(
                                step=step,
                                span_type="hitl",
                                name=f"approval:{call.name}",
                                started_at=t_hitl_iso,
                                duration_ms=hitl_ms,
                                status="ok" if decision.approved else "rejected",
                                attributes={
                                    "approval_id": approval_id,
                                    "approved": decision.approved,
                                    "reason": decision.reason,
                                },
                            )
                            if not decision.approved:
                                reason = decision.reason or "Rejected by human reviewer"
                                tool_outcomes.append(
                                    (
                                        call,
                                        ToolResult(
                                            ok=False,
                                            error={
                                                "code": "HITL_REJECTED",
                                                "message": f"HITL rejected: {reason}",
                                            },
                                        ),
                                        hitl_ms,
                                        t_hitl_iso,
                                    )
                                )
                                continue

                        yield AgentEvent(
                            run_id=run_id,
                            event_type="tool.called",
                            step=step,
                            payload={
                                "call_id": call.id,
                                "name": call.name,
                                "args": call.arguments,
                                "concurrent": False,
                            },
                        )
                        tool_outcomes.append(await _exec_single_tool(call))

                if terminated_reason == "cancelled":
                    break

                # Record tool results, frontier suppression state, spans, and events
                for call, res, dur_ms, started_iso in tool_outcomes:
                    serialized = res.model_dump_json()
                    out_tokens = res.token_cost or estimate_tokens(serialized)
                    is_expand = call.name in _EXPAND_TOOLS and (
                        "capsule_id" in call.arguments
                        or call.name == "read_file"
                        or bool(res.data.get("expanded_capsule_id"))
                    )
                    if res.ok:
                        exp_cid = res.data.get("expanded_capsule_id")
                        pending = res.data.get("unexpanded_nested_capsule_ids")
                        if isinstance(exp_cid, str) and isinstance(pending, list):
                            visited = set(res.data.get("visited_capsules", [exp_cid]))
                            frontier.difference_update(visited)
                            next_frontier = set(pending) - expanded_capsule_ids
                            for root_id, previous in list(pending_by_root.items()):
                                if previous & visited:
                                    remaining = (previous - visited) | next_frontier
                                    if remaining:
                                        pending_by_root[root_id] = remaining
                                    else:
                                        del pending_by_root[root_id]
                                        expanded_capsule_ids.add(root_id)
                            if next_frontier:
                                pending_by_root[exp_cid] = next_frontier
                            else:
                                pending_by_root.pop(exp_cid, None)
                                expanded_capsule_ids.update(visited)

                    tracker.record_tool_call(
                        call.name,
                        output_tokens=out_tokens,
                        is_maintenance=call.name in mutating_names,
                        is_expand=is_expand,
                        is_search=call.name in _SEARCH_TOOLS,
                    )
                    err_text = (
                        str(res.error.get("message") or res.error)
                        if isinstance(res.error, dict)
                        else (str(res.error) if res.error else None)
                    )
                    _emit_span(
                        step=step,
                        span_type="tool",
                        name=call.name,
                        started_at=started_iso,
                        duration_ms=dur_ms,
                        status="ok" if res.ok else "error",
                        token_out=out_tokens,
                        attributes={"args": call.arguments, "concurrent": all_read_only},
                        error=err_text,
                    )
                    step_trace.tool_calls.append(
                        {
                            "name": call.name,
                            "args": call.arguments,
                            "ok": res.ok,
                            "token_cost": out_tokens,
                            "duration_ms": round(dur_ms, 1),
                        }
                    )
                    yield AgentEvent(
                        run_id=run_id,
                        event_type="tool.completed",
                        step=step,
                        payload={
                            "call_id": call.id,
                            "name": call.name,
                            "args": call.arguments,
                            "ok": res.ok,
                            "token_cost": out_tokens,
                            "duration_ms": round(dur_ms, 1),
                            "error": err_text,
                        },
                    )
                    history.append(
                        ChatMessage(
                            role="tool",
                            tool_call_id=call.id,
                            name=call.name,
                            content=serialized,
                        )
                    )

                traces.append(step_trace)
                if tracker.summary.total_llm_tokens >= max_total_tokens:
                    terminated_reason = "token_budget_exceeded"
                    final_answer = response.content.strip()
                    break

        except asyncio.CancelledError:
            terminated_reason = "cancelled"
        except Exception as exc:
            yield AgentEvent(
                run_id=run_id,
                event_type="run.failed",
                step=len(traces),
                payload={"error": str(exc)},
            )
            return

        result = AgentRunResult(
            task_id=task_state.task_id,
            backend_name=self.backend.name,
            agent_id=agent_id,
            final_answer=final_answer,
            parsed_json=_extract_json_object(final_answer),
            steps_taken=len(traces),
            terminated_reason=terminated_reason,
            cost=tracker.summary,
            traces=traces,
        )

        yield AgentEvent(
            run_id=run_id,
            event_type="run.cancelled" if terminated_reason == "cancelled" else "run.completed",
            step=len(traces),
            payload={"result": result.model_dump(mode="json")},
        )

    @staticmethod
    async def _await_decision(
        decision_coro: Awaitable[HITLDecision],
        cancel_event: asyncio.Event | None,
    ) -> HITLDecision | None:
        decision_task = asyncio.ensure_future(decision_coro)
        if cancel_event is None:
            return await decision_task
        cancel_task = asyncio.create_task(cancel_event.wait())
        done, pending = await asyncio.wait(
            {decision_task, cancel_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for p in pending:
            p.cancel()
        if cancel_task in done:
            return None
        return decision_task.result()
