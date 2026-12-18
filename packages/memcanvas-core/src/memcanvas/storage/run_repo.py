"""Persistent Agent Run & Span repository with OpenTelemetry OTLP/JSON trace export."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from memcanvas.domain.errors import NotFoundError
from memcanvas.storage.sqlite_store import SQLiteStore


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


class AgentSessionRecord(BaseModel):
    id: str
    canvas_id: str
    title: str = ""
    compacted_summary: str = ""
    compacted_until_run_id: str | None = None
    turn_count: int = 0
    created_at: str
    updated_at: str


class AgentRunRecord(BaseModel):
    id: str
    canvas_id: str
    session_id: str | None = None
    actor_id: str
    model: str
    prompt: str
    status: str = "running"
    final_answer: str = ""
    steps_taken: int = 0
    terminated_reason: str = ""
    cost: dict[str, Any] = Field(default_factory=dict)
    traces: list[dict[str, Any]] = Field(default_factory=list)
    config: dict[str, Any] = Field(default_factory=dict)
    created_at: str
    finished_at: str | None = None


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


class RunRepository:
    """Repository for durable agent runs, step/tool spans, and OTLP trace export."""

    def __init__(self, store: SQLiteStore) -> None:
        self._store = store

    def recover_orphaned_runs(self, *, reason: str = "server_restarted") -> int:
        """Mark runs left active by a prior server as interrupted."""
        now_iso = datetime.now(UTC).isoformat()
        with self._store.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE agent_runs
                SET status = 'interrupted', terminated_reason = ?,
                    finished_at = COALESCE(finished_at, ?)
                WHERE status = 'running'
                """,
                (reason, now_iso),
            )
            return cur.rowcount

    def create_session(
        self,
        session_id: str,
        canvas_id: str,
        *,
        title: str = "",
    ) -> AgentSessionRecord:
        now_iso = datetime.now(UTC).isoformat()
        rec = AgentSessionRecord(
            id=session_id,
            canvas_id=canvas_id,
            title=title,
            compacted_summary="",
            compacted_until_run_id=None,
            turn_count=0,
            created_at=now_iso,
            updated_at=now_iso,
        )
        with self._store.transaction() as conn:
            conn.execute(
                """
                INSERT INTO agent_sessions (
                    id, canvas_id, title, compacted_summary, compacted_until_run_id,
                    turn_count, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.id,
                    rec.canvas_id,
                    rec.title,
                    rec.compacted_summary,
                    rec.compacted_until_run_id,
                    rec.turn_count,
                    rec.created_at,
                    rec.updated_at,
                ),
            )
        return rec

    def get_session(self, session_id: str) -> AgentSessionRecord:
        with self._store._lock:
            row = self._store._conn.execute(
                "SELECT * FROM agent_sessions WHERE id = ?", (session_id,)
            ).fetchone()
        if row is None:
            raise NotFoundError(
                f"Agent session '{session_id}' not found",
                details={"session_id": session_id},
            )
        return self._row_to_session(row)

    def list_sessions(self, canvas_id: str, limit: int = 20) -> list[AgentSessionRecord]:
        with self._store._lock:
            rows = self._store._conn.execute(
                """
                SELECT * FROM agent_sessions
                WHERE canvas_id = ?
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (canvas_id, limit),
            ).fetchall()
        return [self._row_to_session(r) for r in rows]

    def update_session(
        self,
        session_id: str,
        *,
        title: str | None = None,
        compacted_summary: str | None = None,
        compacted_until_run_id: str | None = None,
        turn_count: int | None = None,
    ) -> AgentSessionRecord:
        existing = self.get_session(session_id)
        now_iso = datetime.now(UTC).isoformat()
        next_title = title if title is not None else existing.title
        next_summary = (
            compacted_summary if compacted_summary is not None else existing.compacted_summary
        )
        next_until = (
            compacted_until_run_id
            if compacted_until_run_id is not None
            else existing.compacted_until_run_id
        )
        next_turns = turn_count if turn_count is not None else existing.turn_count
        with self._store.transaction() as conn:
            conn.execute(
                """
                UPDATE agent_sessions
                SET title = ?, compacted_summary = ?, compacted_until_run_id = ?,
                    turn_count = ?, updated_at = ?
                WHERE id = ?
                """,
                (next_title, next_summary, next_until, next_turns, now_iso, session_id),
            )
        return self.get_session(session_id)

    def create_run(self, record: AgentRunRecord) -> AgentRunRecord:
        with self._store.transaction() as conn:
            conn.execute(
                """
                INSERT INTO agent_runs (
                    id, canvas_id, session_id, actor_id, model, prompt, status, final_answer,
                    steps_taken, terminated_reason, cost_json, traces_json, config_json,
                    created_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.canvas_id,
                    record.session_id,
                    record.actor_id,
                    record.model,
                    record.prompt,
                    record.status,
                    record.final_answer,
                    record.steps_taken,
                    record.terminated_reason,
                    json.dumps(record.cost, ensure_ascii=False),
                    json.dumps(record.traces, ensure_ascii=False),
                    json.dumps(record.config, ensure_ascii=False),
                    record.created_at,
                    record.finished_at,
                ),
            )
        return record

    def update_run(
        self,
        run_id: str,
        *,
        status: str,
        final_answer: str = "",
        steps_taken: int = 0,
        terminated_reason: str = "",
        cost: dict[str, Any] | None = None,
        traces: list[dict[str, Any]] | None = None,
        finished_at: str | None = None,
    ) -> AgentRunRecord:
        with self._store.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE agent_runs
                SET status = ?, final_answer = ?, steps_taken = ?, terminated_reason = ?,
                    cost_json = ?, traces_json = ?, finished_at = ?
                WHERE id = ?
                """,
                (
                    status,
                    final_answer,
                    steps_taken,
                    terminated_reason,
                    json.dumps(cost or {}, ensure_ascii=False),
                    json.dumps(traces or [], ensure_ascii=False),
                    finished_at or datetime.now(UTC).isoformat(),
                    run_id,
                ),
            )
            if cur.rowcount == 0:
                raise NotFoundError(
                    f"Agent run '{run_id}' not found",
                    details={"run_id": run_id},
                )
        return self.get_run(run_id)

    def get_run(self, run_id: str) -> AgentRunRecord:
        with self._store._lock:
            row = self._store._conn.execute(
                "SELECT * FROM agent_runs WHERE id = ?", (run_id,)
            ).fetchone()
        if row is None:
            raise NotFoundError(
                f"Agent run '{run_id}' not found",
                details={"run_id": run_id},
            )
        return self._row_to_run(row)

    def list_runs(
        self,
        canvas_id: str | None = None,
        limit: int = 30,
        *,
        session_id: str | None = None,
    ) -> list[AgentRunRecord]:
        with self._store._lock:
            if canvas_id and session_id:
                rows = self._store._conn.execute(
                    """
                    SELECT * FROM agent_runs
                    WHERE canvas_id = ? AND session_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (canvas_id, session_id, limit),
                ).fetchall()
            elif canvas_id:
                rows = self._store._conn.execute(
                    """
                    SELECT * FROM agent_runs
                    WHERE canvas_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (canvas_id, limit),
                ).fetchall()
            else:
                rows = self._store._conn.execute(
                    "SELECT * FROM agent_runs ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._row_to_run(r) for r in rows]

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
                    _otlp_attr(
                        "gen_ai.usage.input_tokens", int(run.cost.get("prompt_tokens", 0))
                    ),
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

    @staticmethod
    def _row_to_session(row: Any) -> AgentSessionRecord:
        return AgentSessionRecord(
            id=row["id"],
            canvas_id=row["canvas_id"],
            title=row["title"],
            compacted_summary=row["compacted_summary"],
            compacted_until_run_id=row["compacted_until_run_id"],
            turn_count=int(row["turn_count"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_run(row: Any) -> AgentRunRecord:
        keys = row.keys()
        return AgentRunRecord(
            id=row["id"],
            canvas_id=row["canvas_id"],
            session_id=row["session_id"] if "session_id" in keys else None,
            actor_id=row["actor_id"],
            model=row["model"],
            prompt=row["prompt"],
            status=row["status"],
            final_answer=row["final_answer"],
            steps_taken=row["steps_taken"],
            terminated_reason=row["terminated_reason"],
            cost=json.loads(row["cost_json"]),
            traces=json.loads(row["traces_json"]),
            config=json.loads(row["config_json"]),
            created_at=row["created_at"],
            finished_at=row["finished_at"],
        )
