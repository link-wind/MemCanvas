from __future__ import annotations

import json
from typing import Any

from memcanvas.domain.models import (
    EventRecord,
    NodeViewState,
    ScopeGrant,
    ScopeRole,
)

from .sqlite_connection import SQLiteConnection
from .sqlite_values import _dt_to_iso, _iso_to_dt


class WorkspaceRepository(SQLiteConnection):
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
