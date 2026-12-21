from __future__ import annotations

import sqlite3

from .project_repo import current_project
from memcanvas.domain.errors import (
    InvalidReferenceError,
    NotFoundError,
    RevisionConflictError,
    RunConflictError,
    SnapshotInUseError,
)
from memcanvas.domain.models import (
    Canvas,
    utc_now,
)

from .sqlite_connection import SQLiteConnection
from .sqlite_values import _dt_to_iso, _iso_to_dt


class CanvasRepository(SQLiteConnection):
    # ------------------------------------------------------------------
    # Canvases & Optimistic Concurrency
    # ------------------------------------------------------------------

    def create_canvas(self, canvas: Canvas) -> Canvas:
        with self.transaction():
            self._conn.execute(
                """
                INSERT INTO canvases (
                    id, title, description, working_rev, latest_version,
                    owner_scope, created_at, updated_at, project_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    current_project.get(),
                ),
            )
        return canvas

    def get_canvas(self, canvas_id: str) -> Canvas:
        row = self._conn.execute("SELECT * FROM canvases WHERE id = ?", (canvas_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"Canvas '{canvas_id}' not found", details={"canvas_id": canvas_id})
        return self._row_to_canvas(row)

    def list_canvases(self) -> list[Canvas]:
        pid = current_project.get()
        rows = self._conn.execute(
            "SELECT * FROM canvases WHERE (? IS NULL OR project_id=?) ORDER BY created_at ASC",
            (pid, pid),
        ).fetchall()
        return [self._row_to_canvas(r) for r in rows]

    def delete_canvas(self, canvas_id: str) -> dict[str, str]:
        """Safely delete a canvas when unreferenced by active capsules on other canvases."""
        with self.transaction():
            canvas = self.get_canvas(canvas_id)
            if self._conn.execute(
                "SELECT 1 FROM agent_runs WHERE canvas_id = ? AND status = 'running' LIMIT 1",
                (canvas_id,),
            ).fetchone():
                raise RunConflictError("Cancel active runs before deleting this canvas.")
            if self._conn.execute(
                "SELECT 1 FROM execution_checkouts WHERE canvas_id = ? "
                "AND status != 'discarded' LIMIT 1",
                (canvas_id,),
            ).fetchone():
                raise RunConflictError("Clean up managed checkouts before deleting this canvas.")
            if self._conn.execute(
                "SELECT 1 FROM orchestration_plans WHERE canvas_id=? "
                "AND status NOT IN ('cancelled','completed') LIMIT 1",
                (canvas_id,),
            ).fetchone():
                raise RunConflictError("Cancel active plans before deleting this canvas.")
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
