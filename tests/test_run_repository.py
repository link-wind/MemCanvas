
from __future__ import annotations


from memcanvas.storage.run_repo import AgentRunRecord, AgentSpanRecord
from memcanvas.workspace import MemCanvasWorkspace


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
