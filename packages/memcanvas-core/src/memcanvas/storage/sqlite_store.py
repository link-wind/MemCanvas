"""SQLite WAL storage backend with immutable snapshots, FTS5 search, and event bus."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from memcanvas.domain.errors import (
    InvalidReferenceError,
    NotFoundError,
    RevisionConflictError,
    SnapshotInUseError,
)
from memcanvas.domain.models import (
    Attachment,
    Canvas,
    CanvasSnapshot,
    Capsule,
    CapsuleContract,
    CapsuleImport,
    DocChunk,
    Document,
    Edge,
    EventRecord,
    LintWarning,
    Node,
    NodeRef,
    NodeViewState,
    ScopeGrant,
    ScopeRole,
    utc_now,
)
from memcanvas.storage.schema import SCHEMA_SQL

_FTS_TOKEN_RE = re.compile(r"[A-Za-z0-9_\u4e00-\u9fff]+")

EventSubscriber = Callable[[EventRecord], None]


def _dt_to_iso(dt: datetime) -> str:
    return dt.isoformat()


def _iso_to_dt(raw: str | None) -> datetime:
    if not raw or not isinstance(raw, str):
        return utc_now()
    return datetime.fromisoformat(raw)


def _freeze_ref(ref_uri: str, canvas_id: str, version: int) -> str:
    """Pin intra-canvas HEAD refs to the newly created immutable snapshot version."""
    ref = NodeRef.parse(ref_uri)
    if ref.canvas_id == canvas_id and ref.version is None:
        return NodeRef(canvas_id=canvas_id, node_id=ref.node_id, version=version).to_uri()
    return ref.to_uri()


def _sanitize_fts_query(query: str) -> str | None:
    tokens = _FTS_TOKEN_RE.findall(query)
    if not tokens:
        return None
    # Quote each token to prevent FTS5 operator syntax errors and join with OR for recall.
    unique_tokens = list(dict.fromkeys(tokens))[:24]
    return " OR ".join(f'"{tok}"' for tok in unique_tokens)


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


class SQLiteStore:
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
        self._ensure_schema_migrations()
        self._conn.commit()

    def _ensure_schema_migrations(self) -> None:
        """Idempotently add new columns when opening legacy MemCanvas SQLite workspaces."""
        for table in ("working_nodes", "snapshot_nodes"):
            cols = {
                row["name"]
                for row in self._conn.execute(f"PRAGMA table_info({table})").fetchall()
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
        run_cols = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(agent_runs)").fetchall()
        }
        if "session_id" not in run_cols:
            self._conn.execute("ALTER TABLE agent_runs ADD COLUMN session_id TEXT")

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

    # ------------------------------------------------------------------
    # Canvases & Optimistic Concurrency
    # ------------------------------------------------------------------

    def create_canvas(self, canvas: Canvas) -> Canvas:
        with self.transaction():
            self._conn.execute(
                """
                INSERT INTO canvases (
                    id, title, description, working_rev, latest_version,
                    owner_scope, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    canvas.id,
                    canvas.title,
                    canvas.description,
                    canvas.working_rev,
                    canvas.latest_version,
                    canvas.owner_scope,
                    _dt_to_iso(canvas.created_at),
                    _dt_to_iso(canvas.updated_at),
                ),
            )
        return canvas

    def get_canvas(self, canvas_id: str) -> Canvas:
        row = self._conn.execute("SELECT * FROM canvases WHERE id = ?", (canvas_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"Canvas '{canvas_id}' not found", details={"canvas_id": canvas_id})
        return self._row_to_canvas(row)

    def list_canvases(self) -> list[Canvas]:
        rows = self._conn.execute("SELECT * FROM canvases ORDER BY created_at ASC").fetchall()
        return [self._row_to_canvas(r) for r in rows]

    def delete_canvas(self, canvas_id: str) -> dict[str, str]:
        """Safely delete a canvas when unreferenced by active capsules on other canvases."""
        with self.transaction():
            canvas = self.get_canvas(canvas_id)
            all_canvases = self.list_canvases()
            if len(all_canvases) <= 1:
                raise InvalidReferenceError(
                    "Cannot delete the only remaining canvas in the workspace.",
                    details={"canvas_id": canvas_id},
                )

            cap_rows = self._conn.execute(
                "SELECT id FROM capsules WHERE source_canvas_id = ?",
                (canvas_id,),
            ).fetchall()
            cap_ids = [r["id"] for r in cap_rows]
            if cap_ids:
                placeholders = ",".join("?" for _ in cap_ids)
                dependents = self._conn.execute(
                    f"""
                    SELECT ci.target_canvas_id, ci.capsule_id, c.title AS target_title
                    FROM capsule_imports ci
                    JOIN working_nodes wn
                      ON wn.canvas_id = ci.target_canvas_id
                     AND wn.id = ci.target_node_id
                    JOIN canvases c
                      ON c.id = ci.target_canvas_id
                    WHERE ci.capsule_id IN ({placeholders})
                      AND ci.target_canvas_id != ?
                      AND wn.status != 'archived'
                    """,
                    (*cap_ids, canvas_id),
                ).fetchall()
                if dependents:
                    first = dependents[0]
                    raise SnapshotInUseError(
                        f"Cannot delete canvas '{canvas.title}': Capsule '{first['capsule_id']}' "
                        f"is imported by active canvas '{first['target_title']}' "
                        f"({first['target_canvas_id']}). Unmount it first.",
                        details={
                            "canvas_id": canvas_id,
                            "capsule_id": first["capsule_id"],
                            "target_canvas_id": first["target_canvas_id"],
                        },
                    )
                frozen_dependents = self._conn.execute(
                    f"""
                    SELECT sn.canvas_id AS target_canvas_id,
                           sn.version AS target_version,
                           json_extract(sn.metadata_json, '$.capsule_id') AS capsule_id,
                           c.title AS target_title
                    FROM snapshot_nodes sn
                    JOIN canvases c ON c.id = sn.canvas_id
                    WHERE sn.canvas_id != ?
                      AND sn.kind = 'capsule'
                      AND json_extract(sn.metadata_json, '$.capsule_id') IN ({placeholders})
                    LIMIT 1
                    """,
                    (canvas_id, *cap_ids),
                ).fetchone()
                if frozen_dependents is not None:
                    raise SnapshotInUseError(
                        f"Cannot delete canvas '{canvas.title}': Capsule "
                        f"'{frozen_dependents['capsule_id']}' is referenced by frozen snapshot "
                        f"'{frozen_dependents['target_title']}' "
                        f"@v{frozen_dependents['target_version']}.",
                        details={
                            "canvas_id": canvas_id,
                            "capsule_id": frozen_dependents["capsule_id"],
                            "target_canvas_id": frozen_dependents["target_canvas_id"],
                            "target_version": int(frozen_dependents["target_version"]),
                        },
                    )
                self._conn.execute(
                    f"DELETE FROM capsule_imports WHERE capsule_id IN ({placeholders})",
                    cap_ids,
                )
                self._conn.execute("DELETE FROM capsules WHERE source_canvas_id = ?", (canvas_id,))

            self._conn.execute("DELETE FROM snapshots WHERE canvas_id = ?", (canvas_id,))
            self._conn.execute("DELETE FROM fts_nodes WHERE canvas_id = ?", (canvas_id,))
            self._conn.execute("DELETE FROM agent_runs WHERE canvas_id = ?", (canvas_id,))
            self._conn.execute("DELETE FROM agent_sessions WHERE canvas_id = ?", (canvas_id,))
            self._conn.execute("DELETE FROM canvases WHERE id = ?", (canvas_id,))
            return {"canvas_id": canvas.id, "title": canvas.title}

    def bump_working_rev(self, canvas_id: str, expected_rev: int) -> int:
        """Atomically verify expected_rev and increment working_rev inside current transaction."""
        now_iso = _dt_to_iso(utc_now())
        cur = self._conn.execute(
            """
            UPDATE canvases
               SET working_rev = working_rev + 1,
                   updated_at = ?
             WHERE id = ? AND working_rev = ?
            """,
            (now_iso, canvas_id, expected_rev),
        )
        if cur.rowcount == 0:
            canvas = self.get_canvas(canvas_id)
            raise RevisionConflictError(canvas_id, expected_rev, canvas.working_rev)
        return expected_rev + 1

    # ------------------------------------------------------------------
    # Working Tree Nodes & Edges (with synchronized FTS5 index)
    # ------------------------------------------------------------------

    def upsert_working_node(self, node: Node, expected_rev: int) -> tuple[Node, int]:
        saved, new_rev = self.upsert_working_nodes_batch(node.canvas_id, [node], expected_rev)
        return saved[0], new_rev

    def upsert_working_nodes_batch(
        self,
        canvas_id: str,
        nodes: list[Node],
        expected_rev: int,
    ) -> tuple[list[Node], int]:
        with self.transaction():
            new_rev = self.bump_working_rev(canvas_id, expected_rev)
            saved_list: list[Node] = []
            for node in nodes:
                existing = self._conn.execute(
                    "SELECT created_at FROM working_nodes WHERE canvas_id = ? AND id = ?",
                    (canvas_id, node.id),
                ).fetchone()
                created_at = _iso_to_dt(existing["created_at"]) if existing else node.created_at
                updated_at = utc_now()
                saved = node.model_copy(
                    update={
                        "canvas_id": canvas_id,
                        "created_at": created_at,
                        "updated_at": updated_at,
                    }
                )
                self._conn.execute(
                    """
                    INSERT INTO working_nodes (
                        canvas_id, id, kind, title, content, source_ref,
                        status, progress, attachments_json, metadata_json,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(canvas_id, id) DO UPDATE SET
                        kind = excluded.kind,
                        title = excluded.title,
                        content = excluded.content,
                        source_ref = excluded.source_ref,
                        status = excluded.status,
                        progress = excluded.progress,
                        attachments_json = excluded.attachments_json,
                        metadata_json = excluded.metadata_json,
                        updated_at = excluded.updated_at
                    """,
                    (
                        saved.canvas_id,
                        saved.id,
                        saved.kind,
                        saved.title,
                        saved.content,
                        saved.source_ref,
                        saved.status,
                        saved.progress,
                        json.dumps(
                            [a.model_dump(mode="json") for a in saved.attachments],
                            ensure_ascii=False,
                        ),
                        json.dumps(saved.metadata, ensure_ascii=False),
                        _dt_to_iso(saved.created_at),
                        _dt_to_iso(saved.updated_at),
                    ),
                )
                self._sync_fts_node(saved)
                saved_list.append(saved)
        return saved_list, new_rev

    def delete_working_node(self, canvas_id: str, node_id: str, expected_rev: int) -> int:
        with self.transaction():
            new_rev = self.bump_working_rev(canvas_id, expected_rev)
            cur = self._conn.execute(
                "DELETE FROM working_nodes WHERE canvas_id = ? AND id = ?",
                (canvas_id, node_id),
            )
            if cur.rowcount == 0:
                raise NotFoundError(
                    f"Node '{node_id}' not found in canvas '{canvas_id}'",
                    details={"canvas_id": canvas_id, "node_id": node_id},
                )
            self._conn.execute(
                "DELETE FROM capsule_imports WHERE target_canvas_id = ? AND target_node_id = ?",
                (canvas_id, node_id),
            )
            self._conn.execute(
                "DELETE FROM fts_nodes WHERE canvas_id = ? AND node_id = ?",
                (canvas_id, node_id),
            )
        return new_rev

    def get_working_node(self, canvas_id: str, node_id: str) -> Node:
        row = self._conn.execute(
            "SELECT * FROM working_nodes WHERE canvas_id = ? AND id = ?",
            (canvas_id, node_id),
        ).fetchone()
        if row is None:
            raise NotFoundError(
                f"Node '{node_id}' not found in canvas '{canvas_id}'",
                details={"canvas_id": canvas_id, "node_id": node_id},
            )
        return self._row_to_node(row)

    def list_working_nodes(self, canvas_id: str) -> list[Node]:
        rows = self._conn.execute(
            "SELECT * FROM working_nodes WHERE canvas_id = ? ORDER BY created_at ASC, id ASC",
            (canvas_id,),
        ).fetchall()
        return [self._row_to_node(r) for r in rows]

    def upsert_working_edge(self, edge: Edge, expected_rev: int) -> tuple[Edge, int]:
        saved, new_rev = self.upsert_working_edges_batch(edge.canvas_id, [edge], expected_rev)
        return saved[0], new_rev

    def upsert_working_edges_batch(
        self,
        canvas_id: str,
        edges: list[Edge],
        expected_rev: int,
    ) -> tuple[list[Edge], int]:
        with self.transaction():
            new_rev = self.bump_working_rev(canvas_id, expected_rev)
            for edge in edges:
                self._conn.execute(
                    """
                    INSERT INTO working_edges (
                        canvas_id, id, src_ref, dst_ref, relation, status, rationale, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(canvas_id, id) DO UPDATE SET
                        src_ref = excluded.src_ref,
                        dst_ref = excluded.dst_ref,
                        relation = excluded.relation,
                        status = excluded.status,
                        rationale = excluded.rationale
                    """,
                    (
                        canvas_id,
                        edge.id,
                        edge.src_ref,
                        edge.dst_ref,
                        edge.relation,
                        edge.status,
                        edge.rationale,
                        _dt_to_iso(edge.created_at),
                    ),
                )
        return edges, new_rev

    def mutate_working_graph_batch(
        self,
        canvas_id: str,
        nodes: list[Node],
        edges: list[Edge],
        expected_rev: int,
    ) -> tuple[list[Node], list[Edge], int]:
        """Atomically persist both nodes (upserts/archives) and edges in a single SQLite tx."""
        if not nodes and not edges:
            canvas = self.get_canvas(canvas_id)
            if canvas.working_rev != expected_rev:
                raise RevisionConflictError(canvas_id, expected_rev, canvas.working_rev)
            return [], [], canvas.working_rev

        with self.transaction():
            new_rev = self.bump_working_rev(canvas_id, expected_rev)
            saved_nodes: list[Node] = []
            for node in nodes:
                existing = self._conn.execute(
                    "SELECT created_at FROM working_nodes WHERE canvas_id = ? AND id = ?",
                    (canvas_id, node.id),
                ).fetchone()
                created_at = _iso_to_dt(existing["created_at"]) if existing else node.created_at
                updated_at = utc_now()
                saved = node.model_copy(
                    update={
                        "canvas_id": canvas_id,
                        "created_at": created_at,
                        "updated_at": updated_at,
                    }
                )
                self._conn.execute(
                    """
                    INSERT INTO working_nodes (
                        canvas_id, id, kind, title, content, source_ref,
                        status, progress, attachments_json, metadata_json,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(canvas_id, id) DO UPDATE SET
                        kind = excluded.kind,
                        title = excluded.title,
                        content = excluded.content,
                        source_ref = excluded.source_ref,
                        status = excluded.status,
                        progress = excluded.progress,
                        attachments_json = excluded.attachments_json,
                        metadata_json = excluded.metadata_json,
                        updated_at = excluded.updated_at
                    """,
                    (
                        saved.canvas_id,
                        saved.id,
                        saved.kind,
                        saved.title,
                        saved.content,
                        saved.source_ref,
                        saved.status,
                        saved.progress,
                        json.dumps(
                            [a.model_dump(mode="json") for a in saved.attachments],
                            ensure_ascii=False,
                        ),
                        json.dumps(saved.metadata, ensure_ascii=False),
                        _dt_to_iso(saved.created_at),
                        _dt_to_iso(saved.updated_at),
                    ),
                )
                self._sync_fts_node(saved)
                saved_nodes.append(saved)

            for edge in edges:
                self._conn.execute(
                    """
                    INSERT INTO working_edges (
                        canvas_id, id, src_ref, dst_ref, relation, status, rationale, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(canvas_id, id) DO UPDATE SET
                        src_ref = excluded.src_ref,
                        dst_ref = excluded.dst_ref,
                        relation = excluded.relation,
                        status = excluded.status,
                        rationale = excluded.rationale
                    """,
                    (
                        canvas_id,
                        edge.id,
                        edge.src_ref,
                        edge.dst_ref,
                        edge.relation,
                        edge.status,
                        edge.rationale,
                        _dt_to_iso(edge.created_at),
                    ),
                )
        return saved_nodes, edges, new_rev

    def list_working_edges(self, canvas_id: str) -> list[Edge]:
        rows = self._conn.execute(
            "SELECT * FROM working_edges WHERE canvas_id = ? ORDER BY created_at ASC, id ASC",
            (canvas_id,),
        ).fetchall()
        return [self._row_to_edge(r) for r in rows]

    def _sync_fts_node(self, node: Node) -> None:
        self._conn.execute(
            "DELETE FROM fts_nodes WHERE canvas_id = ? AND node_id = ?",
            (node.canvas_id, node.id),
        )
        att_tokens = " ".join(
            f"{a.title} {a.uri} {a.excerpt}" for a in node.attachments
        ).strip()
        indexed_content = f"{node.content}\n{att_tokens}".strip() if att_tokens else node.content
        self._conn.execute(
            """
            INSERT INTO fts_nodes (canvas_id, node_id, title, content, source_ref)
            VALUES (?, ?, ?, ?, ?)
            """,
            (node.canvas_id, node.id, node.title, indexed_content, node.source_ref or ""),
        )

    def search_working_nodes(
        self,
        query: str,
        canvas_ids: list[str],
        limit: int = 20,
    ) -> list[tuple[Node, float]]:
        """BM25 full-text search across authorized canvases (higher score = better match)."""
        if not canvas_ids:
            return []
        fts_query = _sanitize_fts_query(query)
        if fts_query is None:
            return []
        placeholders = ",".join("?" for _ in canvas_ids)
        sql = f"""
            SELECT wn.*, bm25(fts_nodes) AS rank_score
              FROM fts_nodes
              JOIN working_nodes wn
                ON wn.canvas_id = fts_nodes.canvas_id AND wn.id = fts_nodes.node_id
             WHERE fts_nodes MATCH ?
               AND fts_nodes.canvas_id IN ({placeholders})
             ORDER BY rank_score ASC
             LIMIT ?
        """
        rows = self._conn.execute(sql, [fts_query, *canvas_ids, limit]).fetchall()
        # SQLite bm25() returns negative values where more negative = better match.
        return [(self._row_to_node(r), float(-r["rank_score"])) for r in rows]

    # ------------------------------------------------------------------
    # Immutable Snapshots
    # ------------------------------------------------------------------

    def commit_snapshot(
        self,
        canvas_id: str,
        expected_rev: int,
        commit_msg: str = "",
    ) -> tuple[CanvasSnapshot, int]:
        """Freeze the working tree into an immutable version snapshot."""
        with self.transaction():
            canvas = self.get_canvas(canvas_id)
            if canvas.working_rev != expected_rev:
                raise RevisionConflictError(canvas_id, expected_rev, canvas.working_rev)

            new_version = canvas.latest_version + 1
            parent_version = canvas.latest_version if canvas.latest_version > 0 else None
            new_rev = canvas.working_rev + 1
            now = utc_now()
            now_iso = _dt_to_iso(now)

            self._conn.execute(
                """
                UPDATE canvases
                   SET working_rev = ?,
                       latest_version = ?,
                       updated_at = ?
                 WHERE id = ? AND working_rev = ?
                """,
                (new_rev, new_version, now_iso, canvas_id, expected_rev),
            )
            self._conn.execute(
                """
                INSERT INTO snapshots (canvas_id, version, parent_version, commit_msg, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (canvas_id, new_version, parent_version, commit_msg, now_iso),
            )

            nodes = self.list_working_nodes(canvas_id)
            for node in nodes:
                self._conn.execute(
                    """
                    INSERT INTO snapshot_nodes (
                        canvas_id, version, id, kind, title, content, source_ref,
                        status, progress, attachments_json, metadata_json,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        canvas_id,
                        new_version,
                        node.id,
                        node.kind,
                        node.title,
                        node.content,
                        node.source_ref,
                        node.status,
                        node.progress,
                        json.dumps(
                            [a.model_dump(mode="json") for a in node.attachments],
                            ensure_ascii=False,
                        ),
                        json.dumps(node.metadata, ensure_ascii=False),
                        _dt_to_iso(node.created_at),
                        _dt_to_iso(node.updated_at),
                    ),
                )

            frozen_edges: list[Edge] = []
            for edge in self.list_working_edges(canvas_id):
                frozen = edge.model_copy(
                    update={
                        "src_ref": _freeze_ref(edge.src_ref, canvas_id, new_version),
                        "dst_ref": _freeze_ref(edge.dst_ref, canvas_id, new_version),
                    }
                )
                frozen_edges.append(frozen)
                self._conn.execute(
                    """
                    INSERT INTO snapshot_edges (
                        canvas_id, version, id, src_ref, dst_ref,
                        relation, status, rationale, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        canvas_id,
                        new_version,
                        frozen.id,
                        frozen.src_ref,
                        frozen.dst_ref,
                        frozen.relation,
                        frozen.status,
                        frozen.rationale,
                        _dt_to_iso(frozen.created_at),
                    ),
                )

            snapshot = CanvasSnapshot(
                canvas_id=canvas_id,
                version=new_version,
                parent_version=parent_version,
                commit_msg=commit_msg,
                created_at=now,
                nodes=nodes,
                edges=frozen_edges,
            )
        return snapshot, new_rev

    def get_snapshot(self, canvas_id: str, version: int) -> CanvasSnapshot:
        row = self._conn.execute(
            "SELECT * FROM snapshots WHERE canvas_id = ? AND version = ?",
            (canvas_id, version),
        ).fetchone()
        if row is None:
            raise NotFoundError(
                f"Snapshot '{canvas_id}@v{version}' not found",
                details={"canvas_id": canvas_id, "version": version},
            )
        node_rows = self._conn.execute(
            """
            SELECT * FROM snapshot_nodes
             WHERE canvas_id = ? AND version = ?
             ORDER BY created_at ASC, id ASC
            """,
            (canvas_id, version),
        ).fetchall()
        edge_rows = self._conn.execute(
            """
            SELECT * FROM snapshot_edges
             WHERE canvas_id = ? AND version = ?
             ORDER BY created_at ASC, id ASC
            """,
            (canvas_id, version),
        ).fetchall()
        return CanvasSnapshot(
            canvas_id=row["canvas_id"],
            version=row["version"],
            parent_version=row["parent_version"],
            commit_msg=row["commit_msg"],
            created_at=_iso_to_dt(row["created_at"]),
            nodes=[self._row_to_node(r) for r in node_rows],
            edges=[self._row_to_edge(r) for r in edge_rows],
        )

    def list_snapshots(self, canvas_id: str) -> list[CanvasSnapshot]:
        """Return all immutable snapshots for a canvas ordered from v1 to latest."""
        rows = self._conn.execute(
            """
            SELECT version FROM snapshots
             WHERE canvas_id = ?
             ORDER BY version ASC
            """,
            (canvas_id,),
        ).fetchall()
        return [self.get_snapshot(canvas_id, int(r["version"])) for r in rows]

    def get_snapshot_node(self, canvas_id: str, version: int, node_id: str) -> Node:
        row = self._conn.execute(
            """
            SELECT * FROM snapshot_nodes
             WHERE canvas_id = ? AND version = ? AND id = ?
            """,
            (canvas_id, version, node_id),
        ).fetchone()
        if row is None:
            raise NotFoundError(
                f"Node '{canvas_id}@v{version}:{node_id}' not found",
                details={"canvas_id": canvas_id, "version": version, "node_id": node_id},
            )
        return self._row_to_node(row)

    def delete_snapshot(self, canvas_id: str, version: int) -> None:
        """Delete an immutable snapshot only if no capsules reference it."""
        with self.transaction():
            ref_row = self._conn.execute(
                """
                SELECT id FROM capsules
                 WHERE source_canvas_id = ? AND source_version = ?
                 LIMIT 1
                """,
                (canvas_id, version),
            ).fetchone()
            if ref_row is not None:
                raise SnapshotInUseError(
                    f"Cannot delete snapshot '{canvas_id}@v{version}': "
                    f"referenced by capsule '{ref_row['id']}'",
                    details={
                        "canvas_id": canvas_id,
                        "version": version,
                        "capsule_id": ref_row["id"],
                    },
                )
            cur = self._conn.execute(
                "DELETE FROM snapshots WHERE canvas_id = ? AND version = ?",
                (canvas_id, version),
            )
            if cur.rowcount == 0:
                raise NotFoundError(
                    f"Snapshot '{canvas_id}@v{version}' not found",
                    details={"canvas_id": canvas_id, "version": version},
                )

    def resolve_node_ref(self, ref_uri: str) -> Node:
        ref = NodeRef.parse(ref_uri)
        if ref.version is None:
            return self.get_working_node(ref.canvas_id, ref.node_id)
        return self.get_snapshot_node(ref.canvas_id, ref.version, ref.node_id)

    # ------------------------------------------------------------------
    # Capsules & Containment Graph
    # ------------------------------------------------------------------

    def save_capsule(self, capsule: Capsule) -> Capsule:
        with self.transaction():
            self._conn.execute(
                """
                INSERT INTO capsules (
                    id, source_canvas_id, source_version, contract_json,
                    lint_warnings_json, system_caveat_refs_json, detail_index_json,
                    node_stats_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    capsule.id,
                    capsule.source_canvas_id,
                    capsule.source_version,
                    capsule.contract.model_dump_json(),
                    json.dumps([w.model_dump() for w in capsule.lint_warnings], ensure_ascii=False),
                    json.dumps(capsule.system_caveat_refs, ensure_ascii=False),
                    json.dumps(capsule.detail_index, ensure_ascii=False),
                    json.dumps(capsule.node_stats, ensure_ascii=False),
                    _dt_to_iso(capsule.created_at),
                ),
            )
        return capsule

    def get_capsule(self, capsule_id: str) -> Capsule:
        row = self._conn.execute("SELECT * FROM capsules WHERE id = ?", (capsule_id,)).fetchone()
        if row is None:
            raise NotFoundError(
                f"Capsule '{capsule_id}' not found", details={"capsule_id": capsule_id}
            )
        return self._row_to_capsule(row)

    def list_capsules(self, source_canvas_id: str | None = None) -> list[Capsule]:
        if source_canvas_id is None:
            rows = self._conn.execute("SELECT * FROM capsules ORDER BY created_at ASC").fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM capsules WHERE source_canvas_id = ? ORDER BY source_version ASC",
                (source_canvas_id,),
            ).fetchall()
        return [self._row_to_capsule(r) for r in rows]

    def record_capsule_import(self, imp: CapsuleImport) -> CapsuleImport:
        with self.transaction():
            self._conn.execute(
                """
                INSERT INTO capsule_imports (
                    target_canvas_id, target_node_id, capsule_id, created_at
                ) VALUES (?, ?, ?, ?)
                ON CONFLICT(target_canvas_id, target_node_id) DO UPDATE SET
                    capsule_id = excluded.capsule_id,
                    created_at = excluded.created_at
                """,
                (
                    imp.target_canvas_id,
                    imp.target_node_id,
                    imp.capsule_id,
                    _dt_to_iso(imp.created_at),
                ),
            )
        return imp

    def list_canvas_imports(self, target_canvas_id: str) -> list[CapsuleImport]:
        rows = self._conn.execute(
            """
            SELECT ci.* FROM capsule_imports ci
              JOIN working_nodes wn
                ON wn.canvas_id = ci.target_canvas_id
               AND wn.id = ci.target_node_id
             WHERE ci.target_canvas_id = ?
               AND wn.status != 'archived'
             ORDER BY ci.created_at ASC
            """,
            (target_canvas_id,),
        ).fetchall()
        return [
            CapsuleImport(
                target_canvas_id=r["target_canvas_id"],
                target_node_id=r["target_node_id"],
                capsule_id=r["capsule_id"],
                created_at=_iso_to_dt(r["created_at"]),
            )
            for r in rows
        ]

    def list_containment_pairs(self) -> list[tuple[str, str]]:
        """Return (container_canvas_id, contained_source_canvas_id) pairs across active imports."""
        return [(c, s) for c, s, _ in self.list_import_edges()]

    def list_import_edges(self) -> list[tuple[str, str, int]]:
        """Return (container_canvas_id, source_canvas_id, source_version) across active imports."""
        rows = self._conn.execute(
            """
            SELECT ci.target_canvas_id AS container_id,
                   c.source_canvas_id AS contained_id,
                   c.source_version AS source_version
              FROM capsule_imports ci
              JOIN capsules c ON c.id = ci.capsule_id
              JOIN working_nodes wn
                ON wn.canvas_id = ci.target_canvas_id
               AND wn.id = ci.target_node_id
             WHERE wn.status != 'archived'
            """
        ).fetchall()
        return [(r["container_id"], r["contained_id"], int(r["source_version"])) for r in rows]

    def list_active_hierarchy_edges(self) -> list[dict[str, Any]]:
        """Return active container->source_canvas containment links for sidebar hierarchy."""
        rows = self._conn.execute(
            """
            SELECT ci.target_canvas_id AS container_canvas_id,
                   c.source_canvas_id AS source_canvas_id,
                   ci.capsule_id AS capsule_id,
                   c.source_version AS source_version,
                   ci.target_node_id AS target_node_id
              FROM capsule_imports ci
              JOIN capsules c ON c.id = ci.capsule_id
              JOIN working_nodes wn
                ON wn.canvas_id = ci.target_canvas_id
               AND wn.id = ci.target_node_id
             WHERE wn.status != 'archived'
             ORDER BY ci.created_at ASC, ci.target_node_id ASC
            """
        ).fetchall()
        return [
            {
                "container_canvas_id": r["container_canvas_id"],
                "source_canvas_id": r["source_canvas_id"],
                "capsule_id": r["capsule_id"],
                "source_version": int(r["source_version"]),
                "target_node_id": r["target_node_id"],
            }
            for r in rows
        ]

    def list_canvas_stats(self) -> dict[str, dict[str, int]]:
        """Return active node, capsule node, and edge counts keyed by canvas_id."""
        stats: dict[str, dict[str, int]] = {}
        node_rows = self._conn.execute(
            """
            SELECT canvas_id,
                   COUNT(*) AS active_node_count,
                   SUM(CASE WHEN kind = 'capsule' THEN 1 ELSE 0 END) AS capsule_node_count
              FROM working_nodes
             WHERE status != 'archived'
             GROUP BY canvas_id
            """
        ).fetchall()
        for r in node_rows:
            stats[r["canvas_id"]] = {
                "active_node_count": int(r["active_node_count"] or 0),
                "capsule_node_count": int(r["capsule_node_count"] or 0),
                "active_edge_count": 0,
            }
        edge_rows = self._conn.execute(
            """
            SELECT canvas_id, COUNT(*) AS active_edge_count
              FROM working_edges
             WHERE status = 'active'
             GROUP BY canvas_id
            """
        ).fetchall()
        for r in edge_rows:
            entry = stats.setdefault(
                r["canvas_id"],
                {"active_node_count": 0, "capsule_node_count": 0, "active_edge_count": 0},
            )
            entry["active_edge_count"] = int(r["active_edge_count"] or 0)
        return stats

    # ------------------------------------------------------------------
    # Scope Grants
    # ------------------------------------------------------------------

    def grant_scope(self, grant: ScopeGrant) -> ScopeGrant:
        with self.transaction():
            self._conn.execute(
                """
                INSERT INTO scope_grants (agent_id, canvas_id, role, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(agent_id, canvas_id) DO UPDATE SET role = excluded.role
                """,
                (grant.agent_id, grant.canvas_id, grant.role, _dt_to_iso(grant.created_at)),
            )
        return grant

    def get_scope_role(self, agent_id: str, canvas_id: str) -> ScopeRole | None:
        row = self._conn.execute(
            "SELECT role FROM scope_grants WHERE agent_id = ? AND canvas_id = ?",
            (agent_id, canvas_id),
        ).fetchone()
        return row["role"] if row is not None else None

    def list_accessible_canvas_ids(self, agent_id: str) -> list[str]:
        rows = self._conn.execute(
            "SELECT canvas_id FROM scope_grants WHERE agent_id = ? ORDER BY canvas_id ASC",
            (agent_id,),
        ).fetchall()
        return [r["canvas_id"] for r in rows]

    # ------------------------------------------------------------------
    # Isolated UI View State (never modifies semantic working_rev!)
    # ------------------------------------------------------------------

    def upsert_view_state(self, view: NodeViewState) -> NodeViewState:
        with self.transaction():
            self._conn.execute(
                """
                INSERT INTO canvas_view_state (
                    canvas_id, node_id, x, y, width, height,
                    collapsed, pinned_by_user, pinned_to_context, color
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(canvas_id, node_id) DO UPDATE SET
                    x = excluded.x,
                    y = excluded.y,
                    width = excluded.width,
                    height = excluded.height,
                    collapsed = excluded.collapsed,
                    pinned_by_user = excluded.pinned_by_user,
                    pinned_to_context = excluded.pinned_to_context,
                    color = excluded.color
                """,
                (
                    view.canvas_id,
                    view.node_id,
                    view.x,
                    view.y,
                    view.width,
                    view.height,
                    int(view.collapsed),
                    int(view.pinned_by_user),
                    int(view.pinned_to_context),
                    view.color,
                ),
            )
        return view

    def list_view_states(self, canvas_id: str) -> list[NodeViewState]:
        rows = self._conn.execute(
            "SELECT * FROM canvas_view_state WHERE canvas_id = ?", (canvas_id,)
        ).fetchall()
        return [
            NodeViewState(
                canvas_id=r["canvas_id"],
                node_id=r["node_id"],
                x=r["x"],
                y=r["y"],
                width=r["width"],
                height=r["height"],
                collapsed=bool(r["collapsed"]),
                pinned_by_user=bool(r["pinned_by_user"]),
                pinned_to_context=bool(r["pinned_to_context"])
                if "pinned_to_context" in r.keys()
                else False,
                color=r["color"],
            )
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Append-Only Events & Telemetry
    # ------------------------------------------------------------------

    def append_event(self, event: EventRecord) -> EventRecord:
        with self.transaction():
            cur = self._conn.execute(
                """
                INSERT INTO events (
                    run_id, event_type, actor_id, canvas_id,
                    payload_json, token_in, token_out, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.run_id,
                    event.event_type,
                    event.actor_id,
                    event.canvas_id,
                    json.dumps(event.payload, ensure_ascii=False),
                    event.token_in,
                    event.token_out,
                    _dt_to_iso(event.created_at),
                ),
            )
            saved = event.model_copy(update={"seq": cur.lastrowid})
            if self._subscribers:
                self._pending_events.append(saved)
        return saved

    def latest_event_seq(self) -> int:
        row = self._conn.execute("SELECT COALESCE(MAX(seq), 0) AS seq FROM events").fetchone()
        assert row is not None
        return int(row["seq"])

    def list_events(
        self,
        *,
        canvas_id: str | None = None,
        run_id: str | None = None,
        since_seq: int = 0,
        limit: int | None = None,
    ) -> list[EventRecord]:
        clauses = ["seq > ?"]
        params: list[Any] = [since_seq]
        if canvas_id is not None:
            clauses.append("canvas_id = ?")
            params.append(canvas_id)
        if run_id is not None:
            clauses.append("run_id = ?")
            params.append(run_id)
        sql = f"SELECT * FROM events WHERE {' AND '.join(clauses)} ORDER BY seq ASC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        rows = self._conn.execute(sql, params).fetchall()
        return [
            EventRecord(
                seq=r["seq"],
                run_id=r["run_id"],
                event_type=r["event_type"],
                actor_id=r["actor_id"],
                canvas_id=r["canvas_id"],
                payload=json.loads(r["payload_json"]),
                token_in=r["token_in"],
                token_out=r["token_out"],
                created_at=_iso_to_dt(r["created_at"]),
            )
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Local Literature Corpus (Documents, Chunks, FTS5 Search & Provenance)
    # ------------------------------------------------------------------

    def save_document(self, doc: Document, chunks: list[DocChunk]) -> Document:
        with self.transaction():
            self._conn.execute(
                """
                INSERT INTO documents (
                    id, title, authors_json, source_type, source_uri,
                    file_path, page_count, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title = excluded.title,
                    authors_json = excluded.authors_json,
                    source_type = excluded.source_type,
                    source_uri = excluded.source_uri,
                    file_path = excluded.file_path,
                    page_count = excluded.page_count,
                    metadata_json = excluded.metadata_json
                """,
                (
                    doc.id,
                    doc.title,
                    json.dumps(doc.authors, ensure_ascii=False),
                    doc.source_type,
                    doc.source_uri,
                    doc.file_path,
                    doc.page_count,
                    json.dumps(doc.metadata, ensure_ascii=False),
                    _dt_to_iso(doc.created_at),
                ),
            )
            self._conn.execute("DELETE FROM doc_chunks WHERE doc_id = ?", (doc.id,))
            self._conn.execute("DELETE FROM fts_chunks WHERE doc_id = ?", (doc.id,))
            for seq_order, ch in enumerate(chunks):
                self._conn.execute(
                    """
                    INSERT INTO doc_chunks (
                        doc_id, chunk_id, page_no, section, text, token_count, seq_order
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        doc.id,
                        ch.chunk_id,
                        ch.page_no,
                        ch.section,
                        ch.text,
                        ch.token_count,
                        seq_order,
                    ),
                )
                self._conn.execute(
                    """
                    INSERT INTO fts_chunks (doc_id, chunk_id, section, text)
                    VALUES (?, ?, ?, ?)
                    """,
                    (doc.id, ch.chunk_id, ch.section, ch.text),
                )
        return doc

    def has_indexed_documents(self) -> bool:
        return self._conn.execute("SELECT 1 FROM doc_chunks LIMIT 1").fetchone() is not None

    def list_documents(self) -> list[Document]:
        rows = self._conn.execute("SELECT * FROM documents ORDER BY created_at DESC").fetchall()
        return [self._row_to_document(r) for r in rows]

    def get_document(self, doc_id: str) -> Document:
        row = self._conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"Document '{doc_id}' not found", details={"doc_id": doc_id})
        return self._row_to_document(row)

    def list_doc_chunks(self, doc_id: str) -> list[DocChunk]:
        rows = self._conn.execute(
            "SELECT * FROM doc_chunks WHERE doc_id = ? ORDER BY seq_order ASC",
            (doc_id,),
        ).fetchall()
        return [self._row_to_chunk(r) for r in rows]

    def search_doc_chunks(
        self,
        query: str,
        *,
        doc_ids: list[str] | None = None,
        limit: int = 12,
    ) -> list[tuple[Document, DocChunk, float]]:
        fts_query = _sanitize_fts_query(query)
        if fts_query is None:
            return []
        params: list[Any] = [fts_query]
        doc_filter = ""
        if doc_ids:
            placeholders = ",".join("?" for _ in doc_ids)
            doc_filter = f" AND fts_chunks.doc_id IN ({placeholders})"
            params.extend(doc_ids)
        params.append(limit)
        sql = f"""
            SELECT dc.*, bm25(fts_chunks) AS rank_score
              FROM fts_chunks
              JOIN doc_chunks dc
                ON dc.doc_id = fts_chunks.doc_id AND dc.chunk_id = fts_chunks.chunk_id
             WHERE fts_chunks MATCH ? {doc_filter}
             ORDER BY rank_score ASC
             LIMIT ?
        """
        rows = self._conn.execute(sql, params).fetchall()
        doc_cache: dict[str, Document] = {}
        results: list[tuple[Document, DocChunk, float]] = []
        for r in rows:
            did = r["doc_id"]
            if did not in doc_cache:
                doc_cache[did] = self.get_document(did)
            results.append((doc_cache[did], self._row_to_chunk(r), float(-r["rank_score"])))
        return results

    def resolve_source_ref(
        self,
        source_ref: str,
    ) -> tuple[Document, DocChunk, list[DocChunk]] | None:
        """Resolve `doc_id#chunk_id` (or normalized arXiv/paper prefix) into chunk + context."""
        raw = source_ref.strip()
        if not raw:
            return None
        doc_part, _, chunk_part = raw.partition("#")
        doc_part = doc_part.strip()
        chunk_part = chunk_part.strip()

        candidates = [doc_part, doc_part.replace(":", "_").replace(".", "_")]
        doc: Document | None = None
        for cand in candidates:
            row = self._conn.execute("SELECT * FROM documents WHERE id = ?", (cand,)).fetchone()
            if row is not None:
                doc = self._row_to_document(row)
                break
        if doc is None:
            return None

        chunks = self.list_doc_chunks(doc.id)
        if not chunks:
            return None

        target_idx = 0
        if chunk_part:
            for idx, ch in enumerate(chunks):
                if ch.chunk_id == chunk_part or chunk_part.lower() in ch.section.lower():
                    target_idx = idx
                    break
        lo = max(0, target_idx - 1)
        hi = min(len(chunks), target_idx + 2)
        return doc, chunks[target_idx], chunks[lo:hi]

    # ------------------------------------------------------------------
    # Row Mappers
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_document(row: sqlite3.Row) -> Document:
        return Document(
            id=row["id"],
            title=row["title"],
            authors=json.loads(row["authors_json"]),
            source_type=row["source_type"],
            source_uri=row["source_uri"],
            file_path=row["file_path"],
            page_count=row["page_count"],
            metadata=json.loads(row["metadata_json"]),
            created_at=_iso_to_dt(row["created_at"]),
        )

    @staticmethod
    def _row_to_chunk(row: sqlite3.Row) -> DocChunk:
        return DocChunk(
            doc_id=row["doc_id"],
            chunk_id=row["chunk_id"],
            page_no=row["page_no"],
            section=row["section"],
            text=row["text"],
            token_count=row["token_count"],
        )

    @staticmethod
    def _row_to_canvas(row: sqlite3.Row) -> Canvas:
        return Canvas(
            id=row["id"],
            title=row["title"],
            description=row["description"],
            working_rev=row["working_rev"],
            latest_version=row["latest_version"],
            owner_scope=row["owner_scope"],
            created_at=_iso_to_dt(row["created_at"]),
            updated_at=_iso_to_dt(row["updated_at"]),
        )

    @staticmethod
    def _row_to_node(row: sqlite3.Row) -> Node:
        keys = set(row.keys())
        raw_att = row["attachments_json"] if "attachments_json" in keys else "[]"
        attachments = [Attachment.model_validate(item) for item in json.loads(raw_att or "[]")]
        progress = row["progress"] if "progress" in keys else None
        return Node(
            id=row["id"],
            canvas_id=row["canvas_id"],
            kind=row["kind"],
            title=row["title"],
            content=row["content"],
            source_ref=row["source_ref"],
            status=row["status"],
            progress=progress,
            attachments=attachments,
            metadata=json.loads(row["metadata_json"]),
            created_at=_iso_to_dt(row["created_at"]),
            updated_at=_iso_to_dt(row["updated_at"]),
        )

    @staticmethod
    def _row_to_edge(row: sqlite3.Row) -> Edge:
        return Edge(
            id=row["id"],
            canvas_id=row["canvas_id"],
            src_ref=row["src_ref"],
            dst_ref=row["dst_ref"],
            relation=row["relation"],
            status=row["status"],
            rationale=row["rationale"],
            created_at=_iso_to_dt(row["created_at"]),
        )

    @staticmethod
    def _row_to_capsule(row: sqlite3.Row) -> Capsule:
        return Capsule(
            id=row["id"],
            source_canvas_id=row["source_canvas_id"],
            source_version=row["source_version"],
            contract=CapsuleContract.model_validate_json(row["contract_json"]),
            lint_warnings=[
                LintWarning.model_validate(w) for w in json.loads(row["lint_warnings_json"])
            ],
            system_caveat_refs=json.loads(row["system_caveat_refs_json"]),
            detail_index=json.loads(row["detail_index_json"]),
            node_stats=json.loads(row["node_stats_json"]),
            created_at=_iso_to_dt(row["created_at"]),
        )
