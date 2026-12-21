"""Persistent Agent Run & Span repository with OpenTelemetry OTLP/JSON trace export."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from memcanvas.domain.errors import NotFoundError, RunConflictError
from memcanvas.storage.sqlite_store import SQLiteStore


class ExecutionCheckout(BaseModel):
    id: str
    canvas_id: str
    session_id: str
    run_id: str | None = None
    initial_run_id: str | None = None
    parent_checkout_id: str | None = None
    origin_sha: str | None = None
    candidate_tested_sha: str | None = None
    candidate_test_summary: str | None = None
    candidate_verified: bool = False
    repo_root: str
    worktree_path: str
    branch_name: str
    merged_sha: str | None = None
    base_sha: str
    target_branch: str
    status: Literal["ready", "merged", "discarded", "conflict"] = "ready"
    created_at: str
    updated_at: str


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
    executor: str = "codex"
    model: str = ""
    bound_node_ids: list[str] = Field(default_factory=list)
    archived: bool = False
    external_session: dict[str, str] = Field(default_factory=dict)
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


# Frozen legacy rows can still say "running". They have no live process in this runtime.
# A new CLI turn in an old session carries mode=code and keeps normal locking/recovery.
_ACTIVE_RUN = """status='running'
    AND NOT EXISTS (SELECT 1 FROM plan_node_runs n WHERE n.run_id=agent_runs.id)
    AND NOT EXISTS (SELECT 1 FROM agent_sessions s WHERE s.id=agent_runs.session_id
        AND s.executor='builtin' AND json_extract(agent_runs.config_json,'$.mode') IS NOT 'code')"""


class RunRepository:
    """Repository for durable agent runs, step/tool spans, and OTLP trace export."""

    def __init__(self, store: SQLiteStore) -> None:
        self._store = store

    def get_plan(self, plan_id: str) -> dict[str, Any]:
        conn = self._store._conn
        plan = conn.execute("SELECT * FROM orchestration_plans WHERE id=? AND plan_kind='legacy'", (plan_id,)).fetchone()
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

    def is_migration_applied(self, name: str) -> bool:
        with self._store._lock:
            row = self._store._conn.execute(
                "SELECT 1 FROM workbench_migrations WHERE name=?", (name,)
            ).fetchone()
            if not row:
                return False
            if name == "checkout_lease_v1":
                ddl = self._store._conn.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name='execution_checkouts'"
                ).fetchone()
                return bool(ddl and "ON DELETE CASCADE" not in ddl[0].upper())
            return True

    def create_checkout(self, record: ExecutionCheckout) -> None:
        with self._store.transaction() as conn:
            run = self.get_run(record.run_id) if record.run_id else None
            session = self.get_session(record.session_id)
            if run is not None and (
                run.session_id != session.id
                or session.canvas_id != record.canvas_id
                or run.canvas_id != record.canvas_id
                or run.checkout_id
            ):
                raise RunConflictError("Checkout does not match an available run.")
            if session.canvas_id != record.canvas_id:
                raise RunConflictError("Checkout session does not match canvas.")
            data = record.model_dump()
            data["candidate_verified"] = int(bool(record.candidate_verified))
            conn.execute(
                """INSERT INTO execution_checkouts
                   (id, canvas_id, session_id, run_id, initial_run_id, parent_checkout_id,
                    origin_sha, candidate_tested_sha, candidate_test_summary, candidate_verified,
                    repo_root, worktree_path, branch_name, base_sha, target_branch, status,
                    created_at, updated_at)
                   VALUES (:id,:canvas_id,:session_id,:run_id,:initial_run_id,:parent_checkout_id,
                           :origin_sha,:candidate_tested_sha,:candidate_test_summary,
                           :candidate_verified,:repo_root,:worktree_path,:branch_name,:base_sha,
                           :target_branch,:status,
                           :created_at,:updated_at)""",
                data,
            )
            if run is not None:
                conn.execute("UPDATE agent_runs SET checkout_id=? WHERE id=?", (record.id, run.id))
                conn.execute(
                    "UPDATE plan_item_attempts SET checkout_id=? WHERE run_id=?", (record.id, run.id)
                )

    def acquire_checkout_lease(
        self,
        *,
        lease_id: str,
        checkout_id: str,
        role: Literal["writer", "reader"] = "writer",
        task_id: str | None = None,
        item_id: str | None = None,
        attempt_id: str | None = None,
        run_id: str | None = None,
        owner_instance_id: str | None = None,
    ) -> dict[str, Any]:
        now_iso = datetime.now(UTC).isoformat()
        with self._store.transaction() as conn:
            if role == "writer" and conn.execute(
                "SELECT id FROM checkout_leases WHERE checkout_id=? AND status='active' AND role='writer'",
                (checkout_id,),
            ).fetchone():
                raise RunConflictError(
                    "Worktree already has an exclusive writer lease.",
                    details={"reason": "checkout_leased", "checkout_id": checkout_id},
                )
            conn.execute(
                """INSERT INTO checkout_leases
                   (id, checkout_id, task_id, item_id, attempt_id, run_id, owner_instance_id,
                    role, status, acquired_at)
                   VALUES (?,?,?,?,?,?,?,?,'active',?)""",
                (
                    lease_id,
                    checkout_id,
                    task_id,
                    item_id,
                    attempt_id,
                    run_id,
                    owner_instance_id,
                    role,
                    now_iso,
                ),
            )
            row = conn.execute("SELECT * FROM checkout_leases WHERE id=?", (lease_id,)).fetchone()
            return dict(row)

    def release_checkout_lease(
        self, checkout_id: str, *, lease_id: str | None = None, run_id: str | None = None
    ) -> int:
        now_iso = datetime.now(UTC).isoformat()
        with self._store.transaction() as conn:
            if lease_id:
                cur = conn.execute(
                    "UPDATE checkout_leases SET status='released', released_at=? "
                    "WHERE id=? AND checkout_id=? AND status='active'",
                    (now_iso, lease_id, checkout_id),
                )
            elif run_id:
                cur = conn.execute(
                    "UPDATE checkout_leases SET status='released', released_at=? "
                    "WHERE checkout_id=? AND run_id=? AND status='active'",
                    (now_iso, checkout_id, run_id),
                )
            else:
                cur = conn.execute(
                    "UPDATE checkout_leases SET status='released', released_at=? "
                    "WHERE checkout_id=? AND status='active'",
                    (now_iso, checkout_id),
                )
            return cur.rowcount

    def list_checkout_leases(
        self, checkout_id: str, *, active_only: bool = False
    ) -> list[dict[str, Any]]:
        with self._store._lock:
            rows = self._store._conn.execute(
                "SELECT * FROM checkout_leases WHERE checkout_id=? AND (?=0 OR status='active') "
                "ORDER BY acquired_at DESC",
                (checkout_id, int(active_only)),
            ).fetchall()
        return [dict(r) for r in rows]

    def create_git_operation(self, op: dict[str, Any]) -> dict[str, Any]:
        now_iso = datetime.now(UTC).isoformat()
        with self._store.transaction() as conn:
            conn.execute(
                """INSERT INTO git_operations
                   (id, checkout_id, canvas_id, op_type, status, target_branch,
                    expected_source_sha, expected_target_sha, resulting_sha,
                    selected_files_json, drift_status, details_json, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    op["id"],
                    op["checkout_id"],
                    op["canvas_id"],
                    op["op_type"],
                    op.get("status", "pending"),
                    op.get("target_branch"),
                    op.get("expected_source_sha"),
                    op.get("expected_target_sha"),
                    op.get("resulting_sha"),
                    json.dumps(op.get("selected_files", []), ensure_ascii=False),
                    op.get("drift_status"),
                    json.dumps(op.get("details", {}), ensure_ascii=False),
                    now_iso,
                    now_iso,
                ),
            )
            return self.get_git_operation(op["id"])

    def update_git_operation(
        self,
        op_id: str,
        *,
        status: str | None = None,
        resulting_sha: str | None = None,
        drift_status: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now_iso = datetime.now(UTC).isoformat()
        with self._store.transaction() as conn:
            conn.execute(
                """UPDATE git_operations
                   SET status=COALESCE(?,status),
                       resulting_sha=COALESCE(?,resulting_sha),
                       drift_status=COALESCE(?,drift_status),
                       details_json=COALESCE(?,details_json),
                       updated_at=?
                   WHERE id=?""",
                (
                    status,
                    resulting_sha,
                    drift_status,
                    json.dumps(details, ensure_ascii=False) if details is not None else None,
                    now_iso,
                    op_id,
                ),
            )
            return self.get_git_operation(op_id)

    def get_git_operation(self, op_id: str) -> dict[str, Any]:
        with self._store._lock:
            row = self._store._conn.execute(
                "SELECT * FROM git_operations WHERE id=?", (op_id,)
            ).fetchone()
        if not row:
            raise NotFoundError("Git operation not found.")
        data = dict(row)
        data["selected_files"] = json.loads(data.pop("selected_files_json"))
        data["details"] = json.loads(data.pop("details_json"))
        return data

    def list_git_operations(self, checkout_id: str) -> list[dict[str, Any]]:
        with self._store._lock:
            rows = self._store._conn.execute(
                "SELECT * FROM git_operations WHERE checkout_id=? ORDER BY created_at DESC",
                (checkout_id,),
            ).fetchall()
        out = []
        for row in rows:
            d = dict(row)
            d["selected_files"] = json.loads(d.pop("selected_files_json"))
            d["details"] = json.loads(d.pop("details_json"))
            out.append(d)
        return out

    def mark_checkout_retested(
        self, checkout_id: str, tested_sha: str, summary: str = ""
    ) -> None:
        with self._store.transaction() as conn:
            conn.execute(
                "UPDATE execution_checkouts SET candidate_tested_sha=?, candidate_test_summary=?, "
                "candidate_verified=1, updated_at=? WHERE id=?",
                (tested_sha, summary, datetime.now(UTC).isoformat(), checkout_id),
            )

    def get_checkout(
        self, checkout_id: str, *, repo_root: str, canvas_id: str | None = None
    ) -> ExecutionCheckout:
        with self._store._lock:
            row = self._store._conn.execute(
                "SELECT * FROM execution_checkouts WHERE id=? AND repo_root=? "
                "AND (? IS NULL OR canvas_id=?) AND status!='discarded'",
                (checkout_id, repo_root, canvas_id, canvas_id),
            ).fetchone()
        if row is None:
            raise NotFoundError("Managed checkout not found in this workspace.")
        return ExecutionCheckout(**dict(row))

    def list_checkouts(
        self, *, repo_root: str, canvas_id: str | None = None
    ) -> list[ExecutionCheckout]:
        with self._store._lock:
            rows = self._store._conn.execute(
                "SELECT * FROM execution_checkouts WHERE repo_root=? AND status!='discarded' "
                "AND (? IS NULL OR canvas_id=?) ORDER BY created_at DESC",
                (repo_root, canvas_id, canvas_id),
            ).fetchall()
        return [ExecutionCheckout(**dict(row)) for row in rows]

    def update_checkout_status(
        self,
        record: ExecutionCheckout,
        status: Literal["merged", "discarded", "conflict"],
        *,
        merged_sha: str | None = None,
    ) -> None:
        with self._store.transaction() as conn:
            changed = conn.execute(
                "UPDATE execution_checkouts SET status=?, merged_sha=COALESCE(?,merged_sha), "
                "updated_at=? "
                "WHERE id=? AND repo_root=? AND canvas_id=? AND status=?",
                (
                    status,
                    merged_sha,
                    datetime.now(UTC).isoformat(),
                    record.id,
                    record.repo_root,
                    record.canvas_id,
                    record.status,
                ),
            )
            if not changed.rowcount:
                raise RunConflictError("Checkout changed. Refresh and retry.")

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

    def create_session(
        self,
        session_id: str,
        canvas_id: str,
        *,
        title: str = "",
        executor: str = "codex",
        model: str = "",
        bound_node_ids: list[str] | None = None,
        archived: bool = False,
        external_session: dict[str, str] | None = None,
    ) -> AgentSessionRecord:
        now_iso = datetime.now(UTC).isoformat()
        rec = AgentSessionRecord(
            id=session_id,
            canvas_id=canvas_id,
            title=title,
            executor=executor,
            model=model,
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
                    turn_count, created_at, updated_at, executor, model,
                    bound_node_ids_json, archived, external_session_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
        compacted_summary: str | None = None,
        compacted_until_run_id: str | None = None,
        turn_count: int | None = None,
        executor: str | None = None,
        model: str | None = None,
        bound_node_ids: list[str] | None = None,
        archived: bool | None = None,
        external_session: dict[str, str] | None = None,
    ) -> AgentSessionRecord:
        with self._store.transaction() as conn:
            conn.execute(
                """UPDATE agent_sessions SET
                   title=COALESCE(?,title), compacted_summary=COALESCE(?,compacted_summary),
                   compacted_until_run_id=COALESCE(?,compacted_until_run_id),
                   turn_count=COALESCE(?,turn_count), executor=COALESCE(?,executor),
                   model=COALESCE(?,model), bound_node_ids_json=COALESCE(?,bound_node_ids_json),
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
                "SELECT 1 FROM plan_node_runs WHERE session_id=?1 UNION ALL SELECT 1 FROM plan_item_attempts WHERE session_id=?1", (session_id,)
            ).fetchone():
                raise RunConflictError("Session belongs to a retained plan.")
            conn.execute("DELETE FROM agent_sessions WHERE id=?", (session_id,))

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
            conn.execute(
                "UPDATE agent_sessions SET turn_count=turn_count+1, updated_at=? WHERE id=?",
                (record.created_at, record.session_id),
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
            if conn.execute("SELECT 1 FROM plan_node_runs WHERE run_id=?1 UNION ALL SELECT 1 FROM plan_item_attempts WHERE run_id=?1", (run_id,)).fetchone():
                raise RunConflictError("Run belongs to a retained plan.")
            if (
                run.status == "running"
                or conn.execute(
                    "SELECT 1 FROM checkout_leases WHERE run_id=? AND status='active'",
                    (run_id,),
                ).fetchone()
            ):
                raise RunConflictError("Finish the run and release its checkout lease first.")
            if run.session_id:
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
                "UPDATE execution_checkouts SET initial_run_id=COALESCE(initial_run_id, run_id) WHERE run_id=?",
                (run_id,),
            )
            conn.execute("DELETE FROM agent_runs WHERE id=?", (run_id,))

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
        filters = []
        params: list[Any] = []
        if canvas_id is not None:
            filters.append("canvas_id = ?")
            params.append(canvas_id)
        if session_id is not None:
            filters.append("session_id = ?")
            params.append(session_id)
        where = "WHERE " + " AND ".join(filters) if filters else ""
        rows = self._store._conn.execute(
            f"SELECT * FROM agent_runs {where} ORDER BY created_at DESC LIMIT ?",
            (*params, limit),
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

    @staticmethod
    def _row_to_session(row: Any) -> AgentSessionRecord:
        return AgentSessionRecord(
            id=row["id"],
            canvas_id=row["canvas_id"],
            title=row["title"],
            executor=row["executor"],
            model=row["model"],
            bound_node_ids=json.loads(row["bound_node_ids_json"]),
            archived=bool(row["archived"]),
            external_session=json.loads(row["external_session_json"]),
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
            memory_hits=json.loads(row["memory_hits_json"] or "[]") if "memory_hits_json" in keys else [],
            follow_up_of_attempt_id=row["follow_up_of_attempt_id"] if "follow_up_of_attempt_id" in keys else None,
            id=row["id"],
            canvas_id=row["canvas_id"],
            session_id=row["session_id"] if "session_id" in keys else None,
            actor_id=row["actor_id"],
            idempotency_key=row["idempotency_key"],
            checkout_id=row["checkout_id"],
            artifacts=json.loads(row["artifacts_json"]),
            proposal_id=row["proposal_id"],
            proposal_status=row["proposal_status"],
            owner_instance_id=row["owner_instance_id"],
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
