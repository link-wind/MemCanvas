from __future__ import annotations

import json

from memcanvas.domain.errors import (
    NotFoundError,
    RevisionConflictError,
    SnapshotInUseError,
)
from memcanvas.domain.models import (
    CanvasSnapshot,
    Edge,
    Node,
    NodeRef,
    utc_now,
)

from .graph_read_repo import GraphReadRepository
from .sqlite_values import _dt_to_iso, _freeze_ref, _iso_to_dt


class SnapshotRepository(GraphReadRepository):
    # ------------------------------------------------------------------
    # Immutable Snapshots
    # ------------------------------------------------------------------

    def find_snapshot_version(self, canvas_id: str, node_id: str, updated_at: str) -> int | None:
        """Return the first snapshot containing this exact revision of the node."""
        row = self._conn.execute(
            "SELECT min(version) FROM snapshot_nodes WHERE canvas_id=? AND id=? AND updated_at=?",
            (canvas_id, node_id, updated_at),
        ).fetchone()
        return row[0]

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
