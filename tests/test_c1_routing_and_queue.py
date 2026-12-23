"""Exercise the real admission, coordinator, subprocess and WS paths with local stdio peers."""

import json
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_server.app import create_app
from memcanvas_server.coding.driver import list_dialects
from r4_fixture import copy_v05, hashes
from test_c0_multi_cli_catalog import GEMINI
from test_codex_app_server import desk as desk
from test_codex_app_server import wait
from test_local_cli_agents import install
from test_m2_coordination import _wait_until

SESSIONS = "/api/agent/sessions/"
RUNS = "/api/agent/runs/"

COMMON = """
from pathlib import Path
import time
root = Path(__file__).parent
def send(**kw):
    print(json.dumps(kw), flush=True)
def read():
    return json.loads(input())
def record(agent, model, effort, resume):
    (root / (agent + ".json")).write_text(json.dumps([model,effort,resume,os.getcwd()]))
    if (root / 'parallel').exists():
        deadline = time.monotonic() + 8
        while not all((root / (name + ".json")).exists() for name in ("codex","claude")):
            assert time.monotonic() < deadline
            time.sleep(.02)
"""

CODEX = (
    COMMON
    + """
assert sys.argv[1:] == ["app-server", "--listen", "stdio://"]
send(id=read()["id"], result={})
assert read()["method"] == "initialized"
req = read()
p = req["params"]
model = p.get("model", "auto")
thread = p.get("threadId", "codex-native")
assert thread == "codex-native"
send(id=req["id"],result=dict(thread=dict(id=thread),cwd=os.getcwd(),model=model,
     approvalPolicy=p["approvalPolicy"], approvalsReviewer="user", reasoningEffort="low",
     sandbox=dict(type="readOnly" if p["sandbox"]=="read-only" else "workspaceWrite")))
req = read()
assert req["method"] == "turn/start"
params = req["params"]
record("codex", model, params.get("effort"), p.get("threadId"))
send(id=req["id"],result=dict(turn=dict(id="turn")))
def event(method, **data):
    send(method=method,params=dict(threadId=thread, turnId="turn", **data))
if model == "hold":
    extra = read()
    if extra["method"] == "turn/interrupt":
        send(id=extra["id"],result={})
        sys.exit()
    assert extra["method"] == "turn/steer"
    assert extra["params"]["input"][0]["text"] == "continue"
    send(id=extra["id"],result=dict(turnId="turn"))
event("item/completed", item=dict(type="agentMessage", id="reply", text="codex done"))
event("turn/completed", turn=dict(id="turn", status="failed" if model=="fail" else "completed"))
"""
)

CLAUDE = (
    COMMON
    + """
def option(key):
    return sys.argv[sys.argv.index(key)+1] if key in sys.argv else None
model = option("--model")
if model == "legacy":
    if "--input-format" in sys.argv:
        sys.exit(1)
    assert option("--effort") == "high"
    sys.stdin.read()
    (root / "legacy").touch()
    while not (root / "finish").exists():
        time.sleep(.02)
else:
    msg = read()
    send(type="control_response",response=dict(subtype="success",request_id=msg["request_id"]))
    assert read()["type"] == "user"
    resume = option("--resume")
    assert resume in (None,"claude-native")
    record("claude", model, option("--effort"), resume)
    send(type="system",subtype="init",model=model,session_id="claude-native")
    if model == "hold":
        assert read()["message"]["content"] == "continue"
send(type="result",result="claude done",session_id="claude-native")
"""
)


@pytest.fixture(autouse=True)
def offline(tmp_path, monkeypatch):
    for name in list_dialects():
        monkeypatch.setenv("MEMCANVAS_" + name.upper() + "_BIN", str(tmp_path / "missing"))
    monkeypatch.delenv("MEMCANVAS_CUSTOM_CODING_CMD", raising=False)


@pytest.fixture
def peers(desk, tmp_path, monkeypatch):
    install(tmp_path, monkeypatch, "codex", CODEX)
    install(tmp_path, monkeypatch, "claude", CLAUDE)
    return desk


def post(client, url, **body):
    reply = client.post(url, json=body)
    assert reply.is_success, reply.text
    return reply.json()


