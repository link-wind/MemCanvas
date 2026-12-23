"""Project ownership and per-operation context shared by HTTP, workers and MCP."""
from __future__ import annotations

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from uuid import uuid4

from memcanvas.domain.errors import InvalidReferenceError, NotFoundError
from memcanvas.domain.models import utc_now

TABLES = ("canvases",)
current_project: ContextVar[str | None] = ContextVar("project", default=None)


@contextmanager
def project_scope(pid):
    token = current_project.set(pid)
    try:
        yield
    finally:
        current_project.reset(token)


def project_directory(directory: Path, pid: str | None) -> Path:
    # Only explicit registrations have private repo metadata. The original
    # project keeps every legacy path (including worktree leases) unchanged.
    if not pid or not pid.startswith("prj_"):
        return directory
    if not re.fullmatch(r"prj_[a-f0-9]{32}", pid):
        raise InvalidReferenceError("Invalid project directory")
    path = directory / "projects" / pid
    if path.is_symlink() or path.parent.is_symlink():
        raise InvalidReferenceError("Unsafe project directory")
    return path


def ownership(db, cid):
    row = db.execute("SELECT project_id FROM canvases WHERE id=?", (cid,)).fetchone()
    return row[0] if row else None


def project(db, pid=None):
    row = db.execute(
        "SELECT * FROM projects WHERE archived=0 AND (? IS NULL OR id=?) ORDER BY rowid LIMIT 1",
        (pid, pid),
    ).fetchone()
    if not row:
        raise NotFoundError("Project not found")
    return dict(row)


def register(db, name, root, kind, *, original=False):
    pid = ("ws_" if original else "prj_") + uuid4().hex
    now = utc_now().isoformat()
    db.execute(
        "INSERT INTO projects(id,name,root_path,kind,created_at,updated_at) VALUES(?,?,?,?,?,?)",
        (pid, name, root, kind, now, now),
    )
    return pid


def migrate_projects(db, db_path):
    from .schema import PROJECT_SQL

    db.execute(PROJECT_SQL)
    if not db.execute("SELECT 1 FROM projects LIMIT 1").fetchone():
        directory = Path(db_path).resolve().parent if db_path != ":memory:" else None
        root = None
        if directory:
            try:
                meta = json.loads((directory / "workspace.json").read_text(encoding="utf-8"))
                root = meta["repo"]["root"]
                if not isinstance(root, str) or not root.strip():
                    root = None
            except (OSError, ValueError, KeyError, TypeError):
                pass
        kind = "git" if root and (Path(root) / ".git").exists() else "folder"
        pid = register(db, directory.name if directory else "Workspace",
                       root or (str(directory) if directory else None), kind, original=True)
        db.execute(
            "UPDATE projects SET default_canvas_id="
            "(SELECT id FROM canvases ORDER BY created_at,rowid LIMIT 1) WHERE id=?", (pid,)
        )
    register_project_tables(db)


def register_project_tables(db, extra_tables: tuple[str, ...] = ()):
    for table in extra_tables or TABLES:
        if not re.fullmatch(r"[a-z_][a-z_0-9]*", table):
            raise ValueError("Invalid project table")
        if "project_id" not in {r[1] for r in db.execute(f"PRAGMA table_info({table})")}:
            db.execute(f"ALTER TABLE {table} ADD COLUMN project_id TEXT")
        db.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_project ON {table}(project_id)")
        owner = ("SELECT id FROM projects ORDER BY rowid LIMIT 1" if table in TABLES else
                 f"SELECT project_id FROM canvases WHERE id={table}.canvas_id")
        db.execute(f"UPDATE {table} SET project_id=({owner}) WHERE project_id IS NULL")
    # Cover all writers, including previous versions with named-column inserts.
    for sql in project_triggers(extra_tables):
        db.execute(sql)


def project_triggers(extra_tables: tuple[str, ...] = ()):
    yield """CREATE TRIGGER IF NOT EXISTS project_canvas_insert AFTER INSERT ON canvases
        BEGIN
          UPDATE canvases SET project_id=
            (SELECT id FROM projects WHERE archived=0 ORDER BY rowid LIMIT 1)
            WHERE id=NEW.id AND project_id IS NULL;
          UPDATE projects SET default_canvas_id=NEW.id WHERE default_canvas_id IS NULL
            AND id=(SELECT project_id FROM canvases WHERE id=NEW.id);
        END"""
    yield """CREATE TRIGGER IF NOT EXISTS project_canvas_delete AFTER DELETE ON canvases
        BEGIN
          UPDATE projects SET default_canvas_id=(SELECT id FROM canvases
            WHERE project_id=OLD.project_id ORDER BY created_at,rowid LIMIT 1)
            WHERE id=OLD.project_id AND (default_canvas_id IS NULL OR default_canvas_id=OLD.id);
        END"""
    for table in extra_tables:
        yield f"""CREATE TRIGGER IF NOT EXISTS project_{table}_insert AFTER INSERT ON {table}
            BEGIN
              UPDATE {table} SET project_id=(SELECT project_id FROM canvases WHERE id=NEW.canvas_id)
                WHERE id=NEW.id;
            END"""


def allowed_triggers(extra_tables: tuple[str, ...] = ()):
    for sql in project_triggers(extra_tables):
        ddl = " ".join(sql.replace(" IF NOT EXISTS", "").split())
        yield ddl.split()[2], ddl
