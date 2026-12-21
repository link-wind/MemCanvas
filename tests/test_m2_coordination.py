"""M2 tests for drafting, approval, claims, scheduling, inbox and handoff."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from scripted_dialect import ScriptedDialect
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_server.app import create_app
from memcanvas_server.orchestration import drafting
from pydantic import ValidationError


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_git_repo(repo: Path) -> str:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")
    (repo / "app.py").write_text("print('hello')\n", encoding="utf-8")
    (repo / "README.md").write_text("# Demo\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return _git(repo, "rev-parse", "HEAD")


def _wait_until(predicate, timeout: float = 8.0, interval: float = 0.05):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"Condition not met within {timeout}s; last={last!r}")


def _make_client(tmp_path: Path, *, with_repo: bool = False):
    ws_dir = tmp_path / "ws"
    ws_dir.mkdir(parents=True, exist_ok=True)
    repo_dir = None
    head_sha = None
    if with_repo:
        repo_dir = tmp_path / "repo"
        head_sha = _init_git_repo(repo_dir)
    app = create_app(
        workspace_dir=ws_dir,
        workspaces_root=tmp_path,
        allow_any_workspace=True,
        event_poll_interval=0.05,
    )
    return app, ws_dir, repo_dir, head_sha


def test_m1_to_m2_migration_preserves_tasks_and_monotonic_numbers(tmp_path: Path):
    """Task 3.1: Existing M1 workbench_tasks with CHECK('plan','session') upgrades cleanly."""
    db_path = tmp_path / "m1.db"
    ws = MemCanvasWorkspace(db_path, local_owner_id="human")
    cid = ws.canvas.create_canvas("human", "Main").id
    ws.scope.grant("human", cid, "admin")
    # Simulate an M1-era workbench_tasks table lacking 'task' in CHECK constraint.
    with ws.store.transaction() as conn:
        conn.execute("DROP TABLE workbench_tasks")
        conn.execute(
            """CREATE TABLE workbench_tasks (
                number INTEGER PRIMARY KEY AUTOINCREMENT,
                bot_id TEXT NOT NULL REFERENCES workbench_bots(id) ON DELETE CASCADE,
                kind TEXT NOT NULL CHECK(kind IN ('plan','session')),
                source_id TEXT NOT NULL,
                UNIQUE(kind, source_id)
            )"""
        )
        ws.runs.create_session("sess_home", cid, title="Scout")
        ws.runs.create_session("sess_old", cid, title="Old chat")
        conn.execute(
            "INSERT INTO workbench_bots(id,canvas_id,home_session_id,name,role,coordinator) "
            "VALUES ('bot_1',?,'sess_home','Scout','',1)",
            (cid,),
        )
        conn.execute(
            "INSERT INTO workbench_tasks(number,bot_id,kind,source_id) "
            "VALUES (1,'bot_1','session','sess_old')"
        )
        # Simulate a previously deleted task #5 leaving sqlite_sequence at 5
        conn.execute("UPDATE sqlite_sequence SET seq=5 WHERE name='workbench_tasks'")
    ws.close()

    # Re-open with M2 schema migrations
    ws2 = MemCanvasWorkspace(db_path, local_owner_id="human")
    try:
        rows = ws2.store._conn.execute("SELECT * FROM workbench_tasks").fetchall()
        assert len(rows) == 1
        assert rows[0]["number"] == 1
        assert rows[0]["kind"] == "session"
        # Inserting a new coordination task must receive number > 5 (never reusing deleted #5)
        new_num = ws2.coordination.insert(
            "workbench_tasks", bot_id="bot_1", kind="task", source_id="task_abc"
        )
        assert new_num == 6
    finally:
        ws2.close()


def test_empty_canvas_shared_node_and_legacy_plans_coexist(tmp_path: Path, monkeypatch):
    """Task 3.1: Empty canvas (0 nodes) and two items sharing one node; canvas untouched."""
    app, ws_dir, _, _ = _make_client(tmp_path)
    ScriptedDialect(monkeypatch, app, "ok")

    with TestClient(app) as client:
        cid = client.post("/api/canvases", json={"title": "Empty"}).json()["id"]
        before_nodes = client.get(f"/api/canvases/{cid}").json()["nodes"]
        assert before_nodes == []

        # Create task with 0 node_refs on empty canvas
        created = client.post(
            f"/api/canvases/{cid}/tasks",
            json={
                "goal": "Investigate cold startup latency",
                "items": [
                    {
                        "item_key": "a",
                        "title": "Profile boot",
                        "prompt": "Profile boot time",
                        "executor": "codex",
                        "model": "m1",
                        "node_refs": [],
                    },
                    {
                        "item_key": "b",
                        "title": "Check sidecar",
                        "prompt": "Check sidecar handshake",
                        "executor": "codex",
                        "model": "m1",
                        "node_refs": [],
                    },
                ],
            },
        )
        assert created.status_code == 200, created.text
        body = created.json()
        assert body["errors"] == []
        assert body["task"]["task_number"] >= 1
        # Canvas still has 0 nodes
        assert client.get(f"/api/canvases/{cid}").json()["nodes"] == []

        # Now add one node and reference that SAME node in two separate items
        node = client.post(
            f"/api/canvases/{cid}/nodes",
            json={"expected_rev": 0, "kind": "module", "title": "Engine", "content": "Boot path"},
        ).json()
        node_id = node["node"]["id"]
        rev_before = client.get(f"/api/canvases/{cid}").json()["canvas"]["working_rev"]

        shared = client.post(
            f"/api/canvases/{cid}/tasks",
            json={
                "goal": "Two angles on same module",
                "items": [
                    {
                        "item_key": "angle1",
                        "prompt": "Check packaging",
                        "executor": "codex",
                        "node_refs": [node_id],
                    },
                    {
                        "item_key": "angle2",
                        "prompt": "Check warmup",
                        "executor": "codex",
                        "node_refs": [node_id],
                    },
                ],
            },
        )
        assert shared.status_code == 200, shared.text
        assert shared.json()["errors"] == []

        # Legacy plan entrypoint rejects writes and excludes coordination plans
        legacy = client.post(
            f"/api/canvases/{cid}/plans",
            json={"title": "Legacy Plan", "node_ids": [node_id]},
        )
        assert legacy.status_code == 410, legacy.text
        legacy_list = client.get(f"/api/canvases/{cid}/plans").json()
        assert legacy_list == []

        # Confirm coordination task and ensure canvas nodes/rev were NOT mutated
        conf = client.post(
            f"/api/tasks/{shared.json()['task']['id']}/confirm",
            json={
                "confirmation_key": "conf_shared_1",
                "draft_revision": shared.json()["draft"]["revision"],
                "plan_digest": shared.json()["plan_digest"],
            },
        )
        assert conf.status_code == 200, conf.text
        canvas_after = client.get(f"/api/canvases/{cid}").json()
        assert canvas_after["canvas"]["working_rev"] == rev_before
        assert len(canvas_after["nodes"]) == 1
        # Legacy plan list still only shows legacy plans
        assert len(client.get(f"/api/canvases/{cid}/plans").json()) == 0


def test_model_prose_normalization_does_not_relax_draft_controls():
    item = {"item_key": "a", "prompt": "Inspect", "expected_handoff": "Report"}
    with pytest.raises(ValidationError):
        drafting.Item.model_validate(item)
    for invalid in ({"depends_on": "other"}, {"permission_mode": True}, {"max_steps": "1"}):
        with pytest.raises(ValidationError):
            drafting.Proposal.model_validate_json(json.dumps({"items": [{**item, **invalid}]}))


def test_drafting_preview_generation_offline_fallback_and_validation(tmp_path: Path, monkeypatch):
    """Task 3.2 & 3.3 backend: preview scope, fenced JSON, offline/invalid output, validators."""
    app, ws_dir, repo_dir, head_sha = _make_client(tmp_path, with_repo=True)
    mode = {"behavior": "valid"}

    def _handler(text):
        if mode["behavior"] == "valid":
            payload = {
                "title": "Startup research",
                "max_concurrency": 2,
                "items": [
                    {
                        "item_key": "pack",
                        "title": "Check packaging",
                        "prompt": "Inspect packaging scripts",
                        "executor": "codex",
                        "expected_handoff": "  Report  ",
                        "inputs": "README",
                        "acceptance_criteria": "List timings",
                    },
                    {
                        "item_key": "synth",
                        "title": "Synthesize",
                        "prompt": "Combine findings",
                        "depends_on": ["pack"],
                        "executor": "custom",
                        "provider": "invented",
                        "model": "different",
                    },
                ],
            }
            return "```json\n" + json.dumps(payload) + "\n```"
        if mode["behavior"] == "malformed":
            return "not valid json at all"
        raise RuntimeError("connection refused")

    dialect = ScriptedDialect(monkeypatch, app, _handler)

    with TestClient(app) as client:
        client.post("/api/workspace/bind-repo", json={"repo_root": str(repo_dir)})
        cid = client.post("/api/canvases", json={"title": "Research"}).json()["id"]

        # Create task with file reference
        created = client.post(
            f"/api/canvases/{cid}/tasks",
            json={
                "goal": "Speed up startup",
                "references": [{"kind": "file", "path": "README.md"}],
            },
        )
        assert created.status_code == 200, created.text
        tid = created.json()["task"]["id"]

        # Preview authorization & model processing scope before calling model
        prev = client.post(
            f"/api/tasks/{tid}/drafts/preview-context",
            json={"coding_agent": "codex", "model": "m1"},
        )
        assert prev.status_code == 200, prev.text
        p = prev.json()
        assert p["base_sha"] == head_sha
        assert p["dirty_repo"] is False
        assert p["model_processing_scope"]["classification"] == "cli"
        assert p["model_processing_scope"]["provider"] == "codex"
        assert "session_logs" in p["authorization_scope"]["excluded"]
        assert p["capabilities"]["codex"]["mid_run_input"] is False
        assert p["capabilities"]["codex"]["hard_path_isolation"] is False
        assert p["task_id"] == tid and p["draft_revision"] == 1
        generate_url = f"/api/tasks/{tid}/drafts/generate"
        route = {"coding_agent": "codex", "model": "m1"}

        def reviewed_model():
            preview = client.post(f"/api/tasks/{tid}/drafts/preview-context", json=route)
            return {**route, "context_digest": preview.json()["context_digest"]}

        reviewed = {**route, "context_digest": p["context_digest"]}
        assert client.post(generate_url, json=route).status_code == 409
        assert client.post(generate_url, json={**reviewed, "model": "m2"}).status_code == 409
        assert not dialect.calls

        # Valid read-only draft generation (fenced JSON)
        gen = client.post(generate_url, json=reviewed)
        assert gen.status_code == 200, gen.text
        assert gen.json()["errors"] == []
        assert len(gen.json()["items"]) == 2
        first, second = gen.json()["items"]
        assert first["inputs"] == ["README"]
        assert first["expected_handoff"] == ["Report"]
        assert first["acceptance_criteria"] == ["List timings"]
        for item in (first, second):
            assert (item["executor"], item["model"]) == ("codex", "m1")
            assert item["permission_mode"] == "read-only" and item["provider"] == ""
        assert client.post(generate_url, json=reviewed).status_code == 409
        assert len(dialect.calls) == 1
        # Zero runs created before confirmation
        assert client.get(f"/api/canvases/{cid}/agent/runs").json() == []

        # Offline / malformed model preserves goal & creates zero runs
        mode["behavior"] = "malformed"
        bad = client.post(generate_url, json=reviewed_model())
        assert bad.status_code == 200, bad.text
        assert bad.json()["error"]["code"] == "invalid_model_output"
        assert bad.json()["task"]["goal"] == "Speed up startup"
        assert bad.json()["task"]["status"] == "needs_revision"
        assert bad.json()["items"] == gen.json()["items"]
        assert bad.json()["errors"][0]["code"] == "invalid_model_output"
        assert client.get(f"/api/canvases/{cid}/agent/runs").json() == []

        mode["behavior"] = "offline"
        off = client.post(generate_url, json=reviewed_model())
        assert off.status_code == 200
        assert off.json()["error"]["code"] == "agent_unavailable"
        assert off.json()["task"]["goal"] == "Speed up startup"
        assert off.json()["items"] == gen.json()["items"]

        # Dirty repo, dependency cycles, hard isolation, overlapping writes and path escape.
        (repo_dir / "app.py").write_text("print('dirty')\n", encoding="utf-8")
        invalid_draft = client.post(
            f"/api/tasks/{tid}/drafts",
            json={
                "action": "save",
                "items": [
                    {
                        "item_key": "x",
                        "prompt": "Write src",
                        "execution_location": "unsupported",
                        "depends_on": ["y"],
                        "executor": "codex",
                        "permission_mode": "auto",
                        "allowed_scope": ["src/a"],
                        "hard_path_isolation": True,
                    },
                    {
                        "item_key": "y",
                        "prompt": "Write src overlap",
                        "depends_on": ["x"],
                        "executor": "codex",
                        "permission_mode": "auto",
                        "allowed_scope": ["src/a/sub", "../escape"],
                    },
                ],
            },
        )
        assert invalid_draft.status_code == 200, invalid_draft.text
        inv = invalid_draft.json()
        codes = {e["code"] for e in inv["errors"]}
        assert "dirty_repo" in inv["warnings"]
        assert "dependency_cycle" in codes
        assert "hard_path_isolation_unsupported" in codes
        assert "unauthorized_scope" in codes
        # Only direct and managed worktree locations are supported.
        assert "capability_mismatch" in codes

        # Parallel overlapping write scopes (acyclic) detected explicitly
        overlap_draft = client.post(
            f"/api/tasks/{tid}/drafts",
            json={
                "action": "save",
                "items": [
                    {
                        "item_key": "w1",
                        "prompt": "Write 1",
                        "executor": "codex",
                        "permission_mode": "auto",
                        "allowed_scope": ["src/core"],
                    },
                    {
                        "item_key": "w2",
                        "prompt": "Write 2",
                        "executor": "codex",
                        "permission_mode": "auto",
                        "allowed_scope": ["src/core/engine.py"],
                    },
                ],
            },
        ).json()
        assert any(e["code"] == "overlapping_write_scope" for e in overlap_draft["errors"])


def test_full_m2_acceptance_parallel_fail_retry_old_attempt_guard_and_handoff(tmp_path: Path, monkeypatch):
    """Tasks 3.4–3.6, 3.8–3.9. Cancel, revise, run in parallel, retry and hand off."""
    app, ws_dir, _, _ = _make_client(tmp_path)

    state_flags = {
        "b_calls": 0,
        "a_started": threading.Event(),
        "b_started": threading.Event(),
        "release_ab": threading.Event(),
        "c_prompts": [],
    }

    def _handler(text):
        if "TASK_ITEM_A" in text:
            state_flags["a_started"].set()
            state_flags["release_ab"].wait(timeout=5.0)
            return "Evidence A: bundle loads ELK eagerly. api_key=sk-secret123456"
        if "TASK_ITEM_B" in text:
            state_flags["b_calls"] += 1
            call_no = state_flags["b_calls"]
            state_flags["b_started"].set()
            if call_no == 1:
                state_flags["release_ab"].wait(timeout=5.0)
                raise RuntimeError("simulated transient failure on B attempt 1")
            return "Evidence B attempt 2: sidecar warmup takes 291ms."
        if "TASK_ITEM_C" in text:
            state_flags["c_prompts"].append(text)
            return "Synthesis C complete based on A and B."
        return "fallback"

    ScriptedDialect(monkeypatch, app, _handler)

    with TestClient(app) as client:
        cid = client.post("/api/canvases", json={"title": "Empty M2"}).json()["id"]

        # 1. Create goal on empty canvas
        created = client.post(
            f"/api/canvases/{cid}/tasks",
            json={
                "goal": "Reduce desktop startup waiting time",
                "items": [
                    {
                        "item_key": "a",
                        "title": "Research A",
                        "prompt": "TASK_ITEM_A analyze bundle",
                        "executor": "codex",
                        "model": "m1",
                    }
                ],
            },
        ).json()
        tid = created["task"]["id"]

        # 2. Cancel first draft -> zero runs, zero sessions for attempts, goal preserved
        route = {"coding_agent": "codex", "model": "m1"}
        preview = client.post(f"/api/tasks/{tid}/drafts/preview-context", json=route).json()
        cancelled = client.post(
            f"/api/tasks/{tid}/drafts",
            json={"action": "cancel", "expected_revision": created["draft"]["revision"]},
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        stale = client.post(
            f"/api/tasks/{tid}/drafts/generate",
            json={**route, "context_digest": preview["context_digest"]},
        )
        assert stale.status_code == 409
        assert client.get(f"/api/canvases/{cid}/agent/runs").json() == []

        # 3. Revise draft: A and B parallel read-only, C depends on A and B
        revised = client.post(
            f"/api/tasks/{tid}/drafts",
            json={
                "action": "save",
                "max_concurrency": 2,
                "items": [
                    {
                        "item_key": "a",
                        "title": "Research A",
                        "prompt": "TASK_ITEM_A inspect bundle",
                        "executor": "codex",
                        "model": "m1",
                        "acceptance_criteria": ["list eager chunks"],
                    },
                    {
                        "item_key": "b",
                        "title": "Research B",
                        "prompt": "TASK_ITEM_B inspect sidecar",
                        "executor": "codex",
                        "model": "m1",
                        "acceptance_criteria": ["measure handshake"],
                    },
                    {
                        "item_key": "c",
                        "title": "Synthesize C",
                        "prompt": "TASK_ITEM_C synthesize A and B",
                        "depends_on": ["a", "b"],
                        "executor": "codex",
                        "model": "m1",
                    },
                ],
            },
        )
        assert revised.status_code == 200, revised.text
        rev_body = revised.json()
        assert rev_body["errors"] == []
        assert rev_body["ready_batch_item_keys"] == ["a", "b"]
        assert rev_body["queued_item_keys"] == ["c"]

        # 4. Confirm + idempotent double-click + conflicting payload guard
        conf_payload = {
            "confirmation_key": "confirm_m2_accept",
            "draft_revision": rev_body["draft"]["revision"],
            "plan_digest": rev_body["plan_digest"],
        }
        conf1 = client.post(f"/api/tasks/{tid}/confirm", json=conf_payload)
        assert conf1.status_code == 200, conf1.text
        conf2 = client.post(f"/api/tasks/{tid}/confirm", json=conf_payload)
        assert conf2.status_code == 200
        assert conf2.json()["plan_id"] == conf1.json()["plan_id"]

        # Reusing same confirmation_key with different payload -> 409
        conf_bad = client.post(
            f"/api/tasks/{tid}/confirm",
            json={**conf_payload, "plan_digest": "different_digest"},
        )
        assert conf_bad.status_code == 409

        # Confirmation lookup endpoint works
        lookup = client.get(f"/api/tasks/{tid}/confirmations/confirm_m2_accept")
        assert lookup.status_code == 200
        assert lookup.json()["plan_id"] == conf1.json()["plan_id"]

        # 5. Verify A and B BOTH started in parallel while C is still pending
        assert state_flags["a_started"].wait(timeout=5.0)
        assert state_flags["b_started"].wait(timeout=5.0)
        snap_running = client.get(f"/api/tasks/{tid}/snapshot").json()
        by_key = {i["item_key"]: i for i in snap_running["items"]}
        assert by_key["a"]["status"] == "running"
        assert by_key["b"]["status"] == "running"
        assert by_key["c"]["status"] == "pending"
        assert "dependencies" in snap_running["blocking_reasons"][by_key["c"]["id"]]

        # Directed message to running A honestly reports no mid-run input
        msg_a = client.post(
            f"/api/tasks/{tid}/messages",
            json={
                "message_type": "directed_message",
                "sender_kind": "user",
                "sender_id": "human",
                "recipient_kind": "attempt",
                "recipient_id": by_key["a"]["attempt_id"],
                "plan_revision": rev_body["draft"]["revision"],
                "item_id": by_key["a"]["id"],
                "attempt_id": by_key["a"]["attempt_id"],
                "idempotency_key": "dir_msg_1",
                "content": "Also check preload tags",
            },
        )
        assert msg_a.status_code == 200, msg_a.text
        assert msg_a.json()["delivery_status"] == "pending_no_midrun_input"
        # Same idempotency_key returns exact same event
        msg_a_dup = client.post(
            f"/api/tasks/{tid}/messages",
            json={
                "message_type": "directed_message",
                "sender_kind": "user",
                "sender_id": "human",
                "recipient_kind": "attempt",
                "recipient_id": by_key["a"]["attempt_id"],
                "plan_revision": rev_body["draft"]["revision"],
                "item_id": by_key["a"]["id"],
                "attempt_id": by_key["a"]["attempt_id"],
                "idempotency_key": "dir_msg_1",
                "content": "Also check preload tags",
            },
        )
        assert msg_a_dup.json()["event_id"] == msg_a.json()["event_id"]

        # Release A (completes) and B attempt 1 (fails)
        state_flags["release_ab"].set()

        def _snap_where(cond):
            s = client.get(f"/api/tasks/{tid}/snapshot").json()
            return s if cond(s) else None

        snap_after_ab = _wait_until(
            lambda: _snap_where(
                lambda s: (
                    {i["item_key"]: i["status"] for i in s["items"]}["a"] == "awaiting_verification"
                    and {i["item_key"]: i["status"] for i in s["items"]}["b"] == "failed"
                )
            )
        )
        by_key = {i["item_key"]: i for i in snap_after_ab["items"]}
        b_attempt1_id = by_key["b"]["attempt_id"]
        b_attempt1_run_id = by_key["b"]["run_id"]
        assert by_key["c"]["status"] == "pending"

        # 6. Retry B -> attempt 2 runs & completes; old attempt 1 preserved
        retry_res = client.post(
            f"/api/tasks/{tid}/items/{by_key['b']['id']}/retry",
            json={"expected_attempt": 1},
        )
        assert retry_res.status_code == 200, retry_res.text

        snap_b2 = _wait_until(
            lambda: _snap_where(
                lambda s: (
                    {i["item_key"]: i["status"] for i in s["items"]}["b"] == "awaiting_verification"
                )
            )
        )
        by_key = {i["item_key"]: i for i in snap_b2["items"]}
        assert by_key["b"]["attempt"] == 2
        assert by_key["c"]["status"] == "pending"
        assert len([a for a in snap_b2["attempts"] if a["item_key"] == "b"]) == 2

        # 7. Late completion_report & heartbeat from OLD B attempt 1 -> audit-only, cannot unlock C
        late_report = client.post(
            f"/api/tasks/{tid}/messages",
            json={
                "message_type": "completion_report",
                "sender_kind": "attempt",
                "sender_id": b_attempt1_id,
                "recipient_kind": "bot",
                "plan_revision": rev_body["draft"]["revision"],
                "item_id": by_key["b"]["id"],
                "attempt_id": b_attempt1_id,
                "run_id": b_attempt1_run_id,
                "content": "Late stale report",
            },
        )
        assert late_report.status_code == 200, late_report.text
        assert late_report.json()["delivery_status"] == "audit_only_stale_attempt"

        late_hb = client.post(
            f"/api/tasks/{tid}/messages",
            json={
                "message_type": "heartbeat",
                "sender_kind": "attempt",
                "sender_id": b_attempt1_id,
                "recipient_kind": "bot",
                "plan_revision": rev_body["draft"]["revision"],
                "item_id": by_key["b"]["id"],
                "attempt_id": b_attempt1_id,
                "run_id": b_attempt1_run_id,
                "content": "ping",
            },
        )
        assert late_hb.status_code == 200
        assert late_hb.json()["delivery_status"] == "audit_only_stale_attempt"

        # Messages for the superseded B attempt must never be forwarded to its replacement.
        stale_dir = client.post(
            f"/api/tasks/{tid}/messages",
            json={
                "message_type": "directed_message",
                "sender_kind": "user",
                "sender_id": "human",
                "recipient_kind": "attempt",
                "recipient_id": b_attempt1_id,
                "plan_revision": rev_body["draft"]["revision"],
                "item_id": by_key["b"]["id"],
                "attempt_id": b_attempt1_id,
                "content": "Do not forward to attempt 2",
            },
        )
        assert stale_dir.status_code == 200
        assert stale_dir.json()["delivery_status"] == "undeliverable_stale_attempt"

        # C is STILL pending!
        assert {
            i["item_key"]: i["status"]
            for i in client.get(f"/api/tasks/{tid}/snapshot").json()["items"]
        }["c"] == "pending"

        # 8. Verify A (attempt 1) -> C still pending waiting for B
        ver_a = client.post(
            f"/api/tasks/{tid}/items/{by_key['a']['id']}/verify",
            json={"expected_attempt": 1},
        )
        assert ver_a.status_code == 200, ver_a.text
        assert {i["item_key"]: i["status"] for i in ver_a.json()["items"]}["c"] == "pending"

        # 9. Verify B (attempt 2) -> C starts ONCE and completes!
        ver_b = client.post(
            f"/api/tasks/{tid}/items/{by_key['b']['id']}/verify",
            json={"expected_attempt": 2},
        )
        assert ver_b.status_code == 200, ver_b.text

        snap_c = _wait_until(
            lambda: _snap_where(
                lambda s: (
                    {i["item_key"]: i["status"] for i in s["items"]}["c"] == "awaiting_verification"
                )
            )
        )
        by_key = {i["item_key"]: i for i in snap_c["items"]}
        c_attempt_id = by_key["c"]["attempt_id"]
        assert len(state_flags["c_prompts"]) == 1  # C started exactly ONCE!

        # Inspect C's delivered inputs snapshot AND actual prompt text
        c_inputs = client.get(
            f"/api/tasks/{tid}/inputs", params={"attempt_id": c_attempt_id}
        ).json()
        upstream = {u["item_key"]: u for u in c_inputs["upstream"]}
        assert set(upstream.keys()) == {"a", "b"}
        assert upstream["a"]["upstream_attempt_id"] == by_key["a"]["attempt_id"]
        assert upstream["b"]["upstream_attempt_id"] == by_key["b"]["attempt_id"]
        assert "Evidence A" in upstream["a"]["summary"]
        assert "sk-secret123456" not in upstream["a"]["summary"]
        assert "[redacted]" in upstream["a"]["summary"]
        assert "Evidence B attempt 2" in upstream["b"]["summary"]
        assert "Evidence A" in state_flags["c_prompts"][0]
        assert "Evidence B attempt 2" in state_flags["c_prompts"][0]

        # Verify C -> task enters completed
        ver_c = client.post(
            f"/api/tasks/{tid}/items/{by_key['c']['id']}/verify",
            json={"expected_attempt": 1},
        )
        assert ver_c.status_code == 200
        assert ver_c.json()["task"]["status"] == "completed"


def test_unexpected_source_changes_block_readonly_verification(tmp_path: Path, monkeypatch):
    """Task 3.8: Read-only item cannot be verified if unexpected source modifications occurred."""
    app, ws_dir, repo_dir, _ = _make_client(tmp_path, with_repo=True)

    def _handler(text):
        # Simulate an unexpected file write during a supposedly read-only task!
        (repo_dir / "app.py").write_text("print('mutated unexpectedly')\n", encoding="utf-8")
        return "Finished research."

    ScriptedDialect(monkeypatch, app, _handler)

    with TestClient(app) as client:
        client.post("/api/workspace/bind-repo", json={"repo_root": str(repo_dir)})
        cid = client.post("/api/canvases", json={"title": "Repo"}).json()["id"]
        created = client.post(
            f"/api/canvases/{cid}/tasks",
            json={
                "goal": "Read-only audit",
                "items": [
                    {
                        "item_key": "audit",
                        "prompt": "Audit app.py",
                        "executor": "codex",
                        "model": "m1",
                    }
                ],
            },
        ).json()
        tid = created["task"]["id"]
        client.post(
            f"/api/tasks/{tid}/confirm",
            json={
                "confirmation_key": "conf_unexp",
                "draft_revision": created["draft"]["revision"],
                "plan_digest": created["plan_digest"],
            },
        )

        def _audit_ready():
            s = client.get(f"/api/tasks/{tid}/snapshot").json()
            return s if s["items"][0]["status"] == "awaiting_verification" else None

        snap = _wait_until(_audit_ready)
        item_id = snap["items"][0]["id"]
        # Verification MUST be blocked due to unexpected source modification!
        blocked = client.post(
            f"/api/tasks/{tid}/items/{item_id}/verify", json={"expected_attempt": 1}
        )
        assert blocked.status_code == 409
        assert "app.py" in blocked.json()["detail"]["unexpected_source_changes"]


def test_decisions_plain_chat_non_approval_and_mid_execution_revision(tmp_path: Path, monkeypatch):
    """Tasks 3.6–3.7. Decisions, inbox, plain chat guard and mid-execution revisions."""
    app, ws_dir, _, _ = _make_client(tmp_path)
    a_started = threading.Event()
    release_a = threading.Event()

    def _handler(text):
        if "ITEM_A" in text:
            a_started.set()
            release_a.wait(timeout=5.0)
            return "A done"
        return "Other done"

    ScriptedDialect(monkeypatch, app, _handler)

    with TestClient(app) as client:
        cid = client.post("/api/canvases", json={"title": "Rev"}).json()["id"]
        created = client.post(
            f"/api/canvases/{cid}/tasks",
            json={
                "goal": "Coordinate A then B",
                "max_concurrency": 1,
                "items": [
                    {
                        "item_key": "a",
                        "prompt": "ITEM_A run first",
                        "executor": "codex",
                        "model": "m1",
                    },
                    {
                        "item_key": "b",
                        "prompt": "ITEM_B run second",
                        "depends_on": ["a"],
                        "executor": "codex",
                        "model": "m1",
                    },
                ],
            },
        ).json()
        tid = created["task"]["id"]
        rev1 = created["draft"]["revision"]
        client.post(
            f"/api/tasks/{tid}/confirm",
            json={
                "confirmation_key": "conf_rev_1",
                "draft_revision": rev1,
                "plan_digest": created["plan_digest"],
            },
        )
        assert a_started.wait(timeout=5.0)
        snap = client.get(f"/api/tasks/{tid}/snapshot").json()
        by_key = {i["item_key"]: i for i in snap["items"]}

        # Create a pending decision blocking item B
        dec = client.post(
            f"/api/tasks/{tid}/decisions",
            json={
                "item_id": by_key["a"]["id"],
                "attempt_id": by_key["a"]["attempt_id"],
                "run_id": by_key["a"]["run_id"],
                "plan_revision": rev1,
                "prompt": "Keep manual reconnect?",
                "options": ["Yes", "No"],
                "blocking_item_ids": [by_key["b"]["id"]],
            },
        )
        assert dec.status_code == 200, dec.text
        dec_id = dec.json()["id"]

        # Unified inbox includes the decision with interaction_id
        inbox_items = client.get("/api/agent/inbox").json()
        assert any(i["interaction_id"] == dec_id for i in inbox_items)

        # bot-home includes task and pending_decision_count
        home = client.post(
            f"/api/canvases/{cid}/bot-home",
            json={"workspace_dir": str(ws_dir)},
        ).json()
        task_row = next(t for t in home["tasks"] if t["source_id"] == tid)
        assert task_row["pending_decision_count"] == 1

        # Plain chat message "可以" does NOT resolve decision or change permissions
        chat = client.post(
            f"/api/tasks/{tid}/messages",
            json={
                "message_type": "chat",
                "sender_kind": "user",
                "sender_id": "human",
                "recipient_kind": "bot",
                "plan_revision": rev1,
                "content": "可以",
            },
        )
        assert chat.status_code == 200
        assert len(client.get(f"/api/tasks/{tid}/snapshot").json()["pending_decisions"]) == 1

        # Coordinator cannot self-approve a user decision
        coord_try = client.post(
            f"/api/tasks/{tid}/decisions/{dec_id}/resolve",
            json={
                "expected_version": 1,
                "attempt_id": by_key["a"]["attempt_id"],
                "resolution": "Yes",
                "resolved_by": "coordinator",
            },
        )
        assert coord_try.status_code == 403

        # Human resolves decision once; duplicate resolution returns 409 with actual result
        res1 = client.post(
            f"/api/tasks/{tid}/decisions/{dec_id}/resolve",
            json={
                "expected_version": 1,
                "attempt_id": by_key["a"]["attempt_id"],
                "resolution": {"choice": "Yes"},
            },
        )
        assert res1.status_code == 200
        res2 = client.post(
            f"/api/tasks/{tid}/decisions/{dec_id}/resolve",
            json={
                "expected_version": 1,
                "attempt_id": by_key["a"]["attempt_id"],
                "resolution": {"choice": "No"},
            },
        )
        assert res2.status_code == 409
        assert res2.json()["detail"]["actual"]["resolution"] == {"choice": "Yes"}

        # Mid-execution plan revision: modify B and add C while A is still running
        rev2 = client.post(
            f"/api/tasks/{tid}/drafts",
            json={
                "action": "revise",
                "items": [
                    {
                        "item_key": "a",
                        "prompt": "ITEM_A run first",
                        "executor": "codex",
                        "model": "m1",
                    },
                    {
                        "item_key": "b",
                        "prompt": "ITEM_B updated scope",
                        "depends_on": ["a"],
                        "executor": "codex",
                        "model": "m1",
                    },
                    {
                        "item_key": "c",
                        "prompt": "ITEM_C new check",
                        "depends_on": ["b"],
                        "executor": "codex",
                        "model": "m1",
                    },
                ],
            },
        ).json()
        assert rev2["plan_diff"]["unaffected_running_items"] == ["a"]
        assert set(rev2["plan_diff"]["affected_future_items"]) == {"b", "c"}
        # B is held by revision_pending
        snap_mid = client.get(f"/api/tasks/{tid}/snapshot").json()
        assert "revision_pending" in snap_mid["blocking_reasons"][by_key["b"]["id"]]

        # Confirm rev 2 carries running A without restarting it!
        conf2 = client.post(
            f"/api/tasks/{tid}/confirm",
            json={
                "confirmation_key": "conf_rev_2",
                "draft_revision": rev2["draft"]["revision"],
                "plan_digest": rev2["plan_digest"],
            },
        )
        assert conf2.status_code == 200, conf2.text
        snap_post = client.get(f"/api/tasks/{tid}/snapshot").json()
        post_by_key = {i["item_key"]: i for i in snap_post["items"]}
        assert post_by_key["a"]["attempt_id"] == by_key["a"]["attempt_id"]
        assert post_by_key["a"]["status"] == "running"
        release_a.set()


def test_crash_recovery_before_and_after_claim(tmp_path: Path, monkeypatch):
    """Task 3.4. Unknown launch outcome after a crash must not cause a second launch."""
    app, ws_dir, _, _ = _make_client(tmp_path)
    ScriptedDialect(monkeypatch, app, "ok")

    with TestClient(app) as client:
        cid = client.post("/api/canvases", json={"title": "Crash"}).json()["id"]
        created = client.post(
            f"/api/canvases/{cid}/tasks",
            json={
                "goal": "Test crash recovery",
                "items": [
                    {
                        "item_key": "a",
                        "prompt": "A",
                        "executor": "codex",
                        "model": "m1",
                    },
                    {
                        "item_key": "b",
                        "prompt": "B",
                        "depends_on": ["a"],
                        "executor": "codex",
                        "model": "m1",
                    },
                ],
            },
        ).json()
        tid = created["task"]["id"]
        ws = app.state.memcanvas.workspace
        repo = ws.coordination
        # Confirm without running dispatch yet by pausing immediately or simulating DB state
        conf = client.post(
            f"/api/tasks/{tid}/confirm",
            json={
                "confirmation_key": "conf_crash",
                "draft_revision": created["draft"]["revision"],
                "plan_digest": created["plan_digest"],
            },
        ).json()
        _wait_until(
            lambda: (
                client.get(f"/api/tasks/{tid}/snapshot").json()["items"][0]["status"]
                == "awaiting_verification"
            )
        )
        # Simulate a dead sidecar with a reserved run ID but no matching agent run.
        snap = client.get(f"/api/tasks/{tid}/snapshot").json()
        b_item = next(i for i in snap["items"] if i["item_key"] == "b")
        dead_owner = "0" * 32
        repo.update(
            "plan_item_attempts",
            b_item["attempt_id"],
            status="claiming",
            owner_instance_id=dead_owner,
            run_id="run_missing_after_crash",
        )
        repo.update("orchestration_plans", conf["plan_id"], owner_instance_id=dead_owner)

        # Run recovery as if a fresh sidecar opened the workspace
        repo.recover(lambda _owner: False)
        snap_rec = client.get(f"/api/tasks/{tid}/snapshot").json()
        b_after = next(i for i in snap_rec["items"] if i["item_key"] == "b")
        assert b_after["status"] == "uncertain"
        assert snap_rec["task"]["status"] == "paused"

        # Resume refuses to auto-relaunch while an uncertain attempt exists!
        res = client.post(f"/api/tasks/{tid}/resume")
        assert res.status_code == 409
        assert "Unknown launch outcome" in res.json()["detail"]["reason"]


def test_pause_resume_cancel_and_offline_message_catchup(tmp_path: Path, monkeypatch):
    """Tasks 3.4–3.6. Pause, cancellation, crash recovery and cursor catch-up."""
    app, ws_dir, _, _ = _make_client(tmp_path)
    started = threading.Event()
    release = threading.Event()

    def _handler(text):
        if "STEP_1" in text:
            started.set()
            release.wait(timeout=5.0)
            return "Step 1 complete"
        return "Step 2 complete"

    ScriptedDialect(monkeypatch, app, _handler)

    with TestClient(app) as client:
        cid = client.post("/api/canvases", json={"title": "Control"}).json()["id"]
        created = client.post(
            f"/api/canvases/{cid}/tasks",
            json={
                "goal": "Sequential control test",
                "max_concurrency": 1,
                "items": [
                    {
                        "item_key": "s1",
                        "prompt": "STEP_1",
                        "executor": "codex",
                        "model": "m1",
                    },
                    {
                        "item_key": "s2",
                        "prompt": "STEP_2",
                        "depends_on": ["s1"],
                        "executor": "codex",
                        "model": "m1",
                    },
                ],
            },
        ).json()
        tid = created["task"]["id"]
        client.post(
            f"/api/tasks/{tid}/confirm",
            json={
                "confirmation_key": "conf_ctrl",
                "draft_revision": created["draft"]["revision"],
                "plan_digest": created["plan_digest"],
            },
        )
        assert started.wait(timeout=5.0)

        # Pause stops new dispatch without killing running s1
        paused = client.post(f"/api/tasks/{tid}/pause").json()
        assert paused["task"]["status"] == "paused"
        s1 = next(i for i in paused["items"] if i["item_key"] == "s1")
        assert s1["status"] == "running"

        # Let s1 finish and verify s1 while paused -> s2 MUST NOT launch while paused!
        release.set()
        _wait_until(
            lambda: (
                next(
                    i
                    for i in client.get(f"/api/tasks/{tid}/snapshot").json()["items"]
                    if i["item_key"] == "s1"
                )["status"]
                == "awaiting_verification"
            )
        )
        ver = client.post(
            f"/api/tasks/{tid}/items/{s1['id']}/verify", json={"expected_attempt": 1}
        ).json()
        assert next(i for i in ver["items"] if i["item_key"] == "s2")["status"] == "pending"

        # Simulate crash BEFORE claim of s2 (owner dies while s2 is still unclaimed pending)
        ws = app.state.memcanvas.workspace
        ws.coordination.update(
            "orchestration_plans", ver["active_plan"]["id"], owner_instance_id="1" * 32
        )
        ws.coordination.recover(lambda _owner: False)
        # Resume reclaims ownership and dispatches unclaimed s2 once
        resumed = client.post(f"/api/tasks/{tid}/resume")
        assert resumed.status_code == 200, resumed.text
        _wait_until(
            lambda: (
                next(
                    i
                    for i in client.get(f"/api/tasks/{tid}/snapshot").json()["items"]
                    if i["item_key"] == "s2"
                )["status"]
                == "awaiting_verification"
            )
        )

        # Cursor pagination catches up events incrementally with zero duplicates
        page1 = client.get(f"/api/tasks/{tid}/messages", params={"after": 0, "limit": 2}).json()
        assert len(page1["events"]) == 2
        assert page1["has_more"] is True
        page2 = client.get(
            f"/api/tasks/{tid}/messages", params={"after": page1["next_cursor"], "limit": 100}
        ).json()
        ids1 = {e["event_id"] for e in page1["events"]}
        ids2 = {e["event_id"] for e in page2["events"]}
        assert ids1.isdisjoint(ids2)
        assert len(ids2) >= 2

        # Cancel remaining awaiting task transitions cleanly to cancelled
        cancelled = client.post(f"/api/tasks/{tid}/cancel").json()
        assert cancelled["task"]["status"] == "cancelled"
