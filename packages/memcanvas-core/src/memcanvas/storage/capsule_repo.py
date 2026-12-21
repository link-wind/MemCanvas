from __future__ import annotations

import json
import sqlite3
from typing import Any

from memcanvas.domain.errors import NotFoundError
from memcanvas.domain.models import (
    Capsule,
    CapsuleContract,
    CapsuleImport,
    LintWarning,
)

from .sqlite_connection import SQLiteConnection
from .sqlite_values import _dt_to_iso, _iso_to_dt


class CapsuleRepository(SQLiteConnection):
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
        from .project_repo import current_project
        if source_canvas_id is None:
            pid = current_project.get()
            rows = self._conn.execute(
                "SELECT * FROM capsules WHERE (? IS NULL OR source_canvas_id IN "
                "(SELECT id FROM canvases WHERE project_id=?)) ORDER BY created_at ASC", (pid, pid)
            ).fetchall()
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
