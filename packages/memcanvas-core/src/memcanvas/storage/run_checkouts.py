"""Execution checkouts, leases and durable Git operations."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel

from memcanvas.domain.errors import NotFoundError, RunConflictError

from .run_records import RunRecords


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


class RunCheckouts(RunRecords):
    def is_migration_applied(self, name: str) -> bool:
        with self._store._lock:
            row = self._store._conn.execute(
                "SELECT 1 FROM workbench_migrations WHERE name=?", (name,)
            ).fetchone()
            if not row:
                return False
            if name == "checkout_lease_v1":
                ddl = self._store._conn.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' "
                    "AND name='execution_checkouts'"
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
                    "UPDATE plan_item_attempts SET checkout_id=? WHERE run_id=?",
                    (record.id, run.id),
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
                "SELECT id FROM checkout_leases WHERE checkout_id=? "
                "AND status='active' AND role='writer'",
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
