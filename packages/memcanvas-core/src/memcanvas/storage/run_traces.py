"""Durable run spans and OTLP/JSON export."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from .run_records import RunRecords


class AgentSpanRecord(BaseModel):
    id: str
    run_id: str
    parent_span_id: str | None = None
    step: int = 0
    span_type: str
    name: str
    status: str = "ok"
    started_at: str
    duration_ms: float = 0.0
    token_in: int = 0
    token_out: int = 0
    attributes: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


def _iso_to_unix_nano(iso_ts: str) -> int:
    dt = datetime.fromisoformat(iso_ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp() * 1_000_000_000)


def _otlp_attr(key: str, value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    if isinstance(value, float):
        return {"key": key, "value": {"doubleValue": value}}
    if isinstance(value, (dict, list)):
        return {"key": key, "value": {"stringValue": json.dumps(value, ensure_ascii=False)}}
    return {"key": key, "value": {"stringValue": str(value)}}


class RunTraces(RunRecords):
    def record_span(self, span: AgentSpanRecord) -> AgentSpanRecord:
        with self._store.transaction() as conn:
            conn.execute(
                """
                INSERT INTO agent_spans (
                    id, run_id, parent_span_id, step, span_type, name, status,
                    started_at, duration_ms, token_in, token_out, attributes_json, error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    span.id,
                    span.run_id,
                    span.parent_span_id,
                    span.step,
                    span.span_type,
                    span.name,
                    span.status,
                    span.started_at,
                    span.duration_ms,
                    span.token_in,
                    span.token_out,
                    json.dumps(span.attributes, ensure_ascii=False),
                    span.error,
                ),
            )
        return span

    def list_spans(self, run_id: str) -> list[AgentSpanRecord]:
        with self._store._lock:
            rows = self._store._conn.execute(
                """
                SELECT * FROM agent_spans
                WHERE run_id = ?
                ORDER BY step ASC, started_at ASC
                """,
                (run_id,),
            ).fetchall()
        return [
            AgentSpanRecord(
                id=r["id"],
                run_id=r["run_id"],
                parent_span_id=r["parent_span_id"],
                step=r["step"],
                span_type=r["span_type"],
                name=r["name"],
                status=r["status"],
                started_at=r["started_at"],
                duration_ms=r["duration_ms"],
                token_in=r["token_in"],
                token_out=r["token_out"],
                attributes=json.loads(r["attributes_json"]),
                error=r["error"],
            )
            for r in rows
        ]

    def export_otlp_json(self, run_id: str) -> dict[str, Any]:
        """Export a run and its child spans as standard OpenTelemetry OTLP/JSON."""
        run = self.get_run(run_id)
        spans = self.list_spans(run_id)
        trace_id = hashlib.sha256(run.id.encode()).hexdigest()[:32]
        root_span_id = hashlib.sha256(f"{run.id}:root".encode()).hexdigest()[:16]

        start_ns = _iso_to_unix_nano(run.created_at)
        end_ns = _iso_to_unix_nano(run.finished_at) if run.finished_at else start_ns

        otlp_spans: list[dict[str, Any]] = [
            {
                "traceId": trace_id,
                "spanId": root_span_id,
                "name": f"memcanvas.agent_run:{run.canvas_id}",
                "kind": 1,
                "startTimeUnixNano": str(start_ns),
                "endTimeUnixNano": str(max(start_ns, end_ns)),
                "attributes": [
                    _otlp_attr("memcanvas.run_id", run.id),
                    _otlp_attr("memcanvas.canvas_id", run.canvas_id),
                    _otlp_attr("gen_ai.request.model", run.model),
                    _otlp_attr("memcanvas.steps_taken", run.steps_taken),
                    _otlp_attr("memcanvas.terminated_reason", run.terminated_reason),
                    _otlp_attr("gen_ai.usage.input_tokens", int(run.cost.get("prompt_tokens", 0))),
                    _otlp_attr(
                        "gen_ai.usage.output_tokens", int(run.cost.get("completion_tokens", 0))
                    ),
                    _otlp_attr(
                        "memcanvas.cost_usd", float(run.cost.get("estimated_cost_usd", 0.0))
                    ),
                ],
                "status": {"code": 2 if run.status == "failed" else 1},
            }
        ]

        for sp in spans:
            sp_start = _iso_to_unix_nano(sp.started_at)
            sp_end = sp_start + int(max(0.0, sp.duration_ms) * 1_000_000)
            span_id = hashlib.sha256(sp.id.encode("utf-8")).hexdigest()[:16]
            attrs = [
                _otlp_attr("memcanvas.step", sp.step),
                _otlp_attr("memcanvas.span_type", sp.span_type),
                _otlp_attr("gen_ai.usage.input_tokens", sp.token_in),
                _otlp_attr("gen_ai.usage.output_tokens", sp.token_out),
            ]
            for k, v in sp.attributes.items():
                attrs.append(_otlp_attr(k, v))
            if sp.error:
                attrs.append(_otlp_attr("error.message", sp.error))

            otlp_spans.append(
                {
                    "traceId": trace_id,
                    "spanId": span_id,
                    "parentSpanId": root_span_id,
                    "name": f"memcanvas.{sp.span_type}.{sp.name}",
                    "kind": 1,
                    "startTimeUnixNano": str(sp_start),
                    "endTimeUnixNano": str(sp_end),
                    "attributes": attrs,
                    "status": {
                        "code": 2 if sp.status in {"error", "failed"} else 1,
                        "message": sp.error or "",
                    },
                }
            )

        return {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            _otlp_attr("service.name", "memcanvas"),
                            _otlp_attr("service.version", "0.3.0"),
                        ]
                    },
                    "scopeSpans": [
                        {
                            "scope": {"name": "memcanvas.runtime", "version": "0.3.0"},
                            "spans": otlp_spans,
                        }
                    ],
                }
            ]
        }
