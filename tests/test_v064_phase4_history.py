"""Real SQLite mutations and local stdio turns, without an external account."""

import pytest
from memcanvas.storage.run_repo import AgentRunRecord, ExecutionCheckout
from memcanvas_server.coding.reasoning import Reasoning
from test_codex_app_server import desk as desk
from test_codex_app_server import launch, wait


def home(desk):
    client, base = desk
    state = client.app.state.memcanvas
    response = client.post(base + "/bot-home", json={"workspace_dir": str(state.workspace_dir)})
    response.raise_for_status()
    return response.json()


@pytest.fixture
def history(desk):
    client, base = desk
    ws = client.app.state.memcanvas.workspace
    sid = home(desk)["bots"][0]["home_session_id"]
    cid = base.split("/")[-1]
    for i in range(3):
        ws.runs.register_run(
            AgentRunRecord(
                id=f"r{i}",
                session_id=sid,
                canvas_id=cid,
                actor_id="human",
                model="local",
                prompt=f"question{i}",
                final_answer=f"reply{i}",
                status="completed",
                created_at=f"2026-01-01T12:00:0{i}Z",
                idempotency_key=f"key{i}",
                traces=[{"tool_calls": []}],
                cost={"tool_calls": 0},
                memory_hits=[{"title": "test"}],
            )
        )
    ws.runs.update_session(
        sid,
        external_session={"old": "native"},
        compacted_summary="old summary",
        compacted_until_run_id="r2",
    )
    return ws, sid, cid, f"/api/agent/sessions/{sid}"


def probe(desk, sid):
    answer = wait(desk[0], launch(desk, "normal", session_id=sid, prompt="history-probe"))[
        "final_answer"
    ]
    assert answer.startswith("thread/start")
    assert "## Prior Conversation History" in answer
    assert "question0" in answer and "reply0" in answer and "old summary" not in answer
    return answer


def test_fork(history, desk):
    ws, sid, _, path = history
    client, _ = desk
    ws.runs.update_run("r1", checkout_id="unlinked", proposal_id="proposal")
    response = client.post(path + "/fork", json={"run_id": "r1"})
    assert response.is_success, response.text
    result = response.json()
    new = result["id"]
    assert result["external_session"] == {} and result["turn_count"] == 2
    assert ws.runs.get_session(sid).external_session
    clones = ws.runs.list_runs(session_id=new)
    assert [r.config["forked_from_run_id"] for r in clones] == ["r1", "r0"]
    for clone in clones:
        orig = ws.runs.get_run(clone.config["forked_from_run_id"])
        assert not (clone.idempotency_key or clone.checkout_id or clone.proposal_id)
        assert clone.memory_hits == orig.memory_hits and clone.traces == orig.traces
        assert clone.cost == orig.cost and clone.final_answer == orig.final_answer
    assert new in [t["source_id"] for t in home(desk)["tasks"]]
    assert client.post(path + "/fork", json={"run_id": clones[0].id}).status_code == 409
    answer = probe(desk, new)
    assert answer.index("reply0") < answer.index("question1") and "reply2" not in answer
    second = client.post(f"/api/agent/sessions/{new}/fork", json={}).json()
    assert second["id"] in [t["source_id"] for t in home(desk)["tasks"]]


def test_rewind(history, desk):
    ws, sid, _, path = history
    client, _ = desk
    client.post(path + "/queue", json={"prompt": "queued"}).raise_for_status()
    res = client.post(path + "/rewind", json={"run_id": "r1"})
    assert res.json() == dict(session_id=sid, prompt="question1", rewound_run_ids=["r1", "r2"])
    assert client.get(path + "/queue").json()[0]["state"] == "paused"
    session = ws.runs.get_session(sid)
    assert session.external_session == {} and session.turn_count == 1
    assert not session.compacted_summary and session.compacted_until_run_id is None
    assert [r.id for r in ws.runs.list_runs(session_id=sid)] == ["r0"]
    assert [r.status for r in ws.runs.list_runs(include_rewound=True)] == [
        "rewound",
        "rewound",
        "completed",
    ]
    assert [r["id"] for r in home(desk)["timeline"]] == ["r0"]
    for action in ("rewind", "fork"):
        assert client.post(path + "/" + action, json={"run_id": "r1"}).status_code == 409
    answer = probe(desk, sid)
    assert "question1" not in answer and "reply2" not in answer


