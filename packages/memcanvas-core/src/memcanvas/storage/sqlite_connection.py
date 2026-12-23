"""Shared WAL connection, migrations and nested transaction boundary."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from memcanvas.domain.models import (
    EventRecord,
    utc_now,
)
from memcanvas.storage.project_repo import migrate_projects
from memcanvas.storage.schema import (
    AGENT_COLUMN_MIGRATIONS,
    BOT_SUGGESTIONS_SQL,
    FORGOTTEN_MEMORY_SQL,
    MEMORY_GOVERNANCE_SQL,
    SCHEMA_SQL,
)

EventSubscriber = Callable[[EventRecord], None]


class _MaterializedCursor:
    """Thread-safe snapshot of a SQLite cursor materialized while holding SQLiteStore._lock."""

    def __init__(
        self,
        rows: list[sqlite3.Row],
        *,
        rowcount: int,
        lastrowid: int | None,
        description: Any,
    ) -> None:
        self._rows = rows
        self._idx = 0
        self.rowcount = rowcount
        self.lastrowid = lastrowid
        self.description = description

    def fetchone(self) -> sqlite3.Row | None:
        if self._idx >= len(self._rows):
            return None
        row = self._rows[self._idx]
        self._idx += 1
        return row

    def fetchall(self) -> list[sqlite3.Row]:
        rest = self._rows[self._idx :]
        self._idx = len(self._rows)
        return rest

    def __iter__(self) -> Iterator[sqlite3.Row]:
        return iter(self._rows[self._idx :])


class _LockedConnection:
    """Serializes all SQLite operations on a shared connection with a re-entrant lock."""

    def __init__(self, conn: sqlite3.Connection, lock: threading.RLock) -> None:
        self._raw = conn
        self._lock = lock

    def execute(self, sql: str, parameters: Any = ()) -> _MaterializedCursor:
        with self._lock:
            cur = self._raw.execute(sql, parameters)
            rows = cur.fetchall() if cur.description is not None else []
            return _MaterializedCursor(
                rows,
                rowcount=cur.rowcount,
                lastrowid=cur.lastrowid,
                description=cur.description,
            )

    def executemany(self, sql: str, seq_of_parameters: Any) -> _MaterializedCursor:
        with self._lock:
            cur = self._raw.executemany(sql, seq_of_parameters)
            rows = cur.fetchall() if cur.description is not None else []
            return _MaterializedCursor(
                rows,
                rowcount=cur.rowcount,
                lastrowid=cur.lastrowid,
                description=cur.description,
            )

    def executescript(self, sql_script: str) -> _MaterializedCursor:
        with self._lock:
            cur = self._raw.executescript(sql_script)
            return _MaterializedCursor(
                [],
                rowcount=cur.rowcount,
                lastrowid=cur.lastrowid,
                description=None,
            )

    def commit(self) -> None:
        with self._lock:
            self._raw.commit()

    def rollback(self) -> None:
        with self._lock:
            self._raw.rollback()

    def close(self) -> None:
        with self._lock:
            self._raw.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._raw, name)


class SQLiteConnection:
    """Single-file SQLite WAL store for MemCanvas semantic state, snapshots, and UI view state."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        raw_conn = sqlite3.connect(self.db_path, check_same_thread=False)
        raw_conn.row_factory = sqlite3.Row
        self._conn = _LockedConnection(raw_conn, self._lock)
        self._subscribers: list[EventSubscriber] = []
        self._pending_events: list[EventRecord] = []
        self._in_tx = False
        self._init_db()

    def _init_db(self) -> None:
        self._conn.execute("PRAGMA foreign_keys = ON;")
        self._conn.execute("PRAGMA busy_timeout = 5000;")
        if self.db_path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL;")
        self._conn.executescript(SCHEMA_SQL)
        self._conn.execute("PRAGMA foreign_keys = OFF;")
        self._conn.execute("PRAGMA legacy_alter_table = ON;")
        try:
            with self.transaction():
                self._ensure_schema_migrations()
                for statement in (
                    FORGOTTEN_MEMORY_SQL + BOT_SUGGESTIONS_SQL + MEMORY_GOVERNANCE_SQL
                ):
                    self._conn.execute(statement)
                migrate_projects(self._conn, self.db_path)
        finally:
            self._conn.execute("PRAGMA legacy_alter_table = OFF;")
            self._conn.execute("PRAGMA foreign_keys = ON;")

    def _ensure_schema_migrations(self) -> None:
        """Idempotently add new columns when opening legacy MemCanvas SQLite workspaces."""
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_checkout_canvas_status "
            "ON execution_checkouts(canvas_id, status)"
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_plan ON orchestration_plans(canvas_id,created_at)"
        )
        for table in ("working_nodes", "snapshot_nodes"):
            cols = {
                row["name"] for row in self._conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            if "progress" not in cols:
                self._conn.execute(f"ALTER TABLE {table} ADD COLUMN progress TEXT")
            if "attachments_json" not in cols:
                self._conn.execute(
                    f"ALTER TABLE {table} ADD COLUMN attachments_json TEXT NOT NULL DEFAULT '[]'"
                )
        vs_cols = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(canvas_view_state)").fetchall()
        }
        if "pinned_to_context" not in vs_cols:
            self._conn.execute(
                "ALTER TABLE canvas_view_state "
                "ADD COLUMN pinned_to_context INTEGER NOT NULL DEFAULT 0"
            )
        # SQLite cannot alter a CHECK. Rebuild inside the migration transaction,
        # retaining even the high-water mark of previously deleted task numbers.
        db = self._conn
        db.execute(
            "INSERT INTO workbench_timeline(canvas_id,run_id) SELECT canvas_id,id FROM agent_runs "
            "WHERE NOT EXISTS (SELECT 1 FROM workbench_timeline WHERE run_id=agent_runs.id) "
            "ORDER BY rowid"
        )
        ddl = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='workbench_tasks'"
        ).fetchone()[0]
        if "'task'" not in ddl:
            seq = db.execute(
                "SELECT seq FROM sqlite_sequence WHERE name='workbench_tasks'"
            ).fetchone()
            db.execute("ALTER TABLE workbench_tasks RENAME TO workbench_tasks_m1")
            start = SCHEMA_SQL.index("CREATE TABLE IF NOT EXISTS workbench_tasks")
            db.execute(SCHEMA_SQL[start : SCHEMA_SQL.index(";", start)])
            db.execute(
                "INSERT INTO workbench_tasks(number,bot_id,kind,source_id) "
                "SELECT number,bot_id,kind,source_id FROM workbench_tasks_m1"
            )
            db.execute("DROP TABLE workbench_tasks_m1")
            db.execute("CREATE INDEX idx_bot_tasks ON workbench_tasks(bot_id)")
            if seq:
                db.execute(
                    "UPDATE sqlite_sequence SET seq=max(seq,?) WHERE name='workbench_tasks'",
                    (seq[0],),
                )
        # Decouple execution_checkouts from agent_runs ON DELETE CASCADE (M3A 4.6)
        ec_row = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='execution_checkouts'"
        ).fetchone()
        if ec_row and ("ON DELETE CASCADE" in ec_row[0].upper() or "'conflict'" not in ec_row[0]):
            ec_cols = {r["name"] for r in db.execute("PRAGMA table_info(execution_checkouts)")}
            db.execute("ALTER TABLE execution_checkouts RENAME TO execution_checkouts_legacy")
            start = SCHEMA_SQL.index("CREATE TABLE IF NOT EXISTS execution_checkouts")
            db.execute(SCHEMA_SQL[start : SCHEMA_SQL.index(";", start)])
            initial_expr = "initial_run_id" if "initial_run_id" in ec_cols else "run_id"
            parent_expr = "parent_checkout_id" if "parent_checkout_id" in ec_cols else "NULL"
            origin_expr = "origin_sha" if "origin_sha" in ec_cols else "NULL"
            tested_expr = "candidate_tested_sha" if "candidate_tested_sha" in ec_cols else "NULL"
            ver_expr = "candidate_verified" if "candidate_verified" in ec_cols else "0"
            merged_expr = "merged_sha" if "merged_sha" in ec_cols else "NULL"
            db.execute(
                f"""INSERT INTO execution_checkouts
                    (id,canvas_id,session_id,run_id,initial_run_id,parent_checkout_id,
                     origin_sha,candidate_tested_sha,candidate_verified,repo_root,
                     worktree_path,branch_name,base_sha,merged_sha,target_branch,
                     status,created_at,updated_at)
                    SELECT id,canvas_id,session_id,run_id,{initial_expr},{parent_expr},
                           {origin_expr},{tested_expr},{ver_expr},repo_root,
                           worktree_path,branch_name,base_sha,{merged_expr},target_branch,
                           status,created_at,updated_at
                    FROM execution_checkouts_legacy"""
            )
            db.execute("DROP TABLE execution_checkouts_legacy")
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_checkout_canvas_status "
                "ON execution_checkouts(canvas_id, status)"
            )
        cl_row = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='checkout_leases'"
        ).fetchone()
        if cl_row and "execution_checkouts_legacy" in cl_row[0]:
            db.execute("DROP TABLE checkout_leases")
            start = SCHEMA_SQL.index("CREATE TABLE IF NOT EXISTS checkout_leases")
            db.execute(SCHEMA_SQL[start : SCHEMA_SQL.index(";", start)])
            db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_checkout_exclusive_writer "
                "ON checkout_leases(checkout_id) WHERE status = 'active' AND role = 'writer'"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_checkout_leases_lookup "
                "ON checkout_leases(checkout_id, status)"
            )
        db.execute(
            "INSERT OR IGNORE INTO workbench_migrations(name, applied_at) "
            "VALUES ('checkout_lease_v1', ?)",
            (utc_now().isoformat(),),
        )
        for table, columns in AGENT_COLUMN_MIGRATIONS.items():
            existing = {r["name"] for r in self._conn.execute(f"PRAGMA table_info({table})")}
            for name, definition in columns.items():
                if name not in existing:
                    self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
        self._conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_run_session_key "
            "ON agent_runs(session_id, idempotency_key) WHERE idempotency_key IS NOT NULL"
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_run_session_status ON agent_runs(session_id, status)"
        )

    def close(self) -> None:
        if self.db_path != ":memory:":
            try:
                self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except sqlite3.Error:
                pass
        self._conn.close()

    def backup_to(self, db_path: Path) -> None:
        """Write a consistent snapshot, including committed pages still in WAL."""
        with self._lock, closing(sqlite3.connect(db_path)) as destination:
            self._conn.backup(destination)

    def check_integrity(self) -> bool:
        result = self._conn.execute("PRAGMA integrity_check(1)").fetchone()
        return result is not None and result[0] == "ok"

    def subscribe_events(self, callback: EventSubscriber) -> None:
        """Register an in-process listener for committed events."""
        with self._lock:
            self._subscribers.append(callback)

    @contextmanager
    def transaction(self) -> Iterator[_LockedConnection]:
        with self._lock:
            if self._in_tx:
                yield self._conn
                return
            self._in_tx = True
            try:
                self._conn.execute("BEGIN IMMEDIATE;")
                yield self._conn
                self._conn.commit()
                events = self._pending_events
                subscribers = tuple(self._subscribers) if events else ()
            except Exception:
                self._conn.rollback()
                raise
            finally:
                self._pending_events = []
                self._in_tx = False

        # Callbacks may acquire application locks or query the committed rows.
        for event in events:
            for callback in subscribers:
                callback(event)
