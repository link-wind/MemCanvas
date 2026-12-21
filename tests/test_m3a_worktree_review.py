"""Comprehensive tests for M3A: worktree status/diff, leases, selected-file commit, divergent candidates, conflict preservation, and line feedback."""

from __future__ import annotations

import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from memcanvas.storage.run_repo import AgentRunRecord
from memcanvas.workspace import MemCanvasWorkspace

from memcanvas_server.app import create_app
from memcanvas_server.coding.worktree import create_worktree


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True, check=True
    )
    return proc.stdout.strip()


def _init_repo(repo: Path) -> str:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")
    (repo / "shared.py").write_text("line1 = 1\nline2 = 2\nline3 = 3\n", encoding="utf-8")
    (repo / "other.py").write_text("x = 10\n", encoding="utf-8")
    (repo / "remove_me.txt").write_text("bye\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial commit")
    return _git(repo, "rev-parse", "HEAD")


def _spawn_worktree(ws: MemCanvasWorkspace, ws_dir: Path, repo: Path, cid: str, name: str):
    sid = f"sess_{name}"
    rid = f"run_{name}"
    ws.runs.create_session(sid, cid, title=f"Worker {name}", executor="codex")
    ws.runs.create_run(
        AgentRunRecord(
            id=rid,
            canvas_id=cid,
            session_id=sid,
            actor_id="human",
            model="test",
            prompt=f"work {name}",
            status="completed",
            created_at=datetime.now(UTC).isoformat(),
        )
    )
    env = create_worktree(ws, ws_dir, repo, rid)
    # Release initial lease to simulate completed run
    ws.runs.release_checkout_lease(env.checkout_id, run_id=rid)
    return env, sid, rid