@pytest.mark.parametrize("guard", ["active", "attempt", "node", "lease"])
def test_protected_suffix(history, desk, guard):
    ws, sid, cid, path = history
    with ws.store.transaction() as db:
        if guard == "active":
            ws.runs.update_run("r0", status="running")
        elif guard == "lease":
            ws.runs.create_checkout(
                ExecutionCheckout(
                    id="co",
                    run_id="r2",
                    session_id=sid,
                    canvas_id=cid,
                    repo_root="/repo",
                    worktree_path="/tree",
                    branch_name="test",
                    base_sha="abc",
                    target_branch="main",
                    created_at="now",
                    updated_at="now",
                )
            )
            ws.runs.acquire_checkout_lease(lease_id="lease", checkout_id="co", run_id="r2")
        else:
            db.execute(
                """INSERT INTO orchestration_plans
                (id,canvas_id,title,status,max_concurrency,frozen_rev,checked_rev,created_at,updated_at)
                VALUES('p',?,'plan','completed',1,1,1,'now','now')""",
                (cid,),
            )
            if guard == "node":
                db.execute(
                    """INSERT INTO plan_node_runs
                    (id,plan_id,node_id,position,depends_on_node_ids_json,frozen_json,executor,model,
                     execution_location,permission_mode,status,session_id,run_id)
                    VALUES('n','p','node',1,'[]','{}','codex','','direct','ask','done',?,'r2')""",
                    (sid,),
                )
            else:
                db.execute("""INSERT INTO plan_items
                    (id,plan_id,item_key,position,title,role,prompt,depends_on_item_ids_json,
                     node_refs_json,executor,model,provider,max_steps,execution_location,permission_mode,
                     allowed_scope_json,inputs_json,acceptance_criteria_json,expected_handoff_json,frozen_json)
                    VALUES('i','p','k',1,'','','','[]','[]','codex','','',1,'direct','ask','[]','{}','[]','{}','{}')""")
                db.execute(
                    """INSERT INTO plan_item_attempts
                    (id,plan_id,item_id,attempt,dispatch_key,status,session_id,run_id,created_at,updated_at)
                    VALUES('a','p','i',1,'d','verified',?,'r2','now','now')""",
                    (sid,),
                )
    assert desk[0].post(path + "/rewind", json={"run_id": "r1"}).status_code == 409
    assert ws.runs.get_run("r1").status == "completed"


def test_rich_transcript(desk):
    client, _ = desk
    sid = home(desk)["bots"][0]["home_session_id"]
    path = launch(desk, "normal", session_id=sid, prompt="为问候函数添加姓名参数")
    live = wait(client, path, "streaming_reasoning")
    assert live["reasoning_active"] and live["reasoning_duration_ms"] >= 0
    run = wait(client, path)
    assert run["status"] == "completed", run["terminated_reason"]
    summary = run["cost"]["coding_summary"]
    row = home(desk)["timeline"][0]
    assert (
        row["reasoning_text"] == summary["reasoning_text"] and "默认行为" in row["reasoning_text"]
    )
    assert row["reasoning_duration_ms"] == summary["reasoning_duration_ms"] >= 900
    assert row["summary"] == run["final_answer"] and len(row["summary"]) > 1500
    assert len(row["tool_calls"]) == 3


def test_reasoning_bound():
    trace = Reasoning()
    trace.append("思" * 20000)
    trace.append("overflow")
    assert trace.text == "思" * (32768 // 3)


def test_repo_image(desk, tmp_path):
    from test_composer_attachments import PNG_1X1

    client, base = desk
    repo = tmp_path / "repo"
    (repo / "ok.png").write_bytes(PNG_1X1)
    (repo / "fake.png").write_text("not an image")
    (repo / "escape.png").symlink_to(tmp_path / "outside.png")

    def image(path):
        return client.get(
            "/api/repo/image", params={"path": path, "canvas_id": base.split("/")[-1]}
        )

    assert image("ok.png").content == PNG_1X1
    assert image("fake.png").status_code == 415
    assert image("escape.png").status_code == 403
    assert image("../outside.png").status_code == 403


def test_history_authorization_and_archive(history, desk, monkeypatch):
    ws, sid, cid, path = history
    client, _ = desk
    ws.runs.update_session(sid, archived=True)
    assert client.post(path + "/fork", json={}).status_code == 409
    ws.runs.update_session(sid, archived=False)
    monkeypatch.setattr(ws.scope, "_is_local_owner", lambda actor: False)
    ws.scope.grant("human", cid, "read")
    for action in ("fork", "rewind"):
        assert client.post(path + "/" + action, json={"run_id": "r0"}).status_code == 403
    assert ws.runs.get_run("r0").status == "completed"


def test_compacted_utf8_history(history):
    from memcanvas_server.runtime.session_history import conversation_history

    ws, sid, _, _ = history
    ws.runs.update_run("r2", final_answer="上文" * 50000)
    history_text = conversation_history(ws, ws.runs.get_session(sid))
    assert history_text.startswith("old summary\n\nUser: question2")
    assert len(history_text.encode()) <= 12288 and "�" not in history_text


def test_live_guard_and_event_window(history, desk):
    from memcanvas.runtime import AgentEvent
    from memcanvas_server.runtime.session_runtime import ActiveRun

    _, sid, cid, path = history
    client, _ = desk
    manager = client.app.state.memcanvas.run_manager
    active = ActiveRun("active", cid, sid, max_events=2)
    manager._active["active"] = active
    try:
        for kind, payload in [
            ("llm.delta", {"reasoning": "保留"}),
            ("tool.called", {"call_id": "t", "name": "Read", "args": {}}),
            ("llm.delta", {"content": "answer"}),
        ]:
            manager._record_event(
                active, AgentEvent(run_id="active", event_type=kind, payload=payload)
            )
        snapshot = manager.output_snapshot("active")
        assert snapshot["gap"] and snapshot["streaming_reasoning"] == "保留"
        assert not snapshot["reasoning_active"]
        assert snapshot["streaming_tools"][0]["name"] == "Read"
        assert client.post(path + "/rewind", json={"run_id": "r1"}).status_code == 409
    finally:
        manager._active.pop("active")
