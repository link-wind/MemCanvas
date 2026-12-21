"""Resolve the project for each request, never a process-wide active checkout."""
from pathlib import Path

from fastapi import HTTPException
from memcanvas.domain.errors import InvalidReferenceError, NotFoundError
from memcanvas.domain.models import utc_now
from memcanvas.storage.project_repo import current_project, ownership, project, project_directory, project_scope

ENTITY_TABLES = {
    "tasks": "coordination_tasks",
    "sessions": "agent_sessions",
    "runs": "agent_runs",
    "checkouts": "execution_checkouts",
    "plans": "orchestration_plans",
}


def request_project(state, request):
    path = request.url.path
    if not path.startswith("/api/") or request.method == "OPTIONS":
        return None
    parts = path.strip("/").split("/")
    if path in ("/api/workspace/open", "/api/workspace/import-repo", "/api/workspace/restore"):
        return None
    pid = request.headers.get("X-MemCanvas-Project")
    db = state.workspace.store._conn
    cid = request.query_params.get("canvas_id")
    if len(parts) > 2:
        group, key = parts[1:3]
        if group == "projects":
            if pid and key != pid:
                raise HTTPException(409, "Project changed")
            pid = key
        elif group == "canvases" and key != "init-from-repo":
            cid = key
        elif group in ENTITY_TABLES or (group == "agent" and len(parts) > 3):
            if group == "agent":
                group, key = parts[2:4]
            if table := ENTITY_TABLES.get(group):
                row = db.execute(f"SELECT canvas_id FROM {table} WHERE id=?", (key,)).fetchone()
                if row:
                    cid = row[0]
    if cid and (owner := ownership(db, cid)):
        if pid and pid != owner:
            raise HTTPException(409, "Canvas does not belong to project")
        pid = owner
    if pid:
        try:
            project(db, pid)
        except NotFoundError as exc:
            raise HTTPException(404, "Project not found") from exc
    return pid


class ProjectContext:
    @property
    def project_dir(self) -> Path:
        return project_directory(self.workspace_dir, current_project.get())

    def canvas_project(self, cid):
        return ownership(self.workspace.store._conn, cid) if cid else current_project.get()

    def scoped_info(self, ws, directory):
        db = ws.store._conn
        record = project(db, current_project.get())
        with project_scope(record["id"]):
            info = self._workspace_info(ws, directory)
            ids = {c.id for c in ws.store.list_canvases()}
            info["canvas_stats"] = {k: v for k, v in info["canvas_stats"].items() if k in ids}
            info["hierarchy_edges"] = [e for e in info["hierarchy_edges"]
                if {e["source_canvas_id"], e["container_canvas_id"]} <= ids]
        if record["id"].startswith("prj_"):
            info["name"] = record["name"]
        return {**info, "project_id": record["id"]}

    def record_binding(self, binding):
        db = self.workspace.store._conn
        pid = project(db, current_project.get())["id"]
        old = project(db, pid)
        if (old["root_path"], old["kind"]) == (
            binding.get("repo_root") or str(self.workspace_dir), "git" if binding["is_git_repo"] else "folder"
        ):
            return
        with self.workspace.store.transaction():
            db.execute("UPDATE projects SET root_path=?,kind=?,updated_at=? WHERE id=?",
                       (binding.get("repo_root") or str(self.workspace_dir),
                        "git" if binding["is_git_repo"] else "folder", utc_now().isoformat(), pid))

    def default_canvas(self, pid):
        db = self.workspace.store._conn
        cid = project(db, pid)["default_canvas_id"]
        if not cid or ownership(db, cid) != pid:
            raise InvalidReferenceError("No default canvas. Open the project first.")
        return cid
