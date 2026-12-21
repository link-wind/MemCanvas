import hashlib

from fastapi.testclient import TestClient
from memcanvas_server.app import create_app
from p4_workspace import assert_preserved, legacy_copy


def test_legacy_copy_migrates_and_reopens_without_rewriting_history(tmp_path):
    project = tmp_path / "project"
    original = legacy_copy(project)
    digest = hashlib.sha256(original.read_bytes()).digest()
    for _ in range(2):
        app = create_app(project, workspaces_root=tmp_path, auto_seed_demo=False)
        with TestClient(app) as client:
            assert_preserved(project, original)
            api = "/api/canvases/cvs_legacy"
            home = client.post(api + "/bot-home", json={"workspace_dir": str(project.resolve())})
            assert home.is_success, home.text
            assert any(t["title"] == "历史验收计划" for t in home.json()["tasks"])
            plan = "/api/plans/old_plan"
            archive = client.get(plan).json()
            assert archive["title"] == "历史验收计划"
            assert client.get(api + "/plans").json() == [archive]
            node = archive["nodes"][0]["node_id"]
            for path in [
                api + "/plans",
                plan + "/start",
                plan + "/pause",
                plan + "/cancel",
                f"{plan}/nodes/{node}/verify",
                f"{plan}/nodes/{node}/retry",
                "/api/agent/runs/old_run/promote-proposal",
            ]:
                response = client.post(path, json={})
                assert response.status_code == 410 and "/tasks" in response.text
            assert client.get(plan).json() == archive
            assert client.get(api + "/plans").json() == [archive]
            for path in [
                "/api/providers/config",
                "/api/providers/ping",
                api + "/agent/runs",
                api + "/agent/stream",
            ]:
                response = client.post(path, json={"api_key": "must-not-echo"})
                assert response.status_code == 410 and "must-not-echo" not in response.text
            for path in ["/api/providers", "/api/models"]:
                assert client.get(path).status_code == 404
            assert (
                client.get("/api/agent/runs/old_run").json()["run"]["final_answer"]
                == "旧版交付摘要"
            )
            assert client.get(api + "/snapshots").json()[0]["version"] == 1
            assert client.get(api).json()["nodes"][0]["content"] == "订单保留原始金额"
        assert_preserved(project, original)
        assert hashlib.sha256(original.read_bytes()).digest() == digest


def test_builtin_session_replays_with_local_cli_without_rewriting_old_runs(tmp_path, monkeypatch):
    from scripted_dialect import ScriptedDialect

    directory = tmp_path / "workspace"
    app = create_app(directory, auto_seed_demo=False)
    with TestClient(app):
        ws = app.state.memcanvas.workspace
        cid = ws.canvas.create_canvas("human", "Legacy").id
        ws.runs.create_session("old", cid, executor="builtin", model="obsolete")
        with ws.store.transaction() as db:
            db.execute(
                """INSERT INTO agent_runs
                (id,canvas_id,session_id,actor_id,prompt,model,status,created_at)
                VALUES ('frozen',?,'old','human','old question','obsolete','running','then')""",
                (cid,),
            )
        before = ws.runs.get_run("frozen")

    app = create_app(directory, auto_seed_demo=False)
    dialect = ScriptedDialect(monkeypatch, app, "local reply")
    with TestClient(app) as client:
        base = f"/api/canvases/{cid}"
        assert client.post(base + "/sessions", json={"executor": "builtin"}).status_code == 422
        started = client.post(
            base + "/coding/runs", json={"prompt": "continue", "session_id": "old"}
        )
        started.raise_for_status()
        path = "/api/agent/runs/" + started.json()["run_id"]
        assert "run.completed" in client.get(path + "/events").text
        run = client.get(path).json()["run"]
        assert run["config"]["coding_agent"] == "codex"
        assert run["config"]["permission_mode"] == "read-only"
        assert run["model"] != "obsolete" and run["final_answer"] == "local reply"
        assert dialect.launched == [run["id"]]
        assert app.state.memcanvas.workspace.runs.get_run("frozen") == before


def test_archived_worker_is_readable_and_follow_up_replays_locally(tmp_path, monkeypatch):
    from scripted_dialect import ScriptedDialect
    from test_m2_coordination import _make_client, _wait_until

    app, directory, repo, _ = _make_client(tmp_path, with_repo=True)
    dialect = ScriptedDialect(monkeypatch, app, "worker evidence")
    with TestClient(app) as client:
        client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)}).raise_for_status()
        ws = app.state.memcanvas.workspace
        cid = ws.canvas.create_canvas("human", "Old worker").id
        item = {
            "item_key": "inspect",
            "prompt": "read the project",
            "execution_location": "worktree",
        }
        path = f"/api/canvases/{cid}/tasks"
        rejected = client.post(
            path, json={"goal": "test", "items": [dict(item, executor="builtin")]}
        )
        assert rejected.status_code == 422
        draft = client.post(
            path, json={"goal": "test", "items": [dict(item, executor="codex")]}
        ).json()
        task = "/api/tasks/" + draft["task"]["id"]
        client.post(
            task + "/confirm",
            json={
                "draft_revision": 1,
                "confirmation_key": "first",
                "plan_digest": draft["plan_digest"],
            },
        ).raise_for_status()

        def delivered():
            attempt = client.get(task + "/snapshot").json()["attempts"][0]
            return attempt if attempt["status"] == "awaiting_verification" else None

        attempt = _wait_until(delivered)
        assert attempt["checkout_id"] and dialect.directories[0] != repo
        assert (dialect.directories[0] / "app.py").read_bytes() == (repo / "app.py").read_bytes()
        # Simulate the routing fields of a historical confirmed worker.
        with ws.store.transaction() as db:
            db.execute("""UPDATE plan_items SET executor='builtin',model='obsolete',
                frozen_json=json_set(frozen_json,'$.executor','builtin','$.model','obsolete')""")
            db.execute(
                "UPDATE agent_sessions SET executor='builtin' WHERE id=?", (attempt["session_id"],)
            )
            db.execute("UPDATE agent_runs SET config_json='{}' WHERE id=?", (attempt["run_id"],))
            before = tuple(db.execute("SELECT * FROM plan_items").fetchone())

    app = create_app(directory, workspaces_root=tmp_path, auto_seed_demo=False)
    ScriptedDialect(monkeypatch, app, "answer")
    with TestClient(app) as client:
        snapshot = client.get(task + "/snapshot").json()
        assert snapshot["items"][0]["executor"] == "builtin"
        reply = client.post(
            task + f"/attempts/{attempt['id']}/follow-up", json={"question": "why?"}
        )
        reply.raise_for_status()
        event = reply.json()["payload"]
        assert event["resume_mode"] == "hydrated_replay"
        run_url = "/api/agent/runs/" + event["follow_up_run_id"]
        assert "run.completed" in client.get(run_url + "/events").text
        run = client.get(run_url).json()["run"]
        assert run["config"]["coding_agent"] == "codex"
        assert run["model"] != "obsolete" and "worker evidence" in run["prompt"]
        db = app.state.memcanvas.workspace.store._conn
        assert tuple(db.execute("SELECT * FROM plan_items").fetchone()) == before