def test_m3a_status_diff_same_name_isolation_and_edge_files(tmp_path: Path):
    """Task 4.1 & 4.3: 4 change groups, same-name isolation across worktrees, binary/deleted/renamed/untracked/non-git/disconnected."""
    ws_dir = tmp_path / "ws"
    repo = tmp_path / "repo"
    base_sha = _init_repo(repo)
    app = create_app(workspace_dir=ws_dir, workspaces_root=tmp_path, allow_any_workspace=True)

    with TestClient(app) as client:
        client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)})
        cid = client.post("/api/canvases", json={"title": "Git"}).json()["id"]
        ws = app.state.memcanvas.workspace

        env_a, _, _ = _spawn_worktree(ws, ws_dir, repo, cid, "a")
        env_b, _, _ = _spawn_worktree(ws, ws_dir, repo, cid, "b")
        wt_a, wt_b = Path(env_a.worktree_path), Path(env_b.worktree_path)

        # Modify SAME file `shared.py` differently in A vs B
        (wt_a / "shared.py").write_text("line1 = 'FROM_A'\nline2 = 2\nline3 = 3\n", encoding="utf-8")
        _git(wt_a, "add", "shared.py")
        _git(wt_a, "commit", "-m", "commit A")
        # Also add untracked, binary, staged, unstaged, deleted in A
        (wt_a / "untracked.txt").write_text("hello untracked\n", encoding="utf-8")
        (wt_a / "img.bin").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00binary")
        (wt_a / "other.py").write_text("x = 20\n", encoding="utf-8")
        _git(wt_a, "add", "other.py")
        (wt_a / "other.py").write_text("x = 30\n", encoding="utf-8")
        (wt_a / "remove_me.txt").unlink()

        (wt_b / "shared.py").write_text("line1 = 'FROM_B'\nline2 = 2\nline3 = 3\n", encoding="utf-8")

        # Status on A shows all 4 change categories
        st_a = client.get("/api/repo/git/status", params={"checkout_id": env_a.checkout_id}).json()
        assert st_a["checkout_id"] == env_a.checkout_id
        assert st_a["base_sha"] == base_sha
        assert any(f["path"] == "shared.py" for f in st_a["branch_commits"])
        assert any(f["path"] == "other.py" for f in st_a["staged"])
        assert any(f["path"] == "other.py" for f in st_a["unstaged"])
        assert any(f["path"] == "untracked.txt" for f in st_a["untracked"])

        # Same-named file diff is strictly isolated per checkout_id
        diff_a = client.get(
            "/api/repo/git/diff",
            params={"checkout_id": env_a.checkout_id, "path": "shared.py", "compare": "branch"},
        ).json()
        diff_b = client.get(
            "/api/repo/git/diff",
            params={"checkout_id": env_b.checkout_id, "path": "shared.py", "compare": "unstaged"},
        ).json()
        assert "FROM_A" in diff_a["diff"] and "FROM_B" not in diff_a["diff"]
        assert "FROM_B" in diff_b["diff"] and "FROM_A" not in diff_b["diff"]
        assert diff_a["compare_from"] == base_sha
        assert diff_a["checkout_id"] == env_a.checkout_id

        # Binary, deleted, untracked, path traversal
        bin_diff = client.get(
            "/api/repo/git/diff",
            params={"checkout_id": env_a.checkout_id, "path": "img.bin", "compare": "untracked"},
        ).json()
        assert bin_diff["file_kind"] == "binary"

        del_diff = client.get(
            "/api/repo/git/diff",
            params={"checkout_id": env_a.checkout_id, "path": "remove_me.txt", "compare": "unstaged"},
        ).json()
        assert del_diff["file_kind"] == "deleted"

        ut_diff = client.get(
            "/api/repo/git/diff",
            params={"checkout_id": env_a.checkout_id, "path": "untracked.txt", "compare": "untracked"},
        ).json()
        assert ut_diff["file_kind"] == "untracked"
        assert "+hello untracked" in ut_diff["diff"]

        # Path traversal rejected
        bad_path = client.get(
            "/api/repo/git/diff",
            params={"checkout_id": env_a.checkout_id, "path": "../secret.txt"},
        )
        assert bad_path.status_code in (400, 403, 422)

        # Disconnected worktree rejected (never falls back to main!)
        shutil.rmtree(wt_b)
        lost = client.get("/api/repo/git/status", params={"checkout_id": env_b.checkout_id})
        assert lost.status_code in (400, 404, 409, 422)

    # Non-Git repo returns clean non-git status
    non_git = tmp_path / "plain_folder"
    non_git.mkdir()
    (non_git / "notes.md").write_text("hi\n", encoding="utf-8")
    ws_dir2 = tmp_path / "ws2"
    app2 = create_app(workspace_dir=ws_dir2, workspaces_root=tmp_path, allow_any_workspace=True)
    with TestClient(app2) as c2:
        c2.post("/api/workspace/bind-repo", json={"repo_root": str(non_git)})
        st = c2.get("/api/repo/git/status").json()
        assert st["bound"] is True and st["is_git_repo"] is False


