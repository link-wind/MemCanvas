"""M4 full multi-agent collaboration acceptance tests (Tasks 6.1 - 6.4).

Exercises real temporary Git repositories, real managed Git worktrees, real subprocess
coding CLI execution (via MEMCANVAS_CUSTOM_CODING_CMD), real SQLite persistence,
local automation rules, sidecar restart recovery, and MCP long-term memory reuse.
"""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from memcanvas.engine.repo_sync import bind_workspace_repo
from memcanvas_mcp.server import MemCanvasMCPServer
from memcanvas_server.app import create_app
from memcanvas_server.coding import worktree as wt_mod
from memcanvas_server.orchestration.automation import evaluate_automation_event
from memcanvas_server.orchestration.drafting import capabilities


def _git(repo: Path, *args: str, input_text: str | None = None) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        input=input_text,
        text=True,
        capture_output=True,
        check=True,
        timeout=15,
    ).stdout.strip()


def _commit_all(repo: Path, message: str = "commit") -> str:
    _git(repo, "add", "--all")
    _git(
        repo,
        "-c",
        "user.name=MemCanvas Test",
        "-c",
        "user.email=tests@example.invalid",
        "commit",
        "-m",
        message,
    )
    return _git(repo, "rev-parse", "HEAD")


def _make_git_repo(tmp_path: Path) -> Path:
    repo = (tmp_path / "repo").resolve()
    repo.mkdir()
    (repo / "packaging.py").write_text("MODE = 'onefile'\n", encoding="utf-8")
    (repo / "warmup.py").write_text("WARMUP = 'eager'\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_startup.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    _git(repo, "init", "--initial-branch=main")
    _commit_all(repo, "Initial engine startup repo")
    return repo


def _install_fake_cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, source: str) -> Path:
    script = tmp_path / "fake_codex_cli.py"
    script.write_text(f"#!{sys.executable}\n" + source.lstrip(), encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setenv("MEMCANVAS_CODEX_BIN", str(script))
    monkeypatch.setenv(
        "MEMCANVAS_CUSTOM_CODING_CMD",
        shlex.join([sys.executable, "-u", str(script)]),
    )
    return script


def _wait_for_snapshot(
    client: TestClient,
    task_id: str,
    predicate: Any,
    timeout: float = 12.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        resp = client.get(f"/api/tasks/{task_id}/snapshot")
        assert resp.status_code == 200, resp.text
        last = resp.json()
        if predicate(last):
            return last
        time.sleep(0.08)
    raise AssertionError(f"Timed out waiting for task snapshot condition; last={json.dumps(last, indent=2)}")


def _item_by_key(snap: dict[str, Any], key: str) -> dict[str, Any]:
    return next(i for i in snap["items"] if i["item_key"] == key)


def _latest_attempt(snap: dict[str, Any], key: str) -> dict[str, Any]:
    matching = [a for a in snap["attempts"] if a["item_key"] == key]
    assert matching, f"No attempts for {key}"
    return matching[-1]


# ---------------------------------------------------------------------------
# Task 6.1: Parallel write tasks, managed worktrees, direct-write mutex,
#           real capability check & worktree creation failure isolation
# ---------------------------------------------------------------------------

def test_m4_parallel_worktree_writes_direct_mutex_and_failure_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_git_repo(tmp_path)
    state_dir = tmp_path / "cli_state"
    state_dir.mkdir()

    cli_source = f"""
import json, subprocess, sys, time
from pathlib import Path

task = sys.stdin.read()
cwd = Path.cwd()
state_dir = Path({str(state_dir)!r})

if "ITEM_PACKAGING" in task:
    (state_dir / "a_started").write_text(str(cwd), encoding="utf-8")
    Path("packaging.py").write_text("MODE = 'onedir'\\n", encoding="utf-8")
    subprocess.run(["git", "add", "packaging.py"], check=True)
    subprocess.run(
        ["git", "-c", "user.name=Bot", "-c", "user.email=bot@example.invalid",
         "commit", "-m", "switch packaging to onedir"],
        check=True,
    )
    print("Switched packaging to onedir in worktree.")
elif "ITEM_WARMUP" in task:
    (state_dir / "b_started").write_text(str(cwd), encoding="utf-8")
    Path("warmup.py").write_text("WARMUP = 'lazy'\\n", encoding="utf-8")
    subprocess.run(["git", "add", "warmup.py"], check=True)
    subprocess.run(
        ["git", "-c", "user.name=Bot", "-c", "user.email=bot@example.invalid",
         "commit", "-m", "make warmup lazy"],
        check=True,
    )
    print("Made warmup lazy in worktree.")
elif "DIRECT_WRITER" in task:
    (state_dir / "direct_log.txt").open("a", encoding="utf-8").write("start\\n")
    time.sleep(0.15)
    (state_dir / "direct_log.txt").open("a", encoding="utf-8").write("end\\n")
    print("Direct task finished.")
else:
    print("Default ok")
"""
    _install_fake_cli(monkeypatch, tmp_path, cli_source)
    ws_dir = tmp_path / "workspace"
    bind_workspace_repo(ws_dir, repo)
    app = create_app(ws_dir, allow_any_workspace=True)

    with TestClient(app) as client:
        cid = client.post("/api/canvases", json={"title": "M4-6.1"}).json()["id"]

        # 1. Real capability check: codex supports read-only + write + worktree;
        #    custom supports write + worktree (NOT read-only)
        caps = capabilities(app.state.memcanvas)
        assert "builtin" not in caps
        assert caps["codex"]["available"] is True
        assert caps["codex"]["read_only"] is True
        assert caps["codex"]["write"] is True
        assert caps["codex"]["worktree"] is True
        assert caps["custom"]["available"] is True
        assert caps["custom"]["read_only"] is False
        assert caps["custom"]["write"] is True

        # 2. Validation catches parallel direct write conflict, overlapping scopes & hard isolation
        bad = client.post(
            f"/api/canvases/{cid}/tasks",
            json={
                "goal": "Validate write constraints",
                "max_concurrency": 2,
                "items": [
                    {
                        "item_key": "d1",
                        "prompt": "DIRECT_WRITER 1",
                        "executor": "custom",
                        "execution_location": "direct",
                        "permission_mode": "auto",
                        "allowed_scope": ["packaging.py"],
                    },
                    {
                        "item_key": "d2",
                        "prompt": "DIRECT_WRITER 2",
                        "executor": "custom",
                        "execution_location": "direct",
                        "permission_mode": "auto",
                        "allowed_scope": ["warmup.py"],
                    },
                    {
                        "item_key": "hard",
                        "prompt": "Need hard isolation",
                        "executor": "custom",
                        "execution_location": "worktree",
                        "permission_mode": "auto",
                        "allowed_scope": ["tests"],
                        "hard_path_isolation": True,
                    },
                ],
            },
        ).json()
        err_codes = {e["code"] for e in bad["errors"]}
        assert "parallel_direct_write_conflict" in err_codes
        assert "hard_path_isolation_unsupported" in err_codes

        # 3. Worktree creation failure isolates ONLY the failing branch; never falls back to main!
        orig_create = wt_mod.create_worktree
        fail_once = {"failed_a": False}

        def _flaky_create_worktree(ws, directory, root, run_id):
            run = ws.runs.get_run(run_id)
            if "ITEM_PACKAGING" in run.prompt and not fail_once["failed_a"]:
                fail_once["failed_a"] = True
                raise RuntimeError("simulated git worktree add failure")
            return orig_create(ws, directory, root, run_id)

        monkeypatch.setattr("memcanvas_server.run_manager.create_worktree", _flaky_create_worktree)

        t_iso = client.post(
            f"/api/canvases/{cid}/tasks",
            json={
                "goal": "Parallel worktree write with failure isolation",
                "max_concurrency": 2,
                "items": [
                    {
                        "item_key": "a",
                        "title": "Packaging",
                        "prompt": "ITEM_PACKAGING switch to onedir",
                        "executor": "custom",
                        "execution_location": "worktree",
                        "permission_mode": "auto",
                        "allowed_scope": ["packaging.py"],
                    },
                    {
                        "item_key": "b",
                        "title": "Warmup",
                        "prompt": "ITEM_WARMUP switch to lazy",
                        "executor": "custom",
                        "execution_location": "worktree",
                        "permission_mode": "auto",
                        "allowed_scope": ["warmup.py"],
                    },
                    {
                        "item_key": "d",
                        "title": "Depends on A only",
                        "prompt": "Downstream of A",
                        "depends_on": ["a"],
                        "executor": "codex",
                        "transport": "stream-json",
                        "execution_location": "direct",
                        "permission_mode": "read-only",
                    },
                ],
            },
        ).json()
        tid = t_iso["task"]["id"]
        assert t_iso["errors"] == []

        conf = client.post(
            f"/api/tasks/{tid}/confirm",
            json={
                "confirmation_key": "m4-iso-1",
                "draft_revision": t_iso["draft"]["revision"],
                "plan_digest": t_iso["draft"]["plan_digest"],
                "expected_working_rev": t_iso["draft"]["frozen_rev"],
            },
        )
        assert conf.status_code == 200, conf.text

        snap = _wait_for_snapshot(
            client,
            tid,
            lambda s: _item_by_key(s, "a")["status"] == "failed"
            and _item_by_key(s, "b")["status"] == "awaiting_verification",
        )
        # Branch A failed without touching main checkout; dependent D stays pending/blocked; B succeeded in its own worktree!
        assert _item_by_key(snap, "d")["status"] == "pending"
        assert _latest_attempt(snap, "a")["checkout_id"] is None
        assert _latest_attempt(snap, "b")["checkout_id"] is not None
        assert (state_dir / "a_started").exists() is False
        assert (state_dir / "b_started").exists() is True
        assert str(repo) != (state_dir / "b_started").read_text(encoding="utf-8")
        # Main working tree remained completely untouched (no silent fallback!)
        assert (repo / "packaging.py").read_text(encoding="utf-8") == "MODE = 'onefile'\n"
        assert (repo / "warmup.py").read_text(encoding="utf-8") == "WARMUP = 'eager'\n"
        assert _git(repo, "status", "--porcelain") == ""


# ---------------------------------------------------------------------------
# Task 6.2: Downstream commit gate, external target drift re-verification,
#           plan withdrawal, mid-execution sidecar restart & duplicate notify
# ---------------------------------------------------------------------------

def test_m4_downstream_commit_gate_drift_withdraw_and_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_git_repo(tmp_path)
    run_log = tmp_path / "runs.log"

    cli_source = f"""
import subprocess, sys
from pathlib import Path

task = sys.stdin.read()
log = Path({str(run_log)!r})
if "ITEM_A" in task:
    Path("packaging.py").write_text("MODE = 'onedir'\\n", encoding="utf-8")
    subprocess.run(["git", "add", "packaging.py"], check=True)
    subprocess.run(
        ["git", "-c", "user.name=Bot", "-c", "user.email=bot@example.invalid",
         "commit", "--allow-empty", "-m", "feat: onedir"],
        check=True,
    )
    log.open("a").write("A\\n")
    print("A done")
elif "ITEM_C" in task:
    log.open("a").write("C\\n")
    print("C regression ok")
"""
    _install_fake_cli(monkeypatch, tmp_path, cli_source)
    ws_dir = tmp_path / "workspace"
    bind_workspace_repo(ws_dir, repo)
    app = create_app(ws_dir, allow_any_workspace=True)

    with TestClient(app) as client:
        cid = client.post("/api/canvases", json={"title": "M4-6.2"}).json()["id"]
        created = client.post(
            f"/api/canvases/{cid}/tasks",
            json={
                "goal": "Verify upstream merge gate and external drift guard",
                "max_concurrency": 2,
                "items": [
                    {
                        "item_key": "a",
                        "title": "Edit A",
                        "prompt": "ITEM_A update packaging",
                        "executor": "custom",
                        "execution_location": "worktree",
                        "permission_mode": "auto",
                        "allowed_scope": ["packaging.py"],
                    },
                    {
                        "item_key": "c",
                        "title": "Regression C",
                        "prompt": "ITEM_C run checks",
                        "depends_on": ["a"],
                        "executor": "codex",
                        "transport": "stream-json",
                        "execution_location": "direct",
                        "permission_mode": "read-only",
                    },
                ],
            },
        ).json()
        tid = created["task"]["id"]
        client.post(
            f"/api/tasks/{tid}/confirm",
            json={
                "confirmation_key": "m4-gate-1",
                "draft_revision": created["draft"]["revision"],
                "plan_digest": created["draft"]["plan_digest"],
                "expected_working_rev": created["draft"]["frozen_rev"],
            },
        )
        snap = _wait_for_snapshot(
            client, tid, lambda s: _item_by_key(s, "a")["status"] == "awaiting_verification"
        )
        item_a = _item_by_key(snap, "a")
        att_a = _latest_attempt(snap, "a")
        wt_a = att_a["checkout_id"]
        assert wt_a is not None

        # Verify A BEFORE merging -> C MUST stay blocked with upstream_merge_required!
        v = client.post(
            f"/api/tasks/{tid}/items/{item_a['id']}/verify",
            json={"expected_attempt": 1, "attempt_id": att_a["id"]},
        )
        assert v.status_code == 200, v.text
        snap_pre_merge = client.get(f"/api/tasks/{tid}/snapshot").json()
        item_c = _item_by_key(snap_pre_merge, "c")
        assert item_c["status"] == "pending"
        assert "upstream_merge_required" in snap_pre_merge["blocking_reasons"].get(item_c["id"], [])

        # Land an EXTERNAL commit on main BEFORE merging A / running C -> target commit drift!
        (repo / "external.txt").write_text("unplanned change\n", encoding="utf-8")
        _commit_all(repo, "external commit")
        # Even if we now reconcile & merge A on top of external commit, wait: let's test external commit AFTER merge!
        # First reset main back to draft base so A fast-forwards cleanly, THEN add external commit to test post-merge drift!
        _git(repo, "reset", "--hard", created["draft"]["base_sha"])

        # Pause task first so we can land external commit after merge and verify C refuses to launch on drifted HEAD
        assert client.post(f"/api/tasks/{tid}/pause").status_code == 200
        m = client.post(f"/api/checkouts/{wt_a}/merge", json={})
        assert m.status_code == 200, m.text

        # Land external commit H_ext on main after A merged
        (repo / "external.txt").write_text("drifted after merge\n", encoding="utf-8")
        _commit_all(repo, "external drift after merge")

        # Resume task -> C must be blocked/marked stale because HEAD drifted outside expected plan commits!
        assert client.post(f"/api/tasks/{tid}/resume").status_code == 200
        snap_drift = client.get(f"/api/tasks/{tid}/snapshot").json()
        assert _item_by_key(snap_drift, "c")["status"] == "pending"
        assert "target_commit_changed" in snap_drift["blocking_reasons"].get(item_c["id"], []) or _item_by_key(snap_drift, "c")["stale"]
        assert "C" not in run_log.read_text(encoding="utf-8")

        # Withdraw / cancel plan cleanly
        assert client.post(f"/api/tasks/{tid}/cancel").status_code == 200
        snap_cancelled = client.get(f"/api/tasks/{tid}/snapshot").json()
        assert snap_cancelled["task"]["status"] == "cancelled"
        assert _item_by_key(snap_cancelled, "c")["status"] == "cancelled"

        # Sidecar crash & restart recovery test:
        # Insert an active running attempt + checkout lease owned by a dead sidecar instance
        ws = app.state.memcanvas.workspace
        t2 = client.post(
            f"/api/canvases/{cid}/tasks",
            json={
                "goal": "Mid-execution crash recovery",
                "items": [
                    {
                        "item_key": "r1",
                        "prompt": "ITEM_A",
                        "executor": "custom",
                        "execution_location": "worktree",
                        "permission_mode": "auto",
                        "allowed_scope": ["packaging.py"],
                    }
                ],
            },
        ).json()
        tid2 = t2["task"]["id"]
        client.post(
            f"/api/tasks/{tid2}/confirm",
            json={
                "confirmation_key": "m4-crash-1",
                "draft_revision": t2["draft"]["revision"],
                "plan_digest": t2["draft"]["plan_digest"],
                "expected_working_rev": t2["draft"]["frozen_rev"],
            },
        )
        snap2 = _wait_for_snapshot(
            client, tid2, lambda s: _item_by_key(s, "r1")["status"] == "awaiting_verification"
        )
        att_r1 = _latest_attempt(snap2, "r1")
        dead_owner = "deadbeef" * 4
        with ws.store.transaction() as db:
            db.execute(
                "UPDATE agent_runs SET status='running', owner_instance_id=? WHERE id=?",
                (dead_owner, att_r1["run_id"]),
            )
            db.execute(
                "UPDATE plan_item_attempts SET status='running', owner_instance_id=? WHERE id=?",
                (dead_owner, att_r1["id"]),
            )
            db.execute(
                "UPDATE orchestration_plans SET status='running', owner_instance_id=? WHERE id=?",
                (dead_owner, snap2["active_plan"]["id"]),
            )
            db.execute(
                "UPDATE coordination_tasks SET status='running' WHERE id=?",
                (tid2,),
            )
        ws.runs.acquire_checkout_lease(
            lease_id="lease_dead_sidecar",
            checkout_id=att_r1["checkout_id"],
            role="writer",
            run_id=att_r1["run_id"],
            owner_instance_id=dead_owner,
        )

    # Reopen brand-new ServerState (simulated sidecar restart!)
    app2 = create_app(ws_dir, allow_any_workspace=True)
    with TestClient(app2) as client2:
        snap_rec = client2.get(f"/api/tasks/{tid2}/snapshot").json()
        assert snap_rec["task"]["status"] == "paused"
        assert snap_rec["active_plan"]["owner_instance_id"] is None
        assert _latest_attempt(snap_rec, "r1")["status"] == "interrupted"
        # Lease held by dead sidecar was released cleanly on restart!
        active_leases = app2.state.memcanvas.workspace.runs.list_checkout_leases(
            att_r1["checkout_id"], active_only=True
        )
        assert active_leases == []


# ---------------------------------------------------------------------------
# Task 6.3: Local event rules, exact-once dedup, disable, no loops, no authority
# ---------------------------------------------------------------------------

def test_m4_local_automation_rules_dedup_disable_and_zero_authority(tmp_path: Path) -> None:
    ws_dir = tmp_path / "workspace"
    app = create_app(ws_dir, allow_any_workspace=True)

    with TestClient(app) as client:
        cid = client.post("/api/canvases", json={"title": "M4-6.3"}).json()["id"]

        # Forbidden actions rejected strictly (422)
        for forbidden in ("execute", "merge", "approve", "accept_memory", "send_external"):
            resp = client.post(
                f"/api/canvases/{cid}/automation-rules",
                json={"name": "Bad", "event_type": "attempt.failed", "action_type": forbidden},
            )
            assert resp.status_code == 422

        # Create valid reminder & pending-memory-draft rules
        r_fail = client.post(
            f"/api/canvases/{cid}/automation-rules",
            json={
                "name": "Failure reminder",
                "event_type": "attempt.failed",
                "action_type": "reminder",
            },
        ).json()
        r_ver = client.post(
            f"/api/canvases/{cid}/automation-rules",
            json={
                "name": "Verify memory draft",
                "event_type": "item.verified",
                "action_type": "draft_memory_candidate",
            },
        ).json()

        # Fire attempt.failed event once, then replay exact same source_event_id -> processed ONLY ONCE!
        state = app.state.memcanvas
        res1 = evaluate_automation_event(
            state, cid, "attempt.failed", "evt_dup_1", {"item_key": "b", "error": "boom"}
        )
        res2 = evaluate_automation_event(
            state, cid, "attempt.failed", "evt_dup_1", {"item_key": "b", "error": "boom"}
        )
        assert len(res1) == 1
        assert len(res2) == 0
        # Anti-loop: automation-originated events are always ignored
        assert evaluate_automation_event(
            state, cid, "attempt.failed", "evt_loop_1", {"item_key": "b"}, origin="automation"
        ) == []

        results = client.get(f"/api/automation-rules/{r_fail['id']}/results").json()
        assert len(results) == 1
        assert "boom" in results[0]["summary"]
        # Zero side-effects: zero runs started
        assert client.get(f"/api/canvases/{cid}/agent/runs").json() == []

        # Disable rule -> new events MUST NOT trigger!
        toggled = client.patch(f"/api/automation-rules/{r_fail['id']}", json={"enabled": False}).json()
        assert toggled["enabled"] is False
        assert evaluate_automation_event(
            state, cid, "attempt.failed", "evt_after_disable", {"item_key": "b", "error": "ignored"}
        ) == []
        assert len(client.get(f"/api/automation-rules/{r_fail['id']}/results").json()) == 1
        assert r_ver["enabled"] is True


# ---------------------------------------------------------------------------
# Task 6.4: FULL M4 Acceptance — bot-home.html engine startup scenario end-to-end!
# ---------------------------------------------------------------------------

def test_m4_full_collaboration_engine_startup_acceptance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 6.4 end-to-end acceptance:
    Goal -> edit plan -> parallel worktree edits (A & B) -> decision/reply -> retry B ->
    line-level diff feedback on A -> merge A (H->H1) -> divergent B reconciled to B',
    retested & merged (H1->H2) -> human verify A & B -> regression C runs ONCE on H2 ->
    automation drafts memory -> selective accept & reject -> new session & MCP reuse!
    """
    repo = _make_git_repo(tmp_path)
    state_dir = tmp_path / "scenario_state"
    state_dir.mkdir()

    cli_source = f"""
import json, subprocess, sys
from pathlib import Path

task = sys.stdin.read()
sdir = Path({str(state_dir)!r})

if "SCENARIO_A_PACKAGING" in task:
    Path("packaging.py").write_text("MODE = 'onedir'\\nSTARTUP_TARGET_MS = 300\\n", encoding="utf-8")
    subprocess.run(["git", "add", "packaging.py"], check=True)
    subprocess.run(
        ["git", "-c", "user.name=AgentA", "-c", "user.email=a@example.invalid",
         "commit", "-m", "feat(packaging): keep onedir mode for 291ms handshake"],
        check=True,
    )
    print("Packaging switched to onedir; handshake benchmark 291ms.")
elif "SCENARIO_B_WARMUP" in task:
    counter_file = sdir / "b_calls"
    calls = int(counter_file.read_text()) + 1 if counter_file.exists() else 1
    counter_file.write_text(str(calls))
    if calls == 1:
        print("Transient warmup probe failure", file=sys.stderr)
        sys.exit(2)
    Path("warmup.py").write_text("WARMUP = 'lazy'\\nRECONNECT_BACKOFF_MS = 250\\n", encoding="utf-8")
    subprocess.run(["git", "add", "warmup.py"], check=True)
    subprocess.run(
        ["git", "-c", "user.name=AgentB", "-c", "user.email=b@example.invalid",
         "commit", "-m", "feat(warmup): lazy warmup with 250ms reconnect backoff"],
        check=True,
    )
    print("Warmup made lazy with 250ms reconnect backoff.")
elif "SCENARIO_C_REGRESSION" in task:
    c_file = sdir / "c_runs.jsonl"
    pkg = Path("packaging.py").read_text(encoding="utf-8")
    warm = Path("warmup.py").read_text(encoding="utf-8")
    head = subprocess.run(["git", "rev-parse", "HEAD"], text=True, capture_output=True, check=True).stdout.strip()
    assert "MODE = 'onedir'" in pkg, f"Missing A merge in packaging.py: {{pkg}}"
    assert "WARMUP = 'lazy'" in warm, f"Missing B merge in warmup.py: {{warm}}"
    c_file.open("a", encoding="utf-8").write(json.dumps({{"head": head, "prompt": task}}) + "\\n")
    print(f"Regression C passed on {{head[:8]}}: onedir + lazy warmup verified.")
"""
    _install_fake_cli(monkeypatch, tmp_path, cli_source)
    ws_dir = tmp_path / "workspace"
    bind_workspace_repo(ws_dir, repo)
    app = create_app(ws_dir, allow_any_workspace=True)

    with TestClient(app) as client:
        # Prepare canvas with module node Boot Engine
        cid = client.post("/api/canvases", json={"title": "Engine Startup"}).json()["id"]
        rev = client.get(f"/api/canvases/{cid}").json()["canvas"]["working_rev"]
        boot_node = client.post(
            f"/api/canvases/{cid}/nodes",
            json={
                "kind": "module",
                "title": "Boot Engine",
                "content": "Desktop sidecar packaging & warmup coordinator",
                "expected_rev": rev,
            },
        ).json()["node"]

        # Enable local event rules (Task 6.3)
        r_fail = client.post(
            f"/api/canvases/{cid}/automation-rules",
            json={
                "name": "Failure reminder",
                "event_type": "attempt.failed",
                "action_type": "reminder",
            },
        ).json()
        r_ver = client.post(
            f"/api/canvases/{cid}/automation-rules",
            json={
                "name": "Auto draft memory on verify",
                "event_type": "item.verified",
                "action_type": "draft_memory_candidate",
            },
        ).json()

        # 1. Submit goal from Bot Home referencing Boot Engine module
        created = client.post(
            f"/api/canvases/{cid}/tasks",
            json={
                "goal": "Optimize MemCanvas desktop startup latency without losing reliability",
                "references": [{"kind": "node", "node_id": boot_node["id"]}],
                "items": [
                    {
                        "item_key": "a",
                        "title": "Packaging optimization",
                        "prompt": "SCENARIO_A_PACKAGING switch to onedir",
                        "executor": "custom",
                        "execution_location": "worktree",
                        "permission_mode": "auto",
                        "allowed_scope": ["packaging.py"],
                        "node_refs": [boot_node["id"]],
                    }
                ],
            },
        ).json()
        tid = created["task"]["id"]

        # 2. Edit plan: add parallel worktree B (warmup) + downstream regression C (depends on A & B)
        edited = client.post(
            f"/api/tasks/{tid}/drafts",
            json={
                "action": "save",
                "max_concurrency": 2,
                "items": [
                    {
                        "item_key": "a",
                        "title": "Packaging optimization",
                        "prompt": "SCENARIO_A_PACKAGING switch to onedir",
                        "executor": "custom",
                        "execution_location": "worktree",
                        "permission_mode": "auto",
                        "allowed_scope": ["packaging.py"],
                        "node_refs": [boot_node["id"]],
                    },
                    {
                        "item_key": "b",
                        "title": "Warmup & reconnect policy",
                        "prompt": "SCENARIO_B_WARMUP implement lazy warmup",
                        "executor": "custom",
                        "execution_location": "worktree",
                        "permission_mode": "auto",
                        "allowed_scope": ["warmup.py"],
                        "node_refs": [boot_node["id"]],
                    },
                    {
                        "item_key": "c",
                        "title": "Startup regression check",
                        "prompt": "SCENARIO_C_REGRESSION verify onedir + lazy warmup on merged HEAD",
                        "depends_on": ["a", "b"],
                        "executor": "codex",
                        "transport": "stream-json",
                        "execution_location": "direct",
                        "permission_mode": "read-only",
                        "node_refs": [boot_node["id"]],
                    },
                ],
            },
        ).json()
        assert edited["errors"] == []

        # 3. Confirm plan -> parallel worktree execution of A and B!
        conf = client.post(
            f"/api/tasks/{tid}/confirm",
            json={
                "confirmation_key": "engine-startup-confirm-1",
                "draft_revision": edited["draft"]["revision"],
                "plan_digest": edited["draft"]["plan_digest"],
                "expected_working_rev": edited["draft"]["frozen_rev"],
            },
        )
        assert conf.status_code == 200, conf.text

        # Wait for A awaiting_verification & B attempt #1 failed (triggers failure reminder rule!)
        snap1 = _wait_for_snapshot(
            client,
            tid,
            lambda s: _item_by_key(s, "a")["status"] == "awaiting_verification"
            and _item_by_key(s, "b")["status"] == "failed",
        )
        fail_results = client.get(f"/api/automation-rules/{r_fail['id']}/results").json()
        assert len(fail_results) == 1
        assert fail_results[0]["action_type"] == "reminder"

        # 4. Retry B (attempt #2) -> completes in its own managed worktree!
        item_b = _item_by_key(snap1, "b")
        att_b1 = _latest_attempt(snap1, "b")
        retry_resp = client.post(
            f"/api/tasks/{tid}/items/{item_b['id']}/retry",
            json={"expected_attempt": 1, "attempt_id": att_b1["id"]},
        )
        assert retry_resp.status_code == 200, retry_resp.text
        snap2 = _wait_for_snapshot(
            client, tid, lambda s: _item_by_key(s, "b")["status"] == "awaiting_verification"
        )
        att_a = _latest_attempt(snap2, "a")
        att_b2 = _latest_attempt(snap2, "b")
        assert att_b2["attempt"] == 2
        wt_a = att_a["checkout_id"]
        wt_b = att_b2["checkout_id"]
        assert wt_a and wt_b and wt_a != wt_b

        # 5. Decision / reply on B while A stays unaffected
        dec_resp = client.post(
            f"/api/tasks/{tid}/decisions",
            json={
                "item_id": item_b["id"],
                "attempt_id": att_b2["id"],
                "run_id": att_b2["run_id"],
                "plan_revision": snap2["active_plan"]["draft_revision"],
                "prompt": "Confirm 250ms reconnect backoff strategy?",
                "options": ["Use 250ms backoff", "Disable retry"],
                "blocking_item_ids": [item_b["id"]],
            },
        )
        assert dec_resp.status_code == 200, dec_resp.text
        dec = dec_resp.json()
        res_dec = client.post(
            f"/api/tasks/{tid}/decisions/{dec['id']}/resolve",
            json={
                "expected_version": dec["version"],
                "attempt_id": att_b2["id"],
                "resolution": "Use 250ms backoff",
            },
        )
        assert res_dec.status_code == 200, res_dec.text

        # 6. Line-level diff feedback on A's worktree
        diff_a = client.get(
            f"/api/checkouts/{wt_a}/diff",
            params={"path": "packaging.py", "compare": "branch"},
        ).json()
        fb = client.post(
            f"/api/checkouts/{wt_a}/feedback",
            json={
                "task_id": tid,
                "item_id": _item_by_key(snap2, "a")["id"],
                "attempt_id": att_a["id"],
                "plan_revision": snap2["active_plan"]["draft_revision"],
                "path": "packaging.py",
                "compare": "branch",
                "side": "new",
                "line_start": 1,
                "line_end": 2,
                "expected_fingerprint": diff_a["content_fingerprint"],
                "content": "Looks clean, keep STARTUP_TARGET_MS = 300.",
            },
        )
        assert fb.status_code == 200, fb.text

        # 7. Divergent merge:
        #    7a. Merge A cleanly (H -> H1)
        pf_a = client.post(f"/api/checkouts/{wt_a}/preflight").json()
        assert pf_a["can_fast_forward"] is True
        m_a = client.post(f"/api/checkouts/{wt_a}/merge", json={}).json()
        sha_h1 = m_a["head_sha"]
        assert _git(repo, "rev-parse", "HEAD") == sha_h1

        #    7b. Preflight B -> diverged! Create reconciled candidate B' on H1, mark retested, merge B' (H1 -> H2)
        pf_b = client.post(f"/api/checkouts/{wt_b}/preflight").json()
        assert pf_b["diverged"] is True
        assert pf_b["can_fast_forward"] is False

        cand_b_resp = client.post(f"/api/checkouts/{wt_b}/reconcile-candidate")
        assert cand_b_resp.status_code == 200, cand_b_resp.text
        cand_b = cand_b_resp.json()
        wt_b_prime = cand_b["candidate"]["id"]
        b_prime_head = cand_b["candidate_sha"]

        retest = client.post(
            f"/api/checkouts/{wt_b_prime}/mark-retested",
            json={"tested_sha": b_prime_head, "test_summary": "pytest tests/test_startup.py passed"},
        )
        assert retest.status_code == 200, retest.text

        m_b = client.post(f"/api/checkouts/{wt_b_prime}/merge", json={}).json()
        sha_h2 = m_b["head_sha"]
        assert _git(repo, "rev-parse", "HEAD") == sha_h2
        assert sha_h2 != sha_h1

        # 8. Human verifies A & B -> regression C launches ONCE on H2 with both merged receipts!
        item_a = _item_by_key(snap2, "a")
        assert client.post(
            f"/api/tasks/{tid}/items/{item_a['id']}/verify",
            json={"expected_attempt": 1, "attempt_id": att_a["id"]},
        ).status_code == 200
        # C must still wait for B verification
        assert _item_by_key(client.get(f"/api/tasks/{tid}/snapshot").json(), "c")["status"] == "pending"

        assert client.post(
            f"/api/tasks/{tid}/items/{item_b['id']}/verify",
            json={"expected_attempt": 2, "attempt_id": att_b2["id"]},
        ).status_code == 200

        # Wait for C to run on H2 and enter awaiting_verification!
        snap3 = _wait_for_snapshot(
            client, tid, lambda s: _item_by_key(s, "c")["status"] == "awaiting_verification"
        )
        c_lines = (state_dir / "c_runs.jsonl").read_text(encoding="utf-8").strip().splitlines()
        assert len(c_lines) == 1, f"C must execute ONCE, ran {len(c_lines)} times"
        c_record = json.loads(c_lines[0])
        assert c_record["head"] == sha_h2

        att_c = _latest_attempt(snap3, "c")
        inputs_c = client.get(
            f"/api/tasks/{tid}/inputs", params={"attempt_id": att_c["id"]}
        ).json()
        upstream_by_key = {u["item_key"]: u for u in inputs_c["upstream"]}
        assert upstream_by_key["a"]["merged_sha"] == sha_h1
        assert upstream_by_key["b"]["merged_sha"] == sha_h2
        assert upstream_by_key["b"]["merged_checkout_id"] == wt_b_prime
        assert upstream_by_key["b"]["candidate_tested_sha"] == sha_h2
        result = "pytest tests/test_startup.py passed"
        assert upstream_by_key["b"]["candidate_test_summary"] == result
        assert "candidate_tested_sha" not in upstream_by_key["a"]

        # Human verifies C -> entire task reaches completed!
        item_c = _item_by_key(snap3, "c")
        assert client.post(
            f"/api/tasks/{tid}/items/{item_c['id']}/verify",
            json={"expected_attempt": 1, "attempt_id": att_c["id"]},
        ).status_code == 200
        snap_done = client.get(f"/api/tasks/{tid}/snapshot").json()
        assert snap_done["task"]["status"] == "completed"

        # 9. Automation drafted pending memory candidates on verification; add a rejected candidate too
        ver_rule_results = client.get(f"/api/automation-rules/{r_ver['id']}/results").json()
        assert len(ver_rule_results) >= 1
        cands = client.get(f"/api/canvases/{cid}/memory-candidates", params={"task_id": tid}).json()
        assert len(cands) >= 2
        assert all(c["status"] == "pending" for c in cands)
        reviewed = next(c for c in cands if c["attempt_id"] == att_b2["id"])
        assert reviewed["test_summary"] == result
        assert client.post(f"/api/tasks/{tid}/memory-candidates/generate", json={}).json() == []

        # Create an explicit candidate to reject alongside accepting the verified packaging decision
        extra = client.post(
            f"/api/tasks/{tid}/memory-candidates/generate",
            json={
                "items": [
                    {
                        "kind": "decision",
                        "title": "Drop reconnect backoff",
                        "content": "REJECTED_CLAIM_DROP_BACKOFF never retry sidecar.",
                        "attempt_id": att_b2["id"],
                        "applicable_modules": [boot_node["id"]],
                    }
                ]
            },
        ).json()
        accept_cand = next(c for c in cands if c["attempt_id"] == att_a["id"])
        reject_cand = extra[0]

        rev_now = client.get(f"/api/canvases/{cid}").json()["canvas"]["working_rev"]
        acc_res = client.post(
            f"/api/canvases/{cid}/memory-candidates/{accept_cand['id']}/review",
            json={
                "action": "accept",
                "expected_rev": rev_now,
                "title": "Keep onedir packaging mode",
                "content": "ACCEPTED_FACT_ONEDIR_291MS verified on merged HEAD.",
            },
        ).json()
        assert acc_res["candidate"]["status"] == "accepted"
        assert acc_res["snapshot_version"] >= 1

        rev_after = client.get(f"/api/canvases/{cid}").json()["canvas"]["working_rev"]
        rej_res = client.post(
            f"/api/canvases/{cid}/memory-candidates/{reject_cand['id']}/review",
            json={"action": "reject", "expected_rev": rev_after},
        ).json()
        assert rej_res["candidate"]["status"] == "rejected"

        # 10. New session compile + MCP server query -> ONLY accepted fact reused, NEVER rejected!
        compiled = client.post(
            f"/api/canvases/{cid}/compile",
            json={"query": "packaging onedir startup reconnect backoff", "token_budget": 4000},
        ).json()
        rendered_new_session = compiled.get("compiled_markdown") or json.dumps(compiled)
        assert "ACCEPTED_FACT_ONEDIR_291MS" in rendered_new_session
        assert "REJECTED_CLAIM_DROP_BACKOFF" not in rendered_new_session

        mcp = MemCanvasMCPServer(app.state.memcanvas.workspace, actor_id="human", workspace_dir=ws_dir)
        mcp_compiled = mcp.call_tool(
            "memcanvas_compile",
            {"canvas_id": cid, "query": "packaging onedir startup reconnect backoff"},
        )
        mcp_text = json.dumps(mcp_compiled, ensure_ascii=False)
        assert "ACCEPTED_FACT_ONEDIR_291MS" in mcp_text
        assert "REJECTED_CLAIM_DROP_BACKOFF" not in mcp_text

        # 11. Complete linked receipt on same task: events, files, tests, commits, worktrees & memory!
        msgs = client.get(f"/api/tasks/{tid}/messages").json()["events"]
        msg_types = {e["message_type"] for e in msgs}
        assert {"plan.confirmed", "dispatch", "retry", "directed_message", "verification", "task.completed"}.issubset(
            msg_types
        )
        assert any((e.get("payload") or {}).get("feedback_kind") == "diff_line" for e in msgs)
        assert set(snap_done["worktree_refs"]) >= {wt_a, wt_b}
        assert "packaging.py" in att_a["handoff"]["changed_files"]
        assert "warmup.py" in att_b2["handoff"]["changed_files"]
        assert acc_res["candidate"]["source_commit_sha"] == sha_h1
        assert acc_res["candidate"]["source_run_id"] == att_a["run_id"]