def launch(client, base, **opts):
    return post(
        client,
        base + "/coding/runs",
        prompt="Check",
        permission_mode="read-only",
        auto_sync_drift=False,
        **opts,
    )


def test_nullable_migration_preserves_legacy_rows(tmp_path):
    path = copy_v05(tmp_path / "ws")
    legacy = hashes(path)
    extra = {
        "workbench_bots": ["default_agent", "default_model", "default_effort"],
        "agent_sessions": [
            "reasoning_effort", "provider_instance_id", "context_cleared_after_rowid"
        ],
        "plan_items": ["reasoning_effort"],
    }
    with closing(sqlite3.connect(path)) as db:
        for table, fields in extra.items():
            assert not set(fields).intersection(
                r[1] for r in db.execute(f"PRAGMA table_info({table})")
            )
    for _ in range(2):
        with MemCanvasWorkspace(path) as ws:
            assert hashes(path) == legacy
            db = ws.store._conn
            for table, fields in extra.items():
                info = {r[1]: r for r in db.execute(f"PRAGMA table_info({table})")}
                for field in fields:
                    kind = "INTEGER" if field == "context_cleared_after_rowid" else "TEXT"
                    assert info[field][2:5] == (kind, 0, None)
                    assert not db.execute(
                        f"SELECT 1 FROM {table} WHERE {field} IS NOT NULL"
                    ).fetchall()
            assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_bot_defaults_persist_and_inherit_only_for_owner(tmp_path):
    directory = tmp_path / "ws"
    home = "/api/canvases/one/bot-home"
    common = dict(workspace_dir=str(directory.resolve()))
    with TestClient(create_app(directory)) as client:
        ws = client.app.state.memcanvas.workspace
        for cid in ("one", "two"):
            ws.canvas.create_canvas("human", cid, canvas_id=cid)
        view = post(client, home, **common)
        common["workspace_id"] = view["workspace_id"]
        created = post(
            client,
            home,
            **common,
            action="create",
            name="Review",
            role="audit",
            default_agent="claude",
            default_model="sonnet",
            default_effort="high",
        )
        bot = created["bots"][-1]
        sid = bot["home_session_id"]
        assert client.get(SESSIONS + sid).json()["reasoning_effort"] == "high"
        post(client, home, **common, action="edit", bot_id=bot["id"], default_effort="medium")
    with TestClient(create_app(directory)) as client:
        view = post(client, home, **common, bot_id=bot["id"])
        bot = view["bots"][-1]
        assert bot["role"] == "audit" and bot["name"] == "Review"
        assert [bot[k] for k in ("default_agent", "default_model", "default_effort")] == [
            "claude",
            "sonnet",
            "medium",
        ]
        opts = dict(bot_id=bot["id"])
        session = post(client, "/api/canvases/one/sessions", **opts)
        for item in [session, client.get(SESSIONS + sid).json()]:
            assert [item[k] for k in ("executor", "model", "reasoning_effort")] == [
                "claude",
                "sonnet",
                "medium",
            ]
        assert session["id"] in post(client, home, **common, **opts)["tasks"][0]["session_ids"]
        other = post(client, "/api/canvases/one/sessions", **opts, executor="codex")
        assert other["model"] == "" and other["reasoning_effort"] is None
        assert client.post("/api/canvases/two/sessions", json=opts).status_code == 404
        assert (
            client.patch(SESSIONS + sid, json={"reasoning_effort": None}).json()["reasoning_effort"]
            is None
        )


