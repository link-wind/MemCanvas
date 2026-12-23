"""Durable session metadata and shared run lookups."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from memcanvas.domain.errors import NotFoundError, RunConflictError
from memcanvas.storage.sqlite_store import SQLiteStore


class AgentSessionRecord(BaseModel):
    id: str
    canvas_id: str
    title: str = ""
    executor: str = "codex"
    model: str = ""
    reasoning_effort: str | None = None
    provider_instance_id: str | None = None
    bound_node_ids: list[str] = Field(default_factory=list)
    archived: bool = False
    external_session: dict[str, str | dict[str, Any]] = Field(default_factory=dict)
    context_cleared_after_rowid: int | None = None
    compacted_summary: str = ""
    compacted_until_run_id: str | None = None
    turn_count: int = 0
    created_at: str
    updated_at: str


class AgentRunRecord(BaseModel):
    memory_hits: list[dict[str, Any]] = Field(default_factory=list)
    follow_up_of_attempt_id: str | None = None
    id: str
    canvas_id: str
    session_id: str | None = None
    idempotency_key: str | None = None
    checkout_id: str | None = None
    artifacts: dict[str, Any] = Field(default_factory=dict)
    proposal_id: str | None = None
    proposal_status: str | None = None
    owner_instance_id: str | None = None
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


class RunRecords:
    def __init__(self, store: SQLiteStore) -> None:
        self._store = store

    def create_session(
        self,
        session_id: str,
        canvas_id: str,
        *,
        title: str = "",
        executor: str = "codex",
        model: str = "",
        reasoning_effort: str | None = None,
        provider_instance_id: str | None = None,
        bound_node_ids: list[str] | None = None,
        archived: bool = False,
        external_session: dict[str, str | dict[str, Any]] | None = None,
    ) -> AgentSessionRecord:
        now_iso = datetime.now(UTC).isoformat()
        rec = AgentSessionRecord(
            id=session_id,
            canvas_id=canvas_id,
            title=title,
            executor=executor,
            model=model,
            reasoning_effort=reasoning_effort,
            provider_instance_id=provider_instance_id or executor,
            bound_node_ids=bound_node_ids or [],
            archived=archived,
            external_session=external_session or {},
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
                    turn_count, created_at, updated_at, executor, model, reasoning_effort,
                    provider_instance_id, bound_node_ids_json, archived, external_session_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    rec.executor,
                    rec.model,
                    rec.reasoning_effort,
                    rec.provider_instance_id,
                    json.dumps(rec.bound_node_ids),
                    rec.archived,
                    json.dumps(rec.external_session),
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

    def list_sessions(
        self, canvas_id: str, limit: int = 20, *, include_archived: bool = False,
        exclude_bot_homes: bool = False,
    ) -> list[AgentSessionRecord]:
        with self._store._lock:
            rows = self._store._conn.execute(
                """
                SELECT * FROM agent_sessions
                WHERE canvas_id = ? AND (? OR archived = 0)
                  AND (NOT ? OR NOT EXISTS (
                      SELECT 1 FROM workbench_bots b WHERE b.home_session_id = agent_sessions.id
                  ))
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (canvas_id, include_archived, exclude_bot_homes, limit),
            ).fetchall()
        return [self._row_to_session(r) for r in rows]

    def update_session(
        self,
        session_id: str,
        *,
        title: str | None = None,
        context_cleared_after_rowid: int | None = None,
        compacted_summary: str | None = None,
        compacted_until_run_id: str | None = None,
        turn_count: int | None = None,
        executor: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        provider_instance_id: str | None = None,
        bound_node_ids: list[str] | None = None,
        archived: bool | None = None,
        external_session: dict[str, str | dict[str, Any]] | None = None,
    ) -> AgentSessionRecord:
        with self._store.transaction() as conn:
            conn.execute(
                """UPDATE agent_sessions SET
                   title=COALESCE(?,title), compacted_summary=COALESCE(?,compacted_summary),
                   compacted_until_run_id=COALESCE(?,compacted_until_run_id),
                   turn_count=COALESCE(?,turn_count), executor=COALESCE(?,executor),
                   model=COALESCE(?,model), bound_node_ids_json=COALESCE(?,bound_node_ids_json),
                   reasoning_effort=NULLIF(COALESCE(?,reasoning_effort),''),
                   provider_instance_id=COALESCE(?, CASE WHEN ? != executor THEN ?
                       ELSE provider_instance_id END),
                   context_cleared_after_rowid=COALESCE(?,context_cleared_after_rowid),
                   archived=COALESCE(?,archived),
                   external_session_json=COALESCE(?,external_session_json),
                   updated_at=? WHERE id=?""",
                (
                    title,
                    compacted_summary,
                    compacted_until_run_id,
                    turn_count,
                    executor,
                    model,
                    json.dumps(bound_node_ids) if bound_node_ids is not None else None,
                    reasoning_effort,
                    provider_instance_id, executor, executor,
                    context_cleared_after_rowid,
                    archived,
                    json.dumps(external_session) if external_session is not None else None,
                    datetime.now(UTC).isoformat(),
                    session_id,
                ),
            )
            return self.get_session(session_id)

    def delete_session(self, session_id: str) -> None:
        """Delete an empty session. Sessions with history can be archived instead."""
        with self._store.transaction() as conn:
            self.get_session(session_id)
            if conn.execute(
                "SELECT 1 FROM agent_runs WHERE session_id=? LIMIT 1", (session_id,)
            ).fetchone():
                raise RunConflictError("Archive sessions with run history.")
            if conn.execute(
                "SELECT 1 FROM plan_node_runs WHERE session_id=?1 UNION ALL "
                "SELECT 1 FROM plan_item_attempts WHERE session_id=?1", (session_id,)
            ).fetchone():
                raise RunConflictError("Session belongs to a retained plan.")
            conn.execute("DELETE FROM agent_sessions WHERE id=?", (session_id,))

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

    @staticmethod
    def _row_to_session(row: Any) -> AgentSessionRecord:
        fields = dict(row)
        for name in ("bound_node_ids", "external_session"):
            fields[name] = json.loads(fields.pop(f"{name}_json"))
        fields["provider_instance_id"] = fields["provider_instance_id"] or fields["executor"]
        return AgentSessionRecord(**fields)

    @staticmethod
    def _row_to_run(row: Any) -> AgentRunRecord:
        fields = dict(row)
        fields["memory_hits"] = json.loads(fields.pop("memory_hits_json", None) or "[]")
        for name in ("artifacts", "cost", "traces", "config"):
            fields[name] = json.loads(fields.pop(f"{name}_json"))
        return AgentRunRecord(**fields)
