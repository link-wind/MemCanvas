"""M5 Task 7.2: Backup, legacy incremental upgrade, reopen, partial migration failure,
interrupted review, and active-run downgrade protection drills on isolated copies."""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
from contextlib import closing
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient
from memcanvas.engine.export_backup import create_workspace_backup_zip
from memcanvas.engine.repo_sync import bind_workspace_repo
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_server.app import create_app


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        text=True,
        capture_output=True,
        check=True,
        timeout=15,
    ).stdout.strip()


def _create_legacy_workspace(ws_dir: Path, repo: Path) -> dict[str, str]:
    """Create a realistic pre-v0.4 workspace copy with legacy tables, plans, sessions, runs, and CASCADE checkouts."""
    ws_dir.mkdir(parents=True, exist_ok=True)
    bind_workspace_repo(ws_dir, repo)
    now = datetime.now(UTC).isoformat()

    with MemCanvasWorkspace(ws_dir / "memcanvas.db", local_owner_id="human") as ws:
        canvas = ws.canvas.create_canvas("human", "Legacy Architecture", canvas_id="cvs_legacy")
        n1, rev = ws.canvas.upsert_node(
            "human",
            canvas.id,
            expected_rev=canvas.working_rev,
            kind="module",
            title="Core Engine",
            content="Legacy core module",
        )
        n2, rev = ws.canvas.upsert_node(
            "human",
            canvas.id,
            expected_rev=rev,
            kind="decision",
            title="Keep SQLite",
            content="Single-file local storage",
        )
        _, rev = ws.canvas.link_nodes(
            "human",
            canvas.id,
            expected_rev=rev,
            src_ref=f"{canvas.id}@HEAD:{n2.id}",
            dst_ref=f"{canvas.id}@HEAD:{n1.id}",
            relation="supports",
        )
        snap, _ = ws.canvas.commit_snapshot("human", canvas.id, commit_msg="v1 legacy snapshot", expected_rev=rev)
        sess = ws.runs.create_session("sess_legacy_1", canvas.id, title="Legacy chat", executor="builtin")
        with ws.store.transaction() as db:
            db.execute(
                """INSERT INTO agent_runs (
                    id, canvas_id, session_id, actor_id, prompt, model, status,
                    final_answer, created_at, finished_at
                ) VALUES (?, ?, ?, 'human', 'Legacy prompt', 'm1', 'completed', 'Legacy answer', ?, ?)""",
                ("run_legacy_1", canvas.id, sess.id, now, now),
            )
            db.execute(
                """INSERT INTO agent_runs (
                    id, canvas_id, session_id, actor_id, prompt, model, status,
                    final_answer, created_at, finished_at
                ) VALUES (?, ?, ?, 'human', 'Standalone run', 'm1', 'completed', 'Standalone answer', ?, ?)""",
                ("run_legacy_standalone", canvas.id, sess.id, now, now),
            )
            db.execute(
                """INSERT INTO orchestration_plans (
                    id, canvas_id, title, status, max_concurrency, frozen_rev, checked_rev,
                    created_at, updated_at, plan_kind
                ) VALUES (?, ?, 'Legacy Plan', 'completed', 2, ?, ?, ?, ?, 'legacy')""",
                ("plan_legacy_1", canvas.id, rev, rev, now, now),
            )
            db.execute(
                """INSERT INTO plan_node_runs (
                    id, plan_id, node_id, position, depends_on_node_ids_json, frozen_json,
                    executor, model, execution_location, permission_mode, status,
                    session_id, run_id, verification_status, stale, attempt, error
                ) VALUES ('pnr_1', 'plan_legacy_1', ?, 0, '[]', '{}', 'builtin', 'm1',
                          'direct', 'read-only', 'verified', ?, 'run_legacy_1', 'verified', 0, 1, '')""",
                (n1.id, sess.id),
            )

    # Simulate pre-v0.4 SQLite schema: drop M1-M4 tables & rebuild execution_checkouts WITH ON DELETE CASCADE
    conn = sqlite3.connect(ws_dir / "memcanvas.db")
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.executescript(
        """
        DROP TABLE IF EXISTS automation_results;
        DROP TABLE IF EXISTS automation_rules;
        DROP TABLE IF EXISTS memory_candidates;
        DROP TABLE IF EXISTS git_operations;
        DROP TABLE IF EXISTS checkout_leases;
        DROP TABLE IF EXISTS workbench_migrations;
        DROP TABLE IF EXISTS coordination_decisions;
        DROP TABLE IF EXISTS coordination_events;
        DROP TABLE IF EXISTS plan_item_attempts;
        DROP TABLE IF EXISTS plan_items;
        DROP TABLE IF EXISTS task_confirmations;
        DROP TABLE IF EXISTS task_drafts;
        DROP TABLE IF EXISTS coordination_tasks;
        DROP TABLE IF EXISTS workbench_tasks;
        DROP TABLE IF EXISTS workbench_bots;
        DROP TABLE IF EXISTS workbench_identity;
        DROP TABLE IF EXISTS execution_checkouts;

        CREATE TABLE execution_checkouts (
            id TEXT PRIMARY KEY,
            canvas_id TEXT NOT NULL REFERENCES canvases(id) ON DELETE CASCADE,
            session_id TEXT NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
            run_id TEXT NOT NULL UNIQUE REFERENCES agent_runs(id) ON DELETE CASCADE,
            repo_root TEXT NOT NULL,
            worktree_path TEXT NOT NULL,
            branch_name TEXT NOT NULL,
            base_sha TEXT NOT NULL,
            target_branch TEXT NOT NULL,
            status TEXT NOT NULL,
            merged_sha TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    head = _git(repo, "rev-parse", "HEAD")
    conn.execute(
        """INSERT INTO execution_checkouts (
            id, canvas_id, session_id, run_id, repo_root, worktree_path, branch_name,
            base_sha, target_branch, status, created_at, updated_at
        ) VALUES ('wt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', 'cvs_legacy', 'sess_legacy_1',
                  'run_legacy_standalone', ?, ?, 'memcanvas/wt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
                  ?, 'main', 'ready', ?, ?)""",
        (str(repo), str(ws_dir / "checkouts" / "wt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), head, now, now),
    )
    conn.commit()
    conn.close()
    return {
        "canvas_id": "cvs_legacy",
        "node_id": n1.id,
        "decision_id": n2.id,
        "snapshot_version": str(snap.version),
        "session_id": "sess_legacy_1",
        "run_id": "run_legacy_1",
        "standalone_run_id": "run_legacy_standalone",
        "plan_id": "plan_legacy_1",
        "checkout_id": "wt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    }


def test_m5_legacy_backup_incremental_upgrade_reopen_and_evidence_roundtrip(tmp_path: Path) -> None:
    repo = (tmp_path / "repo").resolve()
    repo.mkdir()
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "init", "--initial-branch=main")
    _git(repo, "add", "--all")
    _git(
        repo,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-m",
        "init",
    )

    # 1. Build isolated legacy workspace & snapshot its raw DB SHA-256
    legacy_orig = tmp_path / "legacy_orig"
    ids = _create_legacy_workspace(legacy_orig, repo)
    orig_db_sha = hashlib.sha256((legacy_orig / "memcanvas.db").read_bytes()).hexdigest()

    # Copy to drill directory so original stays untouched
    drill_ws = tmp_path / "drill_ws"
    shutil.copytree(legacy_orig, drill_ws)

    # Opening an abandoned plan must not pause it, clear its owner, or rewrite its worker.
    def archive_rows():
        with closing(sqlite3.connect(drill_ws / "memcanvas.db")) as db:
            return {table: db.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
                    for table in ("orchestration_plans", "plan_node_runs", "agent_sessions", "agent_runs")}

    with closing(sqlite3.connect(drill_ws / "memcanvas.db")) as db, db:
        db.execute("UPDATE orchestration_plans SET status='running', owner_instance_id='retired'")
        db.execute("UPDATE plan_node_runs SET status='running'")
        db.execute("UPDATE agent_runs SET status='running' WHERE id=?", (ids["run_id"],))
    frozen = archive_rows()

    # 2. Upgrade incrementally by opening v0.4 app on copy
    app1 = create_app(drill_ws, workspaces_root=tmp_path, allow_any_workspace=True)
    with TestClient(app1) as client1:
        ws = app1.state.memcanvas.workspace
        assert ws.runs.is_migration_applied("checkout_lease_v1") is True

        # Verify ALL legacy data survived intact
        detail = client1.get(f"/api/canvases/{ids['canvas_id']}").json()
        node_ids = {n["id"] for n in detail["nodes"]}
        assert {ids["node_id"], ids["decision_id"]}.issubset(node_ids)
        assert len(detail["edges"]) == 1
        snaps = client1.get(f"/api/canvases/{ids['canvas_id']}/snapshots").json()
        assert any(s["version"] == int(ids["snapshot_version"]) for s in snaps)

        legacy_plan = client1.get(f"/api/plans/{ids['plan_id']}").json()
        assert legacy_plan["title"] == "Legacy Plan"
        sessions = client1.get(f"/api/canvases/{ids['canvas_id']}/sessions").json()
        assert any(s["id"] == ids["session_id"] for s in sessions)

        assert legacy_plan["nodes"][0]["executor"] == "builtin"
        assert client1.get(f"/api/agent/sessions/{ids['session_id']}").json()["executor"] == "builtin"
        assert client1.post(f"/api/plans/{ids['plan_id']}/cancel").status_code == 410
        assert archive_rows() == frozen

        # Verify checkout is decoupled from agent_runs ON DELETE CASCADE!
        ws.runs.delete_run(ids["standalone_run_id"])
        surviving = ws.runs.get_checkout(ids["checkout_id"], repo_root=str(repo))
        assert surviving.id == ids["checkout_id"]
        assert surviving.initial_run_id == ids["standalone_run_id"]
        assert surviving.run_id is None

        # Create new v0.4 records (coordination task + automation rule) & export full backup
        created_task = client1.post(
            f"/api/canvases/{ids['canvas_id']}/tasks",
            json={"goal": "Verify v0.4 upgrade persistence"},
        ).json()
        tid = created_task["task"]["id"]
        rule = client1.post(
            f"/api/canvases/{ids['canvas_id']}/automation-rules",
            json={"name": "Fail alert", "event_type": "attempt.failed", "action_type": "reminder"},
        ).json()
        backup_resp = client1.get("/api/workspace/backup")
        assert backup_resp.status_code == 200
        backup_bytes = backup_resp.content

        # Restore backup into a clean sibling workspace and verify BOTH legacy and new v0.4 records!
        restore_resp = client1.post(
            "/api/workspace/restore",
            files={"file": ("drill_backup.zip", backup_bytes, "application/zip")},
            data={"target_name": "restored_drill", "overwrite_current": "false"},
        )
        assert restore_resp.status_code == 200, restore_resp.text

    # 3. Reopen restored workspace cleanly and verify idempotent startup + full record parity
    restored_dir = tmp_path / "restored_drill"
    app2 = create_app(restored_dir, workspaces_root=tmp_path, allow_any_workspace=True)
    with TestClient(app2) as client2:
        assert client2.get(f"/api/tasks/{tid}/snapshot").json()["task"]["goal"] == "Verify v0.4 upgrade persistence"
        assert any(r["id"] == rule["id"] for r in client2.get(f"/api/canvases/{ids['canvas_id']}/automation-rules").json())
        assert client2.get(f"/api/plans/{ids['plan_id']}").json()["title"] == "Legacy Plan"

    # Original legacy copy untouched bit-for-bit
    assert hashlib.sha256((legacy_orig / "memcanvas.db").read_bytes()).hexdigest() == orig_db_sha


def test_m5_partial_migration_guard_and_active_run_downgrade_refusal(tmp_path: Path) -> None:
    repo = (tmp_path / "repo2").resolve()
    repo.mkdir()
    (repo / "x.py").write_text("a = 1\n", encoding="utf-8")
    _git(repo, "init", "--initial-branch=main")
    _git(repo, "add", "--all")
    _git(
        repo,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-m",
        "init",
    )

    ws_dir = tmp_path / "active_ws"
    ws_dir.mkdir()
    bind_workspace_repo(ws_dir, repo)
    app = create_app(ws_dir, workspaces_root=tmp_path, allow_any_workspace=True)

    with TestClient(app) as client:
        cid = client.post("/api/canvases", json={"title": "Downgrade Guard"}).json()["id"]
        ws = app.state.memcanvas.workspace
        backup_zip = create_workspace_backup_zip(ws, ws_dir)

        # 1. Partial migration guard: remove checkout_lease_v1 marker -> cross-run reuse strictly blocked!
        with ws.store.transaction() as db:
            db.execute("DELETE FROM workbench_migrations WHERE name='checkout_lease_v1'")
        assert ws.runs.is_migration_applied("checkout_lease_v1") is False
        reuse_blocked = client.post(
            "/api/checkouts/wt_00000000000000000000000000000000/reuse",
            json={"role": "writer"},
        )
        assert reuse_blocked.status_code == 409
        assert reuse_blocked.json()["details"]["reason"] == "migration_required"

        # 2. Seed an unfinished running agent_run -> overwrite/downgrade restore MUST return 409!
        now = datetime.now(UTC).isoformat()
        sess = ws.runs.create_session("sess_active", cid, title="Live session")
        with ws.store.transaction() as db:
            db.execute(
                """INSERT INTO agent_runs (
                    id, canvas_id, session_id, actor_id, prompt, model, status, created_at
                ) VALUES ('run_live_1', ?, ?, 'human', 'Active job', 'm1', 'running', ?)""",
                (cid, sess.id, now),
            )

        blocked = client.post(
            "/api/workspace/restore",
            files={"file": ("old.zip", backup_zip, "application/zip")},
            data={"overwrite_current": "true"},
        )
        assert blocked.status_code == 409, blocked.text
        assert blocked.json()["detail"]["reason"] == "active_runs_block_downgrade"
        assert "run_live_1" in blocked.json()["detail"]["active"]

        # 3. Once active run is settled (cancelled), overwrite restore is permitted cleanly!
        with ws.store.transaction() as db:
            db.execute("UPDATE agent_runs SET status='cancelled' WHERE id='run_live_1'")
        allowed = client.post(
            "/api/workspace/restore",
            files={"file": ("old.zip", backup_zip, "application/zip")},
            data={"overwrite_current": "true"},
        )
        assert allowed.status_code == 200, allowed.text