def test_m3a_checkout_decoupled_from_run_delete_and_exclusive_leases(tmp_path: Path):
    """Task 4.6: Legacy ON DELETE CASCADE migrates cleanly; deleting historical run preserves worktree; exclusive leases guard reuse."""
    db_path = tmp_path / "legacy.db"
    # Build a legacy DB with ON DELETE CASCADE on execution_checkouts
    ws0 = MemCanvasWorkspace(db_path, local_owner_id="human")
    cid = ws0.canvas.create_canvas("human", "Legacy").id
    ws0.scope.grant("human", cid, "admin")
    ws0.runs.create_session("s1", cid, title="Old")
    ws0.runs.create_run(
        AgentRunRecord(
            id="r1",
            canvas_id=cid,
            session_id="s1",
            actor_id="human",
            model="m",
            prompt="p",
            status="completed",
            created_at=datetime.now(UTC).isoformat(),
        )
    )
    with ws0.store.transaction() as conn:
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute("DROP TABLE execution_checkouts")
        conn.execute(
            """CREATE TABLE execution_checkouts (
                id TEXT PRIMARY KEY, canvas_id TEXT NOT NULL, session_id TEXT NOT NULL,
                run_id TEXT NOT NULL UNIQUE REFERENCES agent_runs(id) ON DELETE CASCADE,
                repo_root TEXT NOT NULL, worktree_path TEXT NOT NULL UNIQUE, branch_name TEXT NOT NULL,
                base_sha TEXT NOT NULL, merged_sha TEXT, target_branch TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('ready','merged','discarded')),
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            )"""
        )
        conn.execute(
            """INSERT INTO execution_checkouts
               VALUES ('wt_00000000000000000000000000000001',?,'s1','r1','/repo','/wt','memcanvas/wt_00000000000000000000000000000001',
                       'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',NULL,'main','ready','t','t')""",
            (cid,),
        )
        conn.execute("DELETE FROM workbench_migrations WHERE name='checkout_lease_v1'")
        conn.execute("PRAGMA foreign_keys = ON;")
    ws0.close()

    # Reopen -> migration rebuilds execution_checkouts without ON DELETE CASCADE!
    ws1 = MemCanvasWorkspace(db_path, local_owner_id="human")
    try:
        assert ws1.runs.is_migration_applied("checkout_lease_v1") is True
        # Deleting historical run r1 MUST NOT delete execution_checkouts row!
        ws1.runs.delete_run("r1")
        ck = ws1.runs.get_checkout("wt_00000000000000000000000000000001", repo_root="/repo")
        assert ck.run_id is None
        assert ck.initial_run_id == "r1"

        # Exclusive writer lease: second writer rejected, release frees it cleanly
        lease1 = ws1.runs.acquire_checkout_lease(
            lease_id="l1", checkout_id=ck.id, role="writer", attempt_id="att_1"
        )
        assert lease1["status"] == "active"
        with pytest.raises(Exception):
            ws1.runs.acquire_checkout_lease(
                lease_id="l2", checkout_id=ck.id, role="writer", attempt_id="att_2"
            )
        assert ws1.runs.release_checkout_lease(ck.id, lease_id="l1") == 1
        lease2 = ws1.runs.acquire_checkout_lease(
            lease_id="l2", checkout_id=ck.id, role="writer", attempt_id="att_2"
        )
        assert lease2["status"] == "active"
    finally:
        ws1.close()


