"""Persistent Agent Run & Span repository with OpenTelemetry OTLP/JSON trace export."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from memcanvas.domain.errors import NotFoundError, RunConflictError

from .run_checkouts import ExecutionCheckout, RunCheckouts
from .run_records import AgentRunRecord, AgentSessionRecord
from .run_traces import AgentSpanRecord, RunTraces

__all__ = [
    "AgentRunRecord", "AgentSessionRecord", "AgentSpanRecord", "ExecutionCheckout", "RunRepository"
]


# Frozen legacy rows can still say "running". They have no live process in this runtime.
# A new CLI turn in an old session carries mode=code and keeps normal locking/recovery.
_ACTIVE_RUN = """status='running'
    AND NOT EXISTS (SELECT 1 FROM plan_node_runs n WHERE n.run_id=agent_runs.id)
    AND NOT EXISTS (SELECT 1 FROM agent_sessions s WHERE s.id=agent_runs.session_id
        AND s.executor='builtin' AND json_extract(agent_runs.config_json,'$.mode') IS NOT 'code')"""


class RunRepository(RunCheckouts, RunTraces):
    """Run lifecycle, retained plan projections and session history."""

    def get_plan(self, plan_id: str) -> dict[str, Any]:
        conn = self._store._conn
        plan = conn.execute(
            "SELECT * FROM orchestration_plans WHERE id=? AND plan_kind='legacy'", (plan_id,)
        ).fetchone()
        if not plan:
            raise NotFoundError("Plan not found.")
        rows = conn.execute(
            """SELECT n.*, r.status AS run_status,r.terminated_reason,r.proposal_status,
                c.status AS checkout_status,c.merged_sha,c.target_branch,c.base_sha
            FROM plan_node_runs n LEFT JOIN agent_runs r ON r.id=n.run_id
            LEFT JOIN execution_checkouts c ON c.id=n.checkout_id
            WHERE n.plan_id=? AND n.attempt=(SELECT MAX(attempt) FROM plan_node_runs
                WHERE plan_id=n.plan_id AND node_id=n.node_id) ORDER BY n.position""",
            (plan_id,),
        ).fetchall()
        nodes = []
        for row in rows:
            node = dict(row)
            node["stale"] = bool(node["stale"])
            node["depends_on_node_ids"] = json.loads(node.pop("depends_on_node_ids_json"))
            node["frozen"] = json.loads(node.pop("frozen_json"))
            nodes.append(node)
        return {**dict(plan), "nodes": nodes}

    def plan_ids(self, canvas_id: str) -> list[str]:
        rows = self._store._conn.execute(
            "SELECT id FROM orchestration_plans WHERE canvas_id=? AND plan_kind='legacy' "
            "ORDER BY created_at DESC", (canvas_id,),
        )
        return [row[0] for row in rows]

    def recover_orphaned_runs(
        self,
        *,
        reason: str = "server_restarted",
        owner_alive: Callable[[str], bool] | None = None,
    ) -> int:
        """Recover orphaned runs without changing the retired execution archive."""
        owners = self._store._conn.execute(
            f"SELECT DISTINCT owner_instance_id FROM agent_runs WHERE {_ACTIVE_RUN}"
        )
        dead = [r[0] for r in owners if r[0] is None or (owner_alive and not owner_alive(r[0]))]
        lease_owners = self._store._conn.execute(
            "SELECT DISTINCT owner_instance_id FROM checkout_leases WHERE status='active'"
        ).fetchall()
        dead_leases = [
            r[0] for r in lease_owners if r[0] is None or (owner_alive and not owner_alive(r[0]))
        ]
        now_iso = datetime.now(UTC).isoformat()
        with self._store.transaction() as conn:
            recovered = sum(
                conn.execute(
                    f"""UPDATE agent_runs SET status='interrupted', terminated_reason=?,
                    finished_at=COALESCE(finished_at, ?)
                    WHERE {_ACTIVE_RUN} AND owner_instance_id IS ?""",
                    (reason, now_iso, owner),
                ).rowcount
                for owner in dead
            )
            for owner in dead_leases:
                conn.execute(
                    """UPDATE checkout_leases SET status='released', released_at=?
                       WHERE status='active' AND owner_instance_id IS ?""",
                    (now_iso, owner),
                )
            return recovered

    def find_idempotent_run(self, session_id: str, key: str) -> AgentRunRecord | None:
        row = self._store._conn.execute(
            "SELECT * FROM agent_runs WHERE session_id=? AND idempotency_key=?",
            (session_id, key),
        ).fetchone()
        return self._row_to_run(row) if row else None

    def check_launch(
        self, session_id: str, canvas_id: str, key: str | None
    ) -> AgentRunRecord | None:
        session = self.get_session(session_id)
        if session.canvas_id != canvas_id:
            raise NotFoundError("Session not found on this canvas")
        if key is not None and (existing := self.find_idempotent_run(session_id, key)):
            return existing
        if session.archived:
            raise RunConflictError("Unarchive the session before starting a run.")
        if self._store._conn.execute(
            f"SELECT 1 FROM agent_runs WHERE session_id=? AND {_ACTIVE_RUN} LIMIT 1",
            (session_id,),
        ).fetchone():
            raise RunConflictError("This session already has an active run.")
        return None

    def register_run(self, record: AgentRunRecord) -> AgentRunRecord:
        """Recheck under BEGIN IMMEDIATE so competing sidecars cannot both launch."""
        assert record.session_id is not None
        with self._store.transaction() as conn:
            self._store.get_canvas(record.canvas_id)
            if existing := self.check_launch(
                record.session_id, record.canvas_id, record.idempotency_key
            ):
                return existing
            if record.config.get("context_reset"):
                conn.execute(
                    """UPDATE agent_sessions SET context_cleared_after_rowid=(
                        SELECT COALESCE(MAX(rowid),0) FROM agent_runs WHERE session_id=?),
                        external_session_json='{}', compacted_summary='',
                        compacted_until_run_id=NULL
                        WHERE id=?""", (record.session_id, record.session_id),
                )
            conn.execute(
                """UPDATE agent_sessions SET turn_count=turn_count+1, updated_at=?,
                   provider_instance_id=CASE WHEN executor=? THEN COALESCE(?,provider_instance_id)
                     ELSE provider_instance_id END WHERE id=?""",
                (record.created_at, record.config.get("coding_agent"),
                 record.config.get("provider_instance_id"), record.session_id),
            )
            reservation = conn.execute(
                "SELECT * FROM plan_item_attempts WHERE session_id=? AND status='claiming'",
                (record.session_id,),
            ).fetchone()
            if reservation or record.artifacts.get("coordination_attempt_id"):
                if not reservation or reservation["run_id"] != record.id or (
                    reservation["dispatch_key"] != record.idempotency_key
                ):
                    raise RunConflictError("Invalid dispatch reservation.")
            return self.create_run(record)

    def create_run(self, record: AgentRunRecord) -> AgentRunRecord:
        with self._store.transaction() as conn:
            conn.execute(
                """
                INSERT INTO agent_runs (
                    id, canvas_id, session_id, actor_id, model, prompt, status, final_answer,
                    steps_taken, terminated_reason, cost_json, traces_json, config_json,
                    created_at, finished_at, idempotency_key, checkout_id, artifacts_json,
                    proposal_id, owner_instance_id, follow_up_of_attempt_id, memory_hits_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    record.idempotency_key,
                    record.checkout_id,
                    json.dumps(record.artifacts),
                    record.proposal_id,
                    record.owner_instance_id,
                    record.follow_up_of_attempt_id,
                    json.dumps(record.memory_hits, ensure_ascii=False),
                ),
            )
        return record

    def update_run(
        self,
        run_id: str,
        *,
        status: str | None = None,
        final_answer: str | None = None,
        steps_taken: int | None = None,
        terminated_reason: str | None = None,
        cost: dict[str, Any] | None = None,
        traces: list[dict[str, Any]] | None = None,
        finished_at: str | None = None,
        config: dict[str, Any] | None = None,
        artifacts: dict[str, Any] | None = None,
        checkout_id: str | None = None,
        proposal_id: str | None = None,
        memory_hits: list[dict[str, Any]] | None = None,
    ) -> AgentRunRecord:
        if status and status != "running" and finished_at is None:
            finished_at = datetime.now(UTC).isoformat()
        with self._store.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE agent_runs
                SET status=COALESCE(?,status), final_answer=COALESCE(?,final_answer),
                    steps_taken=COALESCE(?,steps_taken),
                    terminated_reason=COALESCE(?,terminated_reason),
                    cost_json=COALESCE(?,cost_json), traces_json=COALESCE(?,traces_json),
                    finished_at=COALESCE(?,finished_at),
                    config_json=COALESCE(?,config_json),
                    memory_hits_json=COALESCE(?,memory_hits_json),
                    artifacts_json=COALESCE(?,artifacts_json),
                    checkout_id=COALESCE(?,checkout_id), proposal_id=COALESCE(?,proposal_id)
                WHERE id = ?
                """,
                (
                    status,
                    final_answer,
                    steps_taken,
                    terminated_reason,
                    json.dumps(cost, ensure_ascii=False) if cost is not None else None,
                    json.dumps(traces, ensure_ascii=False) if traces is not None else None,
                    finished_at,
                    json.dumps(config) if config is not None else None,
                    json.dumps(memory_hits) if memory_hits is not None else None,
                    json.dumps(artifacts) if artifacts is not None else None,
                    checkout_id,
                    proposal_id,
                    run_id,
                ),
            )
            if cur.rowcount == 0:
                raise NotFoundError(
                    f"Agent run '{run_id}' not found",
                    details={"run_id": run_id},
                )
            return self.get_run(run_id)

    def delete_run(self, run_id: str) -> None:
        """Explicitly remove a terminal run and its spans, never an active execution."""
        with self._store.transaction() as conn:
            run = self.get_run(run_id)
            if conn.execute(
                "SELECT 1 FROM plan_node_runs WHERE run_id=?1 UNION ALL "
                "SELECT 1 FROM plan_item_attempts WHERE run_id=?1", (run_id,)
            ).fetchone():
                raise RunConflictError("Run belongs to a retained plan.")
            if (
                run.status == "running"
                or conn.execute(
                    "SELECT 1 FROM checkout_leases WHERE run_id=? AND status='active'",
                    (run_id,),
                ).fetchone()
            ):
                raise RunConflictError("Finish the run and release its checkout lease first.")
            if run.session_id and run.status != "rewound":
                if conn.execute(
                    f"SELECT 1 FROM agent_runs WHERE session_id=? AND {_ACTIVE_RUN} LIMIT 1",
                    (run.session_id,),
                ).fetchone():
                    raise RunConflictError("Cannot delete history during an active run.")
                # A compacted summary may refer to the removed turn.
                conn.execute(
                    """UPDATE agent_sessions SET turn_count=MAX(turn_count-1, 0),
                       compacted_summary='', compacted_until_run_id=NULL, updated_at=?
                       WHERE id=?""",
                    (datetime.now(UTC).isoformat(), run.session_id),
                )
            conn.execute(
                "UPDATE execution_checkouts SET initial_run_id=COALESCE(initial_run_id, run_id) "
                "WHERE run_id=?",
                (run_id,),
            )
            conn.execute("DELETE FROM agent_runs WHERE id=?", (run_id,))

    def list_runs(
        self,
        canvas_id: str | None = None,
        limit: int = 30,
        *,
        session_id: str | None = None,
        include_rewound: bool = False,
    ) -> list[AgentRunRecord]:
        filters = [] if include_rewound else ["status != 'rewound'"]
        params: list[Any] = []
        if canvas_id is not None:
            filters.append("canvas_id = ?")
            params.append(canvas_id)
        if session_id is not None:
            filters.append("session_id = ?")
            params.append(session_id)
        where = "WHERE " + " AND ".join(filters) if filters else ""
        rows = self._store._conn.execute(
            f"SELECT * FROM agent_runs {where} ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
        return [self._row_to_run(r) for r in rows]
