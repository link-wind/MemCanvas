from __future__ import annotations

import json
import sqlite3

from memcanvas.domain.errors import NotFoundError
from memcanvas.domain.models import (
    Attachment,
    Edge,
    Node,
    NodeRef,
)

from .canvas_repo import CanvasRepository
from .sqlite_values import _iso_to_dt, _sanitize_fts_query


class GraphReadRepository(CanvasRepository):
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

    # Keep the editable working tree intact. Retrieval must fail closed for dangling,
    # foreign or unreviewed provenance, even if a legacy node was marked active.
    _CURRENT_NODE = """
        AND NOT coalesce(json_extract(wn.metadata_json,'$.superseded'),0)
        AND json_extract(wn.metadata_json,'$.superseded_by') IS NULL
        AND NOT EXISTS (
            SELECT 1 FROM working_edges we WHERE we.canvas_id=wn.canvas_id
              AND we.status='active' AND we.relation='supersedes'
              AND we.dst_ref=wn.canvas_id || '@HEAD:' || wn.id
        )
    """

    def record_approved_source(
        self, canvas_id: str, source_id: str, accepted_node_id: str | None = None
    ) -> None:
        """Record an approved candidate provenance entry inside memory.db."""
        with self.transaction():
            self._conn.execute(
                """INSERT INTO approved_memory_sources (canvas_id, id, accepted_node_id)
                VALUES (?, ?, ?)
                ON CONFLICT(canvas_id, id) DO UPDATE SET
                    accepted_node_id = excluded.accepted_node_id""",
                (canvas_id, source_id, accepted_node_id),
            )

    def accepted_source(self, node: Node) -> bool:
        if "candidate_id" not in node.metadata:
            return True
        source = node.metadata["candidate_id"]
        if not isinstance(source, str):
            return False
        checker = getattr(self, "_approval_checker", None)
        if checker is not None:
            return bool(checker(node.canvas_id, source, node.id))
        return (
            self._conn.execute(
                "SELECT 1 FROM approved_memory_sources WHERE canvas_id=? AND id=? "
                "AND (accepted_node_id IS NULL OR accepted_node_id=?)",
                (node.canvas_id, source, node.id),
            ).fetchone()
            is not None
        )

    def context_nodes(self, canvas_id: str) -> list[Node]:
        rows = self._conn.execute(
            f"SELECT wn.* FROM working_nodes wn WHERE wn.canvas_id=? {self._CURRENT_NODE} "
            "ORDER BY wn.created_at, wn.id",
            (canvas_id,),
        )
        return [node for row in rows if self.accepted_source(node := self._row_to_node(row))]

    def context_edges(self, canvas_id: str, visible: set[str]) -> list[Edge]:
        """Hide rationales as well as node bodies when a HEAD endpoint is excluded."""

        def included(uri: str) -> bool:
            ref = NodeRef.parse(uri)
            return ref.canvas_id != canvas_id or ref.is_immutable or ref.node_id in visible

        return [
            edge
            for edge in self.list_working_edges(canvas_id)
            if edge.status == "active" and included(edge.src_ref) and included(edge.dst_ref)
        ]

    def list_working_nodes(self, canvas_id: str) -> list[Node]:
        rows = self._conn.execute(
            "SELECT * FROM working_nodes WHERE canvas_id = ? ORDER BY created_at ASC, id ASC",
            (canvas_id,),
        ).fetchall()
        return [self._row_to_node(r) for r in rows]

    def list_working_edges(self, canvas_id: str) -> list[Edge]:
        rows = self._conn.execute(
            "SELECT * FROM working_edges WHERE canvas_id = ? ORDER BY created_at ASC, id ASC",
            (canvas_id,),
        ).fetchall()
        return [self._row_to_edge(r) for r in rows]

    def search_working_nodes(
        self,
        query: str,
        canvas_ids: list[str],
        limit: int = 20,
        *,
        include_proposed: bool = False,
    ) -> list[tuple[Node, float]]:
        """BM25 full-text search across authorized canvases (higher score = better match)."""
        if not canvas_ids:
            return []
        fts_query = _sanitize_fts_query(query)
        if fts_query is None:
            return []
        placeholders = ",".join("?" for _ in canvas_ids)
        status_filter = "wn.status != 'archived'" if include_proposed else "wn.status = 'active'"
        sql = f"""
            SELECT wn.*, bm25(fts_nodes) AS rank_score
              FROM fts_nodes
              JOIN working_nodes wn
                ON wn.canvas_id = fts_nodes.canvas_id AND wn.id = fts_nodes.node_id
             WHERE fts_nodes MATCH ?
               AND fts_nodes.canvas_id IN ({placeholders})
               AND {status_filter} {self._CURRENT_NODE}
             ORDER BY rank_score ASC
             LIMIT ?
        """
        rows = self._conn.execute(sql, [fts_query, *canvas_ids, max(limit * 4, 40)]).fetchall()
        # SQLite bm25() returns negative values where more negative = better match.
        results: list[tuple[Node, float]] = []
        for row in rows:
            node = self._row_to_node(row)
            if self.accepted_source(node):
                results.append((node, float(-row["rank_score"])))
                if len(results) >= limit:
                    break
        return results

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