def test_m3a_acceptance_selected_commit_divergent_candidate_conflict_and_crash_reconcile(tmp_path: Path):
    """Tasks 4.7, 4.8, 4.9: Two same-base branches -> FF merge A -> diverged candidate B' + retest + merge -> real conflict preserves original -> selected commit & crash reconcile."""
    ws_dir = tmp_path / "ws"
    repo = tmp_path / "repo"
    base_sha = _init_repo(repo)
    app = create_app(workspace_dir=ws_dir, workspaces_root=tmp_path, allow_any_workspace=True)

    with TestClient(app) as client:
        client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)})
        cid = client.post("/api/canvases", json={"title": "M3A"}).json()["id"]
        ws = app.state.memcanvas.workspace

        env_a, _, _ = _spawn_worktree(ws, ws_dir, repo, cid, "a")
        env_b, _, _ = _spawn_worktree(ws, ws_dir, repo, cid, "b")
        env_c, _, _ = _spawn_worktree(ws, ws_dir, repo, cid, "c")
        wt_a, wt_b, wt_c = Path(env_a.worktree_path), Path(env_b.worktree_path), Path(env_c.worktree_path)

        # Selected-file commit guard on A: edit two files, stage unrelated file -> blocked preserving index!
        (wt_a / "a_feature.py").write_text("feat_a = True\n", encoding="utf-8")
        (wt_a / "other.py").write_text("x = 999\n", encoding="utf-8")
        _git(wt_a, "add", "other.py")
        blocked = client.post(
            f"/api/checkouts/{env_a.checkout_id}/commit",
            json={"files": ["a_feature.py"], "message": "add A"},
        )
        assert blocked.status_code == 409
        assert blocked.json()["details"]["reason"] == "other_staged_changes"
        # Unstage other.py -> preview & commit ONLY a_feature.py, leaving other.py dirty untouched!
        _git(wt_a, "reset", "HEAD", "other.py")
        prev = client.post(
            f"/api/checkouts/{env_a.checkout_id}/commit",
            json={"files": ["a_feature.py"], "preview": True},
        )
        assert prev.status_code == 200, prev.text
        fps = prev.json()["fingerprints"]
        # Mutate a_feature.py after preview -> fingerprint check blocks commit!
        (wt_a / "a_feature.py").write_text("feat_a = 'mutated'\n", encoding="utf-8")
        fp_fail = client.post(
            f"/api/checkouts/{env_a.checkout_id}/commit",
            json={"files": ["a_feature.py"], "message": "add A", "expected_fingerprints": fps},
        )
        assert fp_fail.status_code == 409
        assert fp_fail.json()["details"]["reason"] == "fingerprint_changed"
        # Re-preview & commit a_feature.py cleanly, then revert other.py so A is clean for merge
        fps2 = client.post(
            f"/api/checkouts/{env_a.checkout_id}/commit",
            json={"files": ["a_feature.py"], "preview": True},
        ).json()["fingerprints"]
        committed = client.post(
            f"/api/checkouts/{env_a.checkout_id}/commit",
            json={"files": ["a_feature.py"], "message": "add A", "expected_fingerprints": fps2},
        )
        assert committed.status_code == 200, committed.text
        assert committed.json()["pushed"] is False
        assert "other.py" in committed.json()["unselected_files"]
        _git(wt_a, "checkout", "--", "other.py")

        # Prepare B (non-conflicting change in b_feature.py) and C (CONFLICTING change in shared.py vs A? Let's make A also touch shared.py line 1 and C touch shared.py line 1!)
        (wt_a / "shared.py").write_text("line1 = 'A_CHANGE'\nline2 = 2\nline3 = 3\n", encoding="utf-8")
        _git(wt_a, "add", "shared.py")
        _git(wt_a, "commit", "-m", "A modifies shared.py")
        sha_a = _git(wt_a, "rev-parse", "HEAD")

        (wt_b / "b_feature.py").write_text("feat_b = True\n", encoding="utf-8")
        _git(wt_b, "add", "b_feature.py")
        _git(wt_b, "commit", "-m", "B adds b_feature.py")

        (wt_c / "shared.py").write_text("line1 = 'C_CONFLICT'\nline2 = 2\nline3 = 3\n", encoding="utf-8")
        _git(wt_c, "add", "shared.py")
        _git(wt_c, "commit", "-m", "C conflicts on shared.py")
        sha_c = _git(wt_c, "rev-parse", "HEAD")

        # 1. Fast-forward merge A (H -> H1)
        pf_a = client.post(f"/api/checkouts/{env_a.checkout_id}/preflight").json()
        assert pf_a["can_fast_forward"] is True
        merge_a = client.post(
            f"/api/checkouts/{env_a.checkout_id}/merge",
            json={"expected_source_sha": sha_a, "expected_target_sha": base_sha},
        )
        assert merge_a.status_code == 200, merge_a.text
        h1 = merge_a.json()["head_sha"]
        assert h1 == sha_a
        assert merge_a.json()["worktree_preserved"] is True
        assert merge_a.json()["pushed"] is False
        assert wt_a.exists()  # Merge MUST NOT auto-clean worktree!

        # 2. B is now diverged! Direct merge blocked; reconcile-candidate creates B' on H1!
        pf_b = client.post(f"/api/checkouts/{env_b.checkout_id}/preflight").json()
        assert pf_b["diverged"] is True
        assert pf_b["can_fast_forward"] is False

        cand_res = client.post(f"/api/checkouts/{env_b.checkout_id}/reconcile-candidate")
        assert cand_res.status_code == 200, cand_res.text
        cand_id = cand_res.json()["candidate"]["id"]
        cand_sha = cand_res.json()["candidate_sha"]
        # Original worktree B is untouched!
        assert wt_b.exists() and _git(wt_b, "rev-parse", "HEAD") == cand_res.json()["original_sha"]

        # Merging candidate B' BEFORE re-test confirmation is BLOCKED!
        premature = client.post(f"/api/checkouts/{cand_id}/merge")
        assert premature.status_code == 409
        assert premature.json()["details"]["reason"] == "candidate_retest_required"

        # Mark candidate B' retested -> fast-forward merges H1 -> H2 cleanly!
        retested = client.post(
            f"/api/checkouts/{cand_id}/mark-retested",
            json={"tested_sha": cand_sha, "test_summary": "pytest passed on H1"},
        )
        assert retested.status_code == 200
        merge_b = client.post(
            f"/api/checkouts/{cand_id}/merge",
            json={"expected_source_sha": cand_sha, "expected_target_sha": h1},
        )
        assert merge_b.status_code == 200, merge_b.text
        h2 = merge_b.json()["head_sha"]
        assert h2 == cand_sha
        assert len(merge_b.json()["provenance_chain"]) == 2  # [origin_sha, cand_sha]
        assert (repo / "a_feature.py").exists() and (repo / "b_feature.py").exists()

        # 3. Real conflict on C: reconcile-candidate stops cleanly, original C untouched & recoverable!
        conflict_res = client.post(f"/api/checkouts/{env_c.checkout_id}/reconcile-candidate")
        assert conflict_res.status_code == 409
        assert conflict_res.json()["details"]["reason"] == "reconcile_conflict"
        assert "shared.py" in conflict_res.json()["details"]["conflicted_files"]
        assert wt_c.exists()
        assert _git(wt_c, "rev-parse", "HEAD") == sha_c  # Original worktree C completely preserved!

        # 4. Simulated crash after Git advanced ref before SQLite/drift update -> reconcile reports separate outcomes without replaying!
        op = ws.runs.create_git_operation(
            {
                "id": "gitop_crash_sim",
                "checkout_id": cand_id,
                "canvas_id": cid,
                "op_type": "merge_ff",
                "status": "pending",
                "target_branch": "main",
                "expected_source_sha": h2,
                "expected_target_sha": h1,
            }
        )
        rec = client.post(f"/api/git-operations/{op['id']}/reconcile").json()
        assert rec["git_outcome"] == "merged_on_disk"
        assert rec["replayed"] is False
        assert rec["can_unlock_downstream"] is False