def test_parallel_workers_freeze_route_and_record_handoff(peers, tmp_path):
    client, base = peers
    (tmp_path / "parallel").touch()
    routes = {"a": ("claude", "sonnet", "high"), "b": ("codex", "gpt-5.4", "medium")}
    items = [
        dict(
            item_key=k,
            prompt="Inspect " + k,
            executor=agent,
            model=model,
            reasoning_effort=effort,
            execution_location="worktree",
        )
        for k, (agent, model, effort) in routes.items()
    ]
    draft = post(client, base + "/tasks", goal="Inspect", items=items, max_concurrency=2)
    assert draft["errors"] == []
    url = "/api/tasks/" + draft["task"]["id"]
    plan = post(
        client,
        url + "/confirm",
        confirmation_key="mix",
        draft_revision=draft["revision"],
        plan_digest=draft["plan_digest"],
    )
    assert len(plan["attempts"]) == 2
    assert all(row["status"] == "running" for row in plan["attempts"])

    def settled():
        snap = client.get(url + "/snapshot").json()
        return snap if all(a["status"] != "running" for a in snap["attempts"]) else None

    snap = _wait_until(settled, timeout=20)
    for item in snap["items"]:
        agent, model, effort = routes[item["item_key"]]
        assert item["reasoning_effort"] == effort
        assert json.loads((tmp_path / (agent + ".json")).read_text())[:3] == [model, effort, None]
        session = client.get(SESSIONS + item["session_id"]).json()
        assert session["reasoning_effort"] == effort
        run = wait(client, RUNS + item["run_id"])
        assert run["status"] == "completed", run
        attempt = next(a for a in snap["attempts"] if a["id"] == item["attempt_id"])
        for row in [attempt["handoff"], run["config"]]:
            assert (row["coding_agent"], row["model"], row["reasoning_effort"]) == (
                agent,
                model,
                effort,
            )
        summary = run["cost"]["coding_summary"]
        assert summary["resolved_model"] == model and summary["reasoning_effort"] == effort


def test_reserve_switch_during_turn_keeps_session_history_and_native_scope(peers, tmp_path):
    client, base = peers
    node = post(
        client,
        base + "/nodes",
        kind="decision",
        title="Queue rule",
        content="Keep the paused messages",
        expected_rev=0,
    )["node"]
    session = post(
        client,
        base + "/sessions",
        executor="codex",
        model="hold",
        reasoning_effort="high",
        bound_node_ids=[node["id"]],
    )
    sid = session["id"]
    url = SESSIONS + sid
    path = RUNS + launch(client, base, session_id=sid)["run_id"]
    turn = wait(client, path, "codex_turn")["codex_turn"]
    assert turn["reasoning_effort"] == "high"
    patched = client.patch(
        url, json=dict(executor="claude", model="sonnet", reasoning_effort="medium")
    )
    assert patched.is_success, patched.text
    assert post(client, path + "/steer", session_id=sid, turn_id=turn["turn_id"], text="continue")[
        "accepted"
    ]
    first = wait(client, path)
    assert first["cost"]["coding_summary"]["external_session_id"] == "codex-native"
    bad = client.post(
        base + "/coding/runs",
        json=dict(session_id=sid, prompt="test", resume_session_id="codex-native"),
    )
    assert bad.is_error
    for resume in (None, "claude-native"):
        result = wait(client, RUNS + launch(client, base, session_id=sid)["run_id"])
        assert result["status"] == "completed", result
        assert json.loads((tmp_path / "claude.json").read_text())[:3] == [
            "sonnet",
            "medium",
            resume,
        ]
    current = client.get(url).json()
    assert first["memory_hits"] == result["memory_hits"]
    assert first["memory_hits"][0]["node_id"] == node["id"]
    assert current["bound_node_ids"] == [node["id"]] and current["turn_count"] == 3
    handles = {v["thread_id"] for v in current["external_session"].values()}
    assert handles == {"codex-native", "claude-native"}
    assert client.get(path).json()["run"] == first
    assert len(client.get(base + "/agent/runs", params=dict(session_id=sid)).json()) == 3


def queued(client, sid, **options):
    return post(client, SESSIONS + sid + "/queue", permission_mode="read-only", **options)


def history(client, base, sid, size):
    def ready():
        runs = client.get(base + "/agent/runs", params=dict(session_id=sid)).json()
        return list(reversed(runs)) if len(runs) >= size else None

    return _wait_until(ready, timeout=12)


