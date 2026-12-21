"""Offline, real SQLite + Git + scripted local Codex App Server."""

from pathlib import Path

import pytest
import test_p1_relay
from fastapi.testclient import TestClient
from memcanvas.storage.coordination_repo import now
from memcanvas.storage.run_repo import AgentRunRecord
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_server.coding.checkout import lock_repository
from test_m2_coordination import _make_client, _wait_until

work = test_p1_relay.work


def test_legacy_migration(tmp_path):
    db = tmp_path / "old.db"
    ws = MemCanvasWorkspace(db, local_owner_id="human")
    cid = ws.canvas.create_canvas("human", "Existing").id
    ws.runs.create_run(
        AgentRunRecord(
            id="old",
            canvas_id=cid,
            actor_id="human",
            prompt="old",
            status="completed",
            model="offline",
            created_at=now(),
        )
    )
    with ws.store.transaction() as conn:
        conn.execute("ALTER TABLE agent_runs DROP COLUMN follow_up_of_attempt_id")
        before = dict(conn.execute("SELECT * FROM agent_runs").fetchone())
    ws.close()
    ws = MemCanvasWorkspace(db, local_owner_id="human")
    assert dict(ws.store._conn.execute("SELECT * FROM agent_runs").fetchone()) == {
        **before,
        "follow_up_of_attempt_id": None,
    }
    assert ws.runs.get_run("old").follow_up_of_attempt_id is None
    ws.close()


def test_invalid_follow_up(work):
    client, start, *_ = work
    url = start("wait")
    aid = client.get(url + "/snapshot").json()["attempts"][0]["id"]
    route = f"{url}/attempts/{aid}/follow-up"
    for body in (
        {"question": " "},
        {"question": "a" * 8001},
        {"question": 3},
        {"question": "x", "mode": "auto"},
        {"question": "x", "write": True},
    ):
        assert client.post(route, json=body).status_code == 422
    assert client.post(route, json={"question": "x"}).status_code == 409
    for path in (route.replace(aid, "unknown"), route.replace(url, "/api/tasks/bad")):
        assert client.post(path, json={"question": "x"}).status_code == 404


def test_scripted_replay_history(work):
    client, start, _, state, answers, _ = work
    url = start("ask-rule")
    _wait_until(lambda: answers)

    def delivered():
        a = client.get(url + "/snapshot").json()["attempts"][0]
        return a if a["status"] == "awaiting_verification" else None

    a = _wait_until(delivered)
    ev = client.post(f"{url}/attempts/{a['id']}/follow-up", json={"question": "Which line?"}).json()
    assert ev["payload"]["resume_mode"] == "hydrated_replay"
    run = state.workspace.runs.get_run(ev["payload"]["follow_up_run_id"])
    assert "保持原订单不变" in run.prompt and "ask-rule" in run.prompt and "done" in run.prompt
    assert run.config["permission_mode"] == "read-only"
    assert run.session_id == a["session_id"]


