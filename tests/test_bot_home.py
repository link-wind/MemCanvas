"""Bot home regression fixtures always use a disposable workspace and Git tree."""

from fastapi.testclient import TestClient
from memcanvas_server.app import create_app
from scripted_dialect import ScriptedDialect, gate
from test_phase2_coding_orchestrator import (
    _wait_for,
    repo,  # noqa: F401
)


def test_bot_scope_history_and_reopen(tmp_path, monkeypatch):
    from memcanvas.storage.run_repo import AgentRunRecord

    app = create_app(tmp_path)
    endpoint = "/api/canvases/one/bot-home"
    opened = {"workspace_dir": str(tmp_path.resolve())}
    with TestClient(app) as client:
        ws = app.state.memcanvas.workspace
        for cid in ("one", "two"):
            ws.canvas.create_canvas("human", cid, canvas_id=cid)
            ws.runs.create_session(cid, cid, title="same")
        view = client.post(endpoint, json=opened).json()
        assert len(view["bots"]) == 1 and not view["tasks"] and not view["timeline"]
        common = {**opened, "workspace_id": view["workspace_id"]}

        def change(action, **kwargs):
            return client.post(endpoint, json={**common, "action": action, **kwargs})

        created = change("create", name="Scout", role="review").json()
        bot = created["bot_id"]
        assert view["bot_id"] != bot
        assert change("link", bot_id=bot, session_id="two").status_code == 409
        assert change("link", bot_id=bot, session_id="one").is_success
        assert change("link", bot_id=bot, session_id="one").status_code == 409
        assert change("edit", bot_id=bot, name="Review").is_success
        for i in range(3):
            ws.runs.create_run(
                AgentRunRecord(
                    id=f"r{i}",
                    session_id="one",
                    canvas_id="one",
                    actor_id="human",
                    model="local",
                    prompt="private",
                    created_at="now",
                )
            )
            assert change("archive", bot_id=bot).status_code == 409
            ws.runs.update_run(f"r{i}", status="completed", final_answer="report")
        page = change("open", bot_id=bot, limit=2).json()
        assert [r["id"] for r in page["timeline"]] == ["r2", "r1"]
        assert all(not r["prompt"] for r in page["timeline"])
        other = change("open", bot_id=bot, before=page["before"]).json()
        assert [r["id"] for r in other["timeline"]] == ["r0"]
        assert page["watermark"] == other["watermark"] and not other["before"]
        assert not change("open").json()["timeline"]
        assert change("archive", bot_id=bot).is_success
        assert change("archive", bot_id=view["bot_id"]).status_code == 409
        assert change("open", workspace_id="wrong").status_code == 409
        assert change("open", bot_id="missing").status_code == 404
        assert client.post("/api/canvases/missing/bot-home", json=opened).status_code == 404
        monkeypatch.setattr(ws.scope, "has_role", lambda *args: False)
        assert change("open").status_code == 403
    with TestClient(create_app(tmp_path)) as client:
        again = client.post(endpoint, json=common).json()
        assert again["bot_id"] == view["bot_id"] and len(again["bots"]) == 2
        assert again["bots"][1]["archived"] and again["tasks"] == page["tasks"]


def test_interactions_are_scoped_and_switch_is_guarded(tmp_path, monkeypatch):
    root = tmp_path / "one"
    app = create_app(root)
    with TestClient(app) as client:
        state = app.state.memcanvas
        decisions = ScriptedDialect(monkeypatch, app, interact=gate).decisions
        ws = state.workspace
        ws.canvas.create_canvas("human", "scope", canvas_id="desk")
        base = "/api/canvases/desk"
        home = client.post(base + "/bot-home", json={"workspace_dir": str(root.resolve())}).json()
        assert not ws.runs.list_sessions("desk", exclude_bot_homes=True)
        assert len(home["bots"]) == 1

        def start(sid, prompt):
            ws.runs.create_session(sid, "desk", title="Review")
            response = client.post(
                base + "/coding/runs",
                json={"permission_mode": "read-only", "session_id": sid, "prompt": prompt},
            )
            response.raise_for_status()
            path = "/api/agent/runs/" + response.json()["run_id"]
            _wait_for(
                lambda: any(
                    i["run_id"] == response.json()["run_id"]
                    for i in client.get("/api/agent/inbox").json()
                )
            )
            return path

        a, b = start("one", "ask"), start("two", "ask")
        assert len(client.get("/api/agent/inbox").json()) == 2
        assert client.get(a).json()["streaming_text"] == "first"
        data = {"question_id": "same", "skipped": True}
        assert client.post(b + "/answer", json=data).is_success
        assert client.post(b + "/answer", json=data).status_code == 404
        assert [i["session_id"] for i in client.get("/api/agent/inbox").json()] == ["one"]
        assert client.post(a + "/answer", json=data).is_success
        review = start("three", "review")
        assert client.post(
            review + "/approve", json={"approval_id": "same", "approved": False}
        ).is_success
        _wait_for(lambda: len(decisions) == 3)
        assert decisions == [(path.split("/")[-1], path != review) for path in (b, a, review)]
        stopped = start("four", "ask")
        assert client.post(stopped + "/cancel").json()["cancelled"]
        _wait_for(lambda: client.get(stopped).json()["run"]["status"] == "cancelled")
        assert client.post(stopped + "/answer", json=data).status_code == 404
        start("five", "ask")
        switch = {"workspace_dir": str(tmp_path / "other")}
        assert client.post("/api/workspace/open", json=switch).status_code == 409
        activity = client.get("/api/workspace/activity").json()
        assert len(activity) == 1
        start("six", "ask")
        switch["confirmed_activity"] = list(activity)
        assert client.post("/api/workspace/open", json=switch).status_code == 409
        assert len(client.get("/api/agent/inbox").json()) == 2
        switch["confirmed_activity"] = list(client.get("/api/workspace/activity").json())
        assert client.post("/api/workspace/open", json=switch).is_success
        assert client.get("/api/agent/inbox").json() == []
        assert len(decisions) == 3