def test_fifo_edit_remove_and_websocket_project_scope(peers, tmp_path):
    client, _ = peers
    root = tmp_path / "folder"
    root.mkdir()
    project = post(client, "/api/projects", root_path=str(root))
    pid, cid = project["id"], project["default_canvas_id"]
    base = "/api/canvases/" + cid
    start = launch(client, base, model="hold")
    sid = start["session_id"]
    queue = SESSIONS + sid + "/queue"
    path = RUNS + start["run_id"]
    assert wait(client, path, "codex_turn")["codex_turn"]["reasoning_effort"] == "low"
    hub = client.app.state.memcanvas.hub
    rev = hub.current_rev
    a = queued(client, sid, prompt="A", model="hold")
    b = queued(client, sid, prompt="B", model="b")
    removed = queued(client, sid, prompt="delete")
    assert client.delete(queue + "/" + removed["id"]).is_success
    assert client.delete(queue + "/" + removed["id"]).status_code == 404
    assert client.patch(queue + "/" + a["id"], json=dict(prompt="  ")).status_code == 422
    patch = client.patch(
        queue + "/" + a["id"], json=dict(prompt="A edited", reasoning_effort="high")
    )
    assert patch.is_success and patch.json()["created_at"] == a["created_at"]
    assert [r["prompt"] for r in client.get(queue).json()] == ["A edited", "B"]
    assert client.post(queue + "/" + b["id"] + "/send-now").status_code == 409
    wrong = client.get("/api/projects").json()[0]["id"]
    assert client.get(queue, headers={"X-MemCanvas-Project": wrong}).status_code == 409
    post(client, path + "/steer", session_id=sid, turn_id="turn", text="continue")
    second = history(client, base, sid, 2)[1]
    assert second["prompt"] == "A edited"
    turn = wait(client, RUNS + second["id"], "codex_turn")["codex_turn"]
    assert turn["reasoning_effort"] == "high"
    assert client.get(queue).json() == [b]
    post(client, RUNS + second["id"] + "/steer", session_id=sid, turn_id="turn", text="continue")
    last = history(client, base, sid, 3)[-1]
    assert last["prompt"] == "B" and wait(client, RUNS + last["id"])["status"] == "completed"
    assert json.loads((tmp_path / "codex.json").read_text())[3] == str(root.resolve())
    assert client.get(queue).json() == []
    with client.websocket_connect(f"/ws/events?since_rev={rev}") as ws:
        events = []
        replay = hub.replay(rev)
        assert sum(e.event_type == "session.queue.updated" for e in replay) == 7
        for _ in replay:
            msg = ws.receive_json()
            if msg["event_type"] == "session.queue.updated":
                events.append(msg)
                if len(events) == 7:
                    break
    assert all(x["project_id"] == pid and x["canvas_id"] == cid for x in events)
    assert all(x["payload"]["session_id"] == sid and not x["payload"]["paused"] for x in events)
    assert [x["payload"]["count"] for x in events] == [1, 2, 3, 2, 2, 1, 0]
    assert [x["rev"] for x in events] == sorted({x["rev"] for x in events})


@pytest.mark.parametrize("stop", ["cancelled", "failed"])
def test_stop_pauses_and_send_now_reorders_then_resumes(peers, stop):
    client, base = peers
    run = launch(client, base, model="hold")
    path = RUNS + run["run_id"]
    sid = run["session_id"]
    queue = SESSIONS + sid + "/queue"
    wait(client, path, "codex_turn")
    if stop == "failed":
        queued(client, sid, prompt="broken", model="fail")
    queued(client, sid, prompt="A", model="a")
    b = queued(client, sid, prompt="B", model="hold")
    if stop == "cancelled":
        assert post(client, path + "/cancel")["cancelled"]
    else:
        post(client, path + "/steer", session_id=sid, turn_id="turn", text="continue")
        path = RUNS + history(client, base, sid, 2)[1]["id"]
    assert wait(client, path)["status"] == stop
    assert [(x["prompt"], x["state"]) for x in client.get(queue).json()] == [
        ("A", "paused"),
        ("B", "paused"),
    ]
    extra = queued(client, sid, prompt="extra")
    assert extra["state"] == "paused"
    assert client.delete(queue + "/" + extra["id"]).is_success
    result = post(client, queue + "/" + b["id"] + "/send-now")
    assert not result["steered"]
    now = RUNS + result["run_id"]
    assert wait(client, now, "codex_turn")["run"]["prompt"] == "B"
    assert [x["state"] for x in client.get(queue).json()] == ["queued"]
    post(client, now + "/steer", session_id=sid, turn_id="turn", text="continue")
    rows = history(client, base, sid, 4 if stop == "failed" else 3)
    assert [r["prompt"] for r in rows[-2:]] == ["B", "A"]
    assert wait(client, RUNS + rows[-1]["id"])["status"] == "completed"
    assert client.get(queue).json() == []


