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
)
from memcanvas.storage.project_repo import migrate_projects
from memcanvas.storage.schema import (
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
        self._before_canvas_delete_hooks: list[Callable[[str], None]] = []
        self._after_canvas_delete_hooks: list[Callable[[str], None]] = []
        self._proposal_decision_hooks: list[Callable[[str, str, str], None]] = []
        self._approval_checker: Callable[[str, str, str], bool] | None = None
        self._pending_events: list[EventRecord] = []
        self._in_tx = False
        try:
            self._init_db()
        except Exception:
            self._conn.close()
            raise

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
                for statement in FORGOTTEN_MEMORY_SQL + MEMORY_GOVERNANCE_SQL:
                    self._conn.execute(statement)
                migrate_projects(self._conn, self.db_path)
        finally:
            self._conn.execute("PRAGMA legacy_alter_table = OFF;")
            self._conn.execute("PRAGMA foreign_keys = ON;")

    def register_before_canvas_delete(self, callback: Callable[[str], None]) -> None:
        self._before_canvas_delete_hooks.append(callback)

    def register_after_canvas_delete(self, callback: Callable[[str], None]) -> None:
        self._after_canvas_delete_hooks.append(callback)

    def register_proposal_decision(self, callback: Callable[[str, str, str], None]) -> None:
        self._proposal_decision_hooks.append(callback)

    def set_approval_checker(
        self, checker: Callable[[str, str, str], bool] | None
    ) -> None:
        self._approval_checker = checker

    def _ensure_schema_migrations(self) -> None:
        """Idempotently add new columns when opening legacy MemCanvas SQLite workspaces."""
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
