"""An isolated v0.5 database, initialized by the minimal-v05 macOS sidecar.

Seeded before R4 with the historical workspace APIs and P4 plan/run fixtures.
Rebase the disposable Git paths *before* hashing, never during migration.
"""
import gzip
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from p4_workspace import CHECKOUT, git, legacy_copy


def copy_v05(directory: Path):
    legacy_copy(directory)
    repo = directory.parent / "legacy-repo"
    tree = directory / "checkouts" / CHECKOUT
    path = directory / "memcanvas.db"
    path.write_bytes(gzip.decompress(Path(__file__).with_name("fixtures").joinpath(
        "v05-project.db.gz").read_bytes()))
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE execution_checkouts SET repo_root=?, worktree_path=?, base_sha=?",
                   (str(repo), str(tree), git(repo, "rev-parse", "HEAD")))
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='projects'").fetchone()
    return path


def hashes(path):
    with closing(sqlite3.connect(path)) as db:
        tables = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name!='projects' ORDER BY name"
        ).fetchall()
        result = {}
        # Hash every original column. C1 tests separately verify new fields start NULL.
        added = {
            "agent_sessions": {
                "reasoning_effort", "provider_instance_id", "context_cleared_after_rowid"
            },
            "plan_items": {"reasoning_effort"},
            "workbench_bots": {
                "default_agent",
                "default_model",
                "default_effort",
                "template_key",
                "soul_markdown",
                "safety_boundaries_json",
                "default_skills_json",
                "look_around_focus",
                "look_around_enabled",
                "last_patrol_at",
            },
        }
        for (table,) in tables:
            columns = ",".join(f'"{r[1]}"' for r in db.execute(f'PRAGMA table_info("{table}")')
                               if r[1] != "project_id" and r[1] not in added.get(table, ()))
            result[table] = sorted(hashlib.sha256(json.dumps(
                row, default=bytes.hex, ensure_ascii=False).encode()).hexdigest()
                for row in db.execute(f'SELECT {columns} FROM "{table}"'))
        # A successful upgrade adds empty additive tables, never backfilled from chat.
        # On rollback any leftover DDL still changes the legacy hash comparison.
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='projects'").fetchone():
            for table in (
                "forgotten_memories",
                "bot_suggestions",
                "memory_tidy_runs",
                "memory_salvage_state",
                "session_ride_along",
            ):
                assert result.pop(table) == []
        return result
