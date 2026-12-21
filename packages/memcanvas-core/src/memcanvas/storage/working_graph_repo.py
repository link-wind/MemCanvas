from __future__ import annotations

import json

from memcanvas.domain.errors import (
    NotFoundError,
    RevisionConflictError,
)
from memcanvas.domain.models import (
    Edge,
    Node,
    utc_now,
)

from .canvas_repo import CanvasRepository
from .sqlite_values import _dt_to_iso, _iso_to_dt


class WorkingGraphRepository(CanvasRepository):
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

    def _sync_fts_node(self, node: Node) -> None:
        self._conn.execute(
            "DELETE FROM fts_nodes WHERE canvas_id = ? AND node_id = ?",
            (node.canvas_id, node.id),
        )
        att_tokens = " ".join(f"{a.title} {a.uri} {a.excerpt}" for a in node.attachments).strip()
        indexed_content = f"{node.content}\n{att_tokens}".strip() if att_tokens else node.content
        self._conn.execute(
            """
            INSERT INTO fts_nodes (canvas_id, node_id, title, content, source_ref)
            VALUES (?, ?, ?, ?, ?)
            """,
            (node.canvas_id, node.id, node.title, indexed_content, node.source_ref or ""),
        )