def test_m3a_line_level_feedback_fingerprint_and_recipient_guards(tmp_path: Path, monkeypatch):
    from scripted_dialect import ScriptedDialect
    """Task 4.5: Line-level feedback attaches worktree/compare/range/fingerprint; blocks on diff change or retried recipient."""
    ws_dir = tmp_path / "ws"
    repo = tmp_path / "repo"
    _init_repo(repo)
    app = create_app(workspace_dir=ws_dir, workspaces_root=tmp_path, allow_any_workspace=True)

    ScriptedDialect(monkeypatch, app)
    with TestClient(app) as client:
        client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)})
        cid = client.post("/api/canvases", json={"title": "FB"}).json()["id"]
        ws = app.state.memcanvas.workspace
        # Create a coordination task & active running attempt manually for deterministic check
        task_res = client.post(
            f"/api/canvases/{cid}/tasks",
            json={
                "goal": "Review diff",
                "items": [{"item_key": "a", "prompt": "edit", "executor": "codex"}],
            },
        ).json()
        tid = task_res["task"]["id"]
        env, sid, rid = _spawn_worktree(ws, ws_dir, repo, cid, "fb")
        wt = Path(env.worktree_path)
        (wt / "shared.py").write_text("line1 = 'EDIT'\nline2 = 2\nline3 = 3\n", encoding="utf-8")

        # Attach a confirmed plan + running attempt to DB
        repo_coord = ws.coordination
        pid = "plan_fb_1"
        item_id = "item_fb_1"
        att1 = "att_fb_1"
        now_iso = datetime.now(UTC).isoformat()
        repo_coord.insert(
            "orchestration_plans",
            id=pid,
            canvas_id=cid,
            plan_kind="coordination",
            task_id=tid,
            draft_revision=1,
            status="running",
            title="FB",
            max_concurrency=1,
            frozen_rev=0,
            checked_rev=0,
            created_at=now_iso,
            updated_at=now_iso,
        )
        repo_coord.update("coordination_tasks", tid, status="running", active_plan_id=pid)
        repo_coord.insert(
            "plan_items",
            id=item_id,
            plan_id=pid,
            item_key="a",
            position=0,
            title="A",
            role="",
            prompt="p",
            depends_on_item_ids=[],
            node_refs=[],
            executor="codex",
            model="",
            provider="",
            max_steps=10,
            execution_location="direct",
            permission_mode="read-only",
            allowed_scope=[],
            inputs=[],
            acceptance_criteria=[],
            expected_handoff=[],
            frozen={},
        )
        repo_coord.insert(
            "plan_item_attempts",
            id=att1,
            plan_id=pid,
            item_id=item_id,
            attempt=1,
            dispatch_key="disp_fb_1",
            status="running",
            session_id=sid,
            run_id=rid,
            checkout_id=env.checkout_id,
            created_at=now_iso,
            updated_at=now_iso,
        )

        diff = client.get(
            "/api/repo/git/diff",
            params={"checkout_id": env.checkout_id, "path": "shared.py", "compare": "unstaged"},
        ).json()
        fp = diff["content_fingerprint"]

        # Valid line feedback succeeds & records anchor payload
        ok = client.post(
            f"/api/checkouts/{env.checkout_id}/feedback",
            json={
                "task_id": tid,
                "item_id": item_id,
                "attempt_id": att1,
                "plan_revision": 1,
                "path": "shared.py",
                "compare": "unstaged",
                "side": "new",
                "line_start": 1,
                "line_end": 2,
                "expected_fingerprint": fp,
                "content": "Add unit test for line1 change",
            },
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["anchor"]["content_fingerprint"] == fp
        assert ok.json()["anchor"]["line_start"] == 1

        # Modify file -> stale fingerprint rejected with 409 diff_changed!
        (wt / "shared.py").write_text("line1 = 'CHANGED_AGAIN'\nline2 = 2\nline3 = 3\n", encoding="utf-8")
        stale_fp = client.post(
            f"/api/checkouts/{env.checkout_id}/feedback",
            json={
                "task_id": tid,
                "item_id": item_id,
                "attempt_id": att1,
                "plan_revision": 1,
                "path": "shared.py",
                "compare": "unstaged",
                "side": "new",
                "line_start": 1,
                "line_end": 2,
                "expected_fingerprint": fp,
                "content": "Stale comment",
            },
        )
        assert stale_fp.status_code == 409
        assert stale_fp.json()["detail"]["reason"] == "diff_changed"

        # Retry item (attempt 2) -> feedback addressed to old att1 rejected (never auto-forwarded!)
        fp2 = client.get(
            "/api/repo/git/diff",
            params={"checkout_id": env.checkout_id, "path": "shared.py", "compare": "unstaged"},
        ).json()["content_fingerprint"]
        repo_coord.update("plan_item_attempts", att1, status="failed")
        repo_coord.pending(pid, item_id, 2)
        stale_rec = client.post(
            f"/api/checkouts/{env.checkout_id}/feedback",
            json={
                "task_id": tid,
                "item_id": item_id,
                "attempt_id": att1,
                "plan_revision": 1,
                "path": "shared.py",
                "compare": "unstaged",
                "side": "new",
                "line_start": 1,
                "line_end": 2,
                "expected_fingerprint": fp2,
                "content": "Should not forward to attempt 2",
            },
        )
        assert stale_rec.status_code == 409
        assert stale_rec.json()["detail"]["reason"] == "recipient_changed"