@pytest.mark.parametrize("agent", ["claude", "codex"])
@pytest.mark.parametrize("from_queue", [False, True])
def test_steer_paths_deliver_once(peers, agent, from_queue):
    client, base = peers
    run = launch(client, base, coding_agent=agent, model="hold", reasoning_effort="high")
    path = RUNS + run["run_id"]
    sid = run["session_id"]
    turn = wait(client, path, "codex_turn")["codex_turn"]
    assert turn["can_steer"] and turn["reasoning_effort"] == "high"
    if from_queue:
        item = queued(client, sid, prompt="continue")
        url = SESSIONS + sid + "/queue/" + item["id"] + "/send-now"
        assert post(client, url, steer=True)["steered"]
        assert client.post(url, json={"steer": True}).status_code == 404
    else:
        assert post(
            client, path + "/steer", session_id=sid, turn_id=turn["turn_id"], text="continue"
        )["accepted"]
    result = wait(client, path)
    assert result["status"] == "completed", result
    assert result["cost"]["coding_summary"]["accepted_inputs"] == ["continue"]
    assert client.get(SESSIONS + sid + "/queue").json() == []
    assert len(history(client, base, sid, 1)) == 1


@pytest.mark.parametrize("agent", ["gemini", "claude"])
def test_unsupported_steer_keeps_item_and_does_not_claim_effort(
    peers, tmp_path, monkeypatch, agent
):
    client, base = peers
    if agent == "gemini":
        install(tmp_path, monkeypatch, "gemini", 'assert "--effort" not in sys.argv\n' + GEMINI)
    run = post(
        client,
        base + "/coding/runs",
        prompt="Check",
        coding_agent=agent,
        permission_mode="ask",
        model="fixture" if agent == "gemini" else "legacy",
        reasoning_effort="high",
    )
    sid = run["session_id"]
    path = RUNS + run["run_id"]
    if agent == "gemini":
        approval = wait(client, path, "pending_approvals")["pending_approvals"][0]
    else:
        _wait_until((tmp_path / "legacy").exists)
    item = queued(client, sid, prompt="continue")
    queue = SESSIONS + sid + "/queue"
    for url, body in [
        (path + "/steer", dict(session_id=sid, turn_id="missing", text="continue")),
        (queue + "/" + item["id"] + "/send-now", dict(steer=True)),
    ]:
        response = client.post(url, json=body)
        assert response.status_code == 409 and "queue" in response.text.lower()
    assert client.get(queue).json() == [item]
    assert client.delete(queue + "/" + item["id"]).is_success
    if agent == "gemini":
        post(client, path + "/approve", approval_id=approval["approval_id"], approved=True)
    else:
        (tmp_path / "finish").touch()
    result = wait(client, path)
    assert result["status"] == "completed" and not result["cost"]["coding_summary"].get(
        "reasoning_effort"
    )


def test_admission_failure_keeps_head_and_workspace_switch_clears(peers, tmp_path):
    client, base = peers
    run = launch(client, base, model="hold")
    sid = run["session_id"]
    queue = SESSIONS + sid + "/queue"
    path = RUNS + run["run_id"]
    wait(client, path, "codex_turn")
    queued(client, sid, prompt="bad transport", coding_agent="claude", transport="app-server")
    post(client, path + "/steer", session_id=sid, turn_id="turn", text="continue")
    assert wait(client, path)["status"] == "completed"
    assert client.get(queue).json()[0]["state"] == "paused"
    post(client, "/api/workspace/open", workspace_dir=str(tmp_path / "other"))
    assert client.app.state.memcanvas.run_manager.turn_queue.items(sid) == []