@pytest.mark.parametrize("model", ["p2-native", "p2-expired", "p2-missing"])
def test_released_worker(tmp_path, monkeypatch, model):
    app, directory, root, _ = _make_client(tmp_path, with_repo=True)
    monkeypatch.setenv("MC_FIXTURE_ROOT", str(tmp_path))
    monkeypatch.setenv(
        "MEMCANVAS_CODEX_BIN", str(Path("apps/desktop/e2e/fixtures/codex_cli.py").resolve())
    )
    with TestClient(app) as client:
        ws = app.state.memcanvas.workspace
        assert client.post("/api/workspace/bind-repo", json={"repo_root": str(root)}).is_success
        cid = client.post("/api/canvases", json={"title": "P2"}).json()["id"]
        canvas = f"/api/canvases/{cid}"
        item = dict(
            item_key="test",
            prompt="P2 original",
            executor="codex",
            model=model,
            execution_location="worktree",
            permission_mode="ask",
            transport="app-server",
            allowed_scope=["orders.py"],
        )
        draft = client.post(canvas + "/tasks", json=dict(goal="P2", items=[item])).json()
        assert not draft["errors"], draft
        url = "/api/tasks/" + draft["task"]["id"]
        res = client.post(
            url + "/confirm",
            json=dict(confirmation_key="start", draft_revision=1, plan_digest=draft["plan_digest"]),
        )
        assert res.is_success, res.text

        def delivered():
            a = client.get(url + "/snapshot").json()["attempts"][0]
            return a if a["status"] not in ("pending", "running", "claiming") else None

        a = _wait_until(delivered)
        assert a["status"] == "awaiting_verification", a
        aid, sid = a["id"], a["session_id"]
        assert not ws.coordination.one(
            "SELECT * FROM checkout_leases WHERE checkout_id=? AND status='active'",
            a["checkout_id"],
        )
        stats = a["handoff"]["changed_file_stats"]
        assert [(f["path"], f["additions"], f["deletions"]) for f in stats] == [("orders.py", 9, 0)]
        params = dict(path="orders.py", checkout_id=a["checkout_id"], run_id=a["run_id"])
        diff = client.get("/api/repo/git/diff", params=params).json()
        assert "+assert key" in diff["diff"] and not diff["truncated"]
        assert diff["total_lines"] == len(diff["diff"].splitlines())
        assert (
            client.get("/api/repo/git/diff", params=params | {"path": "../other"}).status_code
            == 404
        )
        res = client.post(f"{url}/items/{a['item_id']}/verify", json={"expected_attempt": 1})
        assert res.is_success, res.text

        def first():
            return dict(
                ws.store._conn.execute(
                    "SELECT * FROM plan_item_attempts WHERE id=?", (aid,)
                ).fetchone()
            )

        before = first()
        assert before["verification_status"] == "verified"
        if model == "p2-missing":
            ws.runs.update_session(sid, external_session={})
        route = f"{url}/attempts/{aid}/follow-up"
        data = dict(question="Which assertion?", idempotency_key="key")
        # Simulate a coordinator finishing its Git snapshot while the user
        # asks a question. A second HTTP request must still be served.
        with lock_repository(root):
            res = client.post(route, json=data)
            assert res.is_success, res.text
            event = res.json()
            rid = event["payload"]["follow_up_run_id"]
            assert client.post(route, json=data).json()["event_id"] == event["event_id"]
            assert client.get(f"/api/agent/runs/{rid}").json()["run"]["status"] == "running"
        _wait_until(lambda: ws.runs.get_run(rid).status != "running")
        run = ws.runs.get_run(rid)
        assert run.status == "completed", run.cost
        assert "orders.py:9" in run.final_answer
        assert run.session_id == sid and run.follow_up_of_attempt_id == aid
        assert run.config["permission_mode"] == "read-only"
        replay = client.post(route, json=data).json()
        assert replay["event_id"] == event["event_id"]
        assert replay["payload"]["resume_mode"] == (
            "native" if model == "p2-native" else "hydrated_replay"
        )
        assert client.post(route, json=data | {"question": "other"}).status_code == 409
        assert len(ws.runs.list_runs(cid, session_id=sid)) == 2
        snap = client.get(url + "/snapshot").json()
        assert snap["follow_ups"] == [replay] and not snap["pending_decision_count"]
        home = client.post(canvas + "/bot-home", json={"workspace_dir": str(directory)}).json()
        assert not home["pending_decision_count"]
        assert (
            next(e for e in home["timeline"] if e["id"] == a["run_id"])["changed_file_stats"]
            == stats
        )
        assert next(e for e in home["timeline"] if e["id"] == rid)["follow_up_of_attempt_id"] == aid
        assert first() == before


@pytest.mark.parametrize("status", ["completed", "released"])
def test_older_attempt_status_and_replay_history(work, monkeypatch, status):
    client, start, _, state, *_ = work
    url = start("history")

    def delivered():
        a = client.get(url + "/snapshot").json()["attempts"][0]
        return a if a["status"] == "awaiting_verification" else None

    a = _wait_until(delivered)
    # Current SQLite stores lease release separately. Simulate the alternate
    # status strings at the repository boundary, without rewriting the schema.
    repo = state.workspace.coordination
    attempts = repo.attempts
    monkeypatch.setattr(
        repo, "attempts", lambda tid: [dict(row, status=status) for row in attempts(tid)]
    )
    route = f"{url}/attempts/{a['id']}/follow-up"

    def ask(key):
        data = dict(question=key, idempotency_key=key)
        response = client.post(route, json=data)
        assert response.is_success, response.text
        event = response.json()
        assert event["message_type"] == "follow_up"
        assert client.post(route, json=data).json()["event_id"] == event["event_id"]
        rid = event["payload"]["follow_up_run_id"]
        _wait_until(lambda: state.workspace.runs.get_run(rid).status == "completed")
        return state.workspace.runs.get_run(rid)

    first = ask("first question")
    assert first.prompt.count("first question") == 1
    second = ask("second question")
    assert "first question" in second.prompt and '"answer": "done"' in second.prompt
    assert second.session_id == first.session_id == a["session_id"]
    assert not repo.decisions()
