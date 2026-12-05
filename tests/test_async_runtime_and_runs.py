"""Tests for AsyncAgentRuntime (streaming, parallel tools, cancel, HITL) and OTLP runs."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any

from memcanvas.backends import MemCanvasBackend
from memcanvas.runtime import (
    AsyncAgentRuntime,
    ChatMessage,
    HITLDecision,
    LLMResponse,
    StreamChunk,
    TaskState,
    ToolCall,
    ToolResult,
    ToolSpec,
)
from memcanvas.storage.run_repo import AgentRunRecord, AgentSpanRecord
from memcanvas.workspace import MemCanvasWorkspace


class _FakeStreamingProvider:
    model = "fake-stream-v1"

    def __init__(self, turns: list[LLMResponse]) -> None:
        self._turns = list(turns)
        self.calls = 0

    def generate(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        temperature: float = 0.0,
    ) -> LLMResponse:
        resp = self._turns[min(self.calls, len(self._turns) - 1)]
        self.calls += 1
        return resp

    async def stream_generate(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        temperature: float = 0.0,
        cancel_event: asyncio.Event | None = None,
    ) -> AsyncIterator[StreamChunk]:
        resp = self.generate(messages, tools, temperature=temperature)
        for ch in [resp.content[:4], resp.content[4:]]:
            if cancel_event is not None and cancel_event.is_set():
                raise asyncio.CancelledError("cancelled in fake stream")
            if ch:
                yield StreamChunk(delta_content=ch)
                await asyncio.sleep(0)
        yield StreamChunk(final_response=resp)


class _SlowReadBackend:
    """Minimal backend whose read-only search tool sleeps 80ms to verify parallel execution."""

    name = "slow_read_test"

    def get_tool_specs(self, agent_id: str) -> list[ToolSpec]:
        return [
            ToolSpec(name="search_memory", description="search", parameters_schema={}),
            ToolSpec(name="upsert_node", description="write", parameters_schema={}),
        ]

    def compile_working_context(
        self, agent_id: str, task_state: TaskState, token_budget: int
    ) -> Any:
        from memcanvas.domain.models import CompiledContext

        return CompiledContext(
            canvas_id=task_state.canvas_id,
            token_budget=token_budget,
            estimated_tokens=42,
            text="Working context",
        )

    def execute_tool(
        self, agent_id: str, tool_name: str, args: dict[str, Any]
    ) -> ToolResult:
        if tool_name == "search_memory":
            time.sleep(0.08)
            return ToolResult(ok=True, data={"query": args.get("q")}, token_cost=12)
        return ToolResult(ok=True, data={"written": args.get("title")}, token_cost=10)


def test_async_runtime_streaming_and_parallel_readonly_tools() -> None:
    backend = _SlowReadBackend()
    provider = _FakeStreamingProvider(
        [
            LLMResponse(
                content="Searching in parallel...",
                tool_calls=[
                    ToolCall(id="c1", name="search_memory", arguments={"q": "a"}),
                    ToolCall(id="c2", name="search_memory", arguments={"q": "b"}),
                    ToolCall(id="c3", name="search_memory", arguments={"q": "c"}),
                ],
                prompt_tokens=100,
                completion_tokens=30,
            ),
            LLMResponse(
                content="Final grounded synthesis.",
                prompt_tokens=120,
                completion_tokens=20,
            ),
        ]
    )
    runtime = AsyncAgentRuntime(backend, provider)
    spans: list[dict[str, Any]] = []

    async def _run() -> tuple[list[Any], float]:
        t0 = time.perf_counter()
        events = []
        async for ev in runtime.run_task_stream(
            run_id="run_par",
            agent_id="human",
            task_state=TaskState(task_id="run_par", canvas_id="c1", query="test"),
            task_prompt="Compare three findings",
            on_span=spans.append,
        ):
            events.append(ev)
        return events, time.perf_counter() - t0

    events, elapsed = asyncio.run(_run())
    event_types = [e.event_type for e in events]
    assert "run.started" in event_types
    assert "llm.delta" in event_types
    assert event_types[-1] == "run.completed"
    # 3 x 80ms tools ran concurrently via asyncio.gather (< 210ms total instead of >= 240ms).
    assert elapsed < 0.22
    tool_events = [e for e in events if e.event_type == "tool.called"]
    assert len(tool_events) == 3
    assert all(e.payload["concurrent"] is True for e in tool_events)
    assert any(sp["span_type"] == "tool" for sp in spans)


def test_async_runtime_hitl_approve_and_reject_and_cancel() -> None:
    ws = MemCanvasWorkspace(":memory:")
    cvs = ws.canvas.create_canvas("human", "HITL Canvas", canvas_id="c_hitl")
    ws.scope.grant("human", cvs.id, "admin")
    backend = MemCanvasBackend(ws)

    # 1. Test HITL rejection gracefully feeds rejection back to LLM
    provider = _FakeStreamingProvider(
        [
            LLMResponse(
                content="Writing decision",
                tool_calls=[
                    ToolCall(
                        id="c_write",
                        name="upsert_node",
                        arguments={
                            "canvas_id": "c_hitl",
                            "kind": "decision",
                            "title": "Risky Write",
                            "content": "Should be blocked",
                        },
                    )
                ],
                prompt_tokens=80,
                completion_tokens=20,
            ),
            LLMResponse(
                content="Understood, skipped write after human rejection.",
                prompt_tokens=90,
                completion_tokens=15,
            ),
        ]
    )
    runtime = AsyncAgentRuntime(backend, provider)
    spans: list[dict[str, Any]] = []

    async def _reject_handler(approval_id: str, call: ToolCall) -> HITLDecision:
        assert call.name == "upsert_node"
        return HITLDecision(approval_id=approval_id, approved=False, reason="Needs review")

    async def _run_reject() -> list[Any]:
        out = []
        async for ev in runtime.run_task_stream(
            run_id="run_hitl_rej",
            agent_id="human",
            task_state=TaskState(task_id="run_hitl_rej", canvas_id="c_hitl", query="q"),
            task_prompt="Write a decision",
            require_approval_for={"upsert_node"},
            approval_handler=_reject_handler,
            on_span=spans.append,
        ):
            out.append(ev)
        return out

    events = asyncio.run(_run_reject())
    assert any(e.event_type == "tool.approval_required" for e in events)
    assert events[-1].event_type == "run.completed"
    # Node was NOT created because human rejected it.
    assert len(ws.canvas.list_working_nodes("human", "c_hitl")) == 0
    assert any(sp["span_type"] == "hitl" and sp["status"] == "rejected" for sp in spans)

    # 2. Test cooperative cancellation while waiting for HITL approval
    cancel_ev = asyncio.Event()

    async def _hanging_handler(approval_id: str, call: ToolCall) -> HITLDecision:
        await asyncio.sleep(10)
        return HITLDecision(approval_id=approval_id, approved=True)

    provider2 = _FakeStreamingProvider(
        [
            LLMResponse(
                content="",
                tool_calls=[
                    ToolCall(
                        id="c_write_2",
                        name="upsert_node",
                        arguments={"canvas_id": "c_hitl", "kind": "claim", "title": "T"},
                    )
                ],
            )
        ]
    )
    runtime2 = AsyncAgentRuntime(backend, provider2)

    async def _run_cancel() -> list[Any]:
        out = []

        async def _trigger_cancel() -> None:
            await asyncio.sleep(0.03)
            cancel_ev.set()

        asyncio.create_task(_trigger_cancel())
        async for ev in runtime2.run_task_stream(
            run_id="run_cancel",
            agent_id="human",
            task_state=TaskState(task_id="run_cancel", canvas_id="c_hitl", query="q"),
            task_prompt="Write",
            cancel_event=cancel_ev,
            require_approval_for={"upsert_node"},
            approval_handler=_hanging_handler,
        ):
            out.append(ev)
        return out

    cancel_events = asyncio.run(_run_cancel())
    assert cancel_events[-1].event_type == "run.cancelled"
    ws.close()


def test_run_repository_persistence_and_otlp_export() -> None:
    ws = MemCanvasWorkspace(":memory:")
    ws.runs.create_run(
        AgentRunRecord(
            id="run_trace_1",
            canvas_id="c1",
            actor_id="human",
            model="deepseek-v3.2",
            prompt="Audit caveats",
            status="running",
            created_at="2026-12-05T14:00:00+00:00",
        )
    )
    ws.runs.record_span(
        AgentSpanRecord(
            id="sp_1",
            run_id="run_trace_1",
            step=1,
            span_type="compile",
            name="compile_working_context",
            started_at="2026-12-05T14:00:00.100000+00:00",
            duration_ms=12.5,
            token_out=380,
        )
    )
    ws.runs.record_span(
        AgentSpanRecord(
            id="sp_2",
            run_id="run_trace_1",
            step=1,
            span_type="tool",
            name="inspect",
            started_at="2026-12-05T14:00:00.500000+00:00",
            duration_ms=24.0,
            token_out=210,
            attributes={"capsule_id": "cap_1"},
        )
    )
    ws.runs.update_run(
        "run_trace_1",
        status="completed",
        final_answer="Done.",
        steps_taken=1,
        terminated_reason="completed",
        cost={"prompt_tokens": 500, "completion_tokens": 80, "estimated_cost_usd": 0.0012},
        finished_at="2026-12-05T14:00:01+00:00",
    )

    loaded = ws.runs.get_run("run_trace_1")
    assert loaded.status == "completed"
    assert len(ws.runs.list_spans("run_trace_1")) == 2

    otlp = ws.runs.export_otlp_json("run_trace_1")
    spans = otlp["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert len(spans) == 3  # 1 root run span + 2 child spans
    assert spans[0]["traceId"] == spans[1]["traceId"] == spans[2]["traceId"]
    assert spans[1]["parentSpanId"] == spans[0]["spanId"]
    ws.close()