def test_v06_migration_retains_project_columns_and_all_old_values(tmp_path, monkeypatch):
    from memcanvas.storage.schema import AGENT_COLUMN_MIGRATIONS

    path = copy_v05(tmp_path / "v06")
    with monkeypatch.context() as old:
        for table, fields in {
            "workbench_bots": ("default_agent", "default_model", "default_effort"),
            "agent_sessions": (
                "reasoning_effort", "provider_instance_id", "context_cleared_after_rowid"
            ),
            "plan_items": ("reasoning_effort",),
        }.items():
            for field in fields:
                old.delitem(AGENT_COLUMN_MIGRATIONS[table], field)
        with MemCanvasWorkspace(path) as ws:
            db = ws.store._conn
            legacy = {}
            for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
                columns = ",".join(f'"{r[1]}"' for r in db.execute(f'PRAGMA table_info("{name}")'))
                sql = f'SELECT {columns} FROM "{name}"'
                legacy[sql] = [tuple(row) for row in db.execute(sql)]
            assert db.execute("SELECT project_id FROM agent_sessions").fetchone()[0]
    with MemCanvasWorkspace(path) as ws:
        for sql, rows in legacy.items():
            assert [tuple(row) for row in ws.store._conn.execute(sql)] == rows, sql
        original = ws.runs.get_session("old_chat")
        assert original.reasoning_effort is None
        assert original.provider_instance_id == original.executor


def test_queue_freezes_options_and_switches_driver_without_stale_flags(peers, tmp_path):
    client, base = peers
    session = post(client, base + "/sessions", coding_agent="codex")
    sid = session["id"]
    queue = SESSIONS + sid + "/queue"
    first = post(client, queue, prompt="Keep initial defaults")
    second = post(
        client,
        queue,
        prompt="Use Claude",
        model="gpt-5.4",
        reasoning_effort="high",
        transport="app-server",
    )
    changed = client.patch(
        queue + "/" + second["id"], json=dict(coding_agent="claude", model="sonnet")
    )
    assert changed.json()["transport"] == "auto" and changed.json()["reasoning_effort"] is None
    assert client.patch(SESSIONS + sid, json=dict(model="hold", reasoning_effort="high")).is_success
    sent = post(client, queue + "/" + first["id"] + "/send-now")
    run = wait(client, RUNS + sent["run_id"])
    assert run["status"] == "completed" and run["config"]["permission_mode"] == "read-only"
    assert json.loads((tmp_path / "codex.json").read_text())[:2] == ["auto", None]
    next_run = history(client, base, sid, 2)[-1]
    assert wait(client, RUNS + next_run["id"])["status"] == "completed"
    assert json.loads((tmp_path / "claude.json").read_text())[:3] == ["sonnet", None, None]


@pytest.mark.parametrize("outcome", ["ack_after_completion", "lost_ack"])
def test_steer_completion_race_never_replays_inflight_prompt(peers, monkeypatch, outcome):
    client, base = peers
    run = launch(client, base, model="hold")
    sid = run["session_id"]
    queue = SESSIONS + sid + "/queue"
    path = RUNS + run["run_id"]
    wait(client, path, "codex_turn")
    item = queued(client, sid, prompt="continue")
    queued(client, sid, prompt="next", model="next")
    manager = client.app.state.memcanvas.run_manager
    original = manager.steer
    active = manager.active_for_session(sid)

    async def delayed(*args):
        await original(*args)
        if outcome == "lost_ack":
            raise ValueError("Acknowledgement lost") from TimeoutError()
        await active.task

    monkeypatch.setattr(manager, "steer", delayed)
    reply = client.post(queue + "/" + item["id"] + "/send-now", json={"steer": True})
    assert wait(client, path)["status"] == "completed"
    if outcome == "lost_ack":
        assert reply.status_code == 409
        assert [row["state"] for row in client.get(queue).json()] == ["paused", "paused"]
        assert len(history(client, base, sid, 1)) == 1
    else:
        assert reply.is_success
        second = history(client, base, sid, 2)[1]
        assert second["prompt"] == "next"
        assert wait(client, RUNS + second["id"])["status"] == "completed"
        assert client.get(queue).json() == []
