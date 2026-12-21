"""Offline collaboration tests using the real run manager and local task API."""

import pytest
from fastapi.testclient import TestClient
from memcanvas.storage.coordination_repo import now
from scripted_dialect import ScriptedDialect
from test_m2_coordination import _make_client, _wait_until

RULE = "抛异常时保持原订单不变"
QUESTION = "抛异常时是否保持原订单不变？"


@pytest.fixture
def work(tmp_path, monkeypatch):
    app, path, _, _ = _make_client(tmp_path)
    state = app.state.memcanvas

    def interact(prompt):
        if prompt.startswith("ask"):
            return (
                "question",
                "live",
                QUESTION if prompt.startswith("ask-rule") else "未定义的订单策略？",
            )
        if prompt.startswith("approval"):
            return "approval", "approve", ""
        if prompt.startswith("wait"):
            return "wait", "", ""

    answers = ScriptedDialect(monkeypatch, app, interact=interact).answers
    with TestClient(app) as client:
        cid = client.post("/api/canvases", json={"title": "P1"}).json()["id"]
        canvas = f"/api/canvases/{cid}"

        def start(*prompts):
            data = client.post(
                canvas + "/tasks",
                json={
                    "goal": RULE,
                    "items": [
                        dict(
                            item_key=f"k{i}",
                            prompt=p,
                            executor="codex",
                            model="m1",
                            allowed_scope=["src"],
                        )
                        for i, p in enumerate(prompts)
                    ],
                },
            ).json()
            url = "/api/tasks/" + data["task"]["id"]
            res = client.post(
                url + "/confirm",
                json=dict(
                    confirmation_key="start", draft_revision=1, plan_digest=data["plan_digest"]
                ),
            )
            assert res.is_success, res.text
            return url

        yield client, start, canvas, state, answers, str(path)


def body(client, url, **extra):
    item = client.get(url + "/snapshot").json()["items"][0]
    return (
        dict(
            item_id=item["id"],
            attempt_id=item["attempt_id"],
            plan_revision=1,
            run_id=item["run_id"],
            question=QUESTION,
            idempotency_key="once",
        )
        | extra
    )


def test_answer_and_replay(work):
    client, start, canvas, _, _, path = work
    url = start("wait")
    data = body(client, url, requested_paths=["src/orders.py"])
    result = client.post(url + "/relay", json=data)
    assert result.is_success, result.text
    ev = result.json()
    assert ev["recipient_id"] == data["attempt_id"]
    assert ev["message_type"] == "agent_qa"
    assert ev["payload"]["answer"] == RULE
    assert ev["payload"]["source_kind"] == "confirmed_rule"
    assert client.post(url + "/relay", json=data).json() == ev
    assert client.post(url + "/relay", json=data | {"question": "Different?"}).status_code == 409
    assert client.post(url + "/relay", json=data | {"plan_revision": "1"}).status_code == 422
    home = client.post(canvas + "/bot-home", json={"workspace_dir": path}).json()
    assert home["pending_decision_count"] == 0
    assert [e["payload"] for e in home["timeline"] if e.get("message_type") == "agent_qa"] == [
        ev["payload"]
    ]


def test_native_live_question(work):
    client, start, _, _, answers, _ = work
    url = start("ask-rule")
    _wait_until(lambda: answers)
    assert answers == [{"question": QUESTION, "selected": [], "other_text": RULE}]
    snap = client.get(url + "/snapshot").json()
    assert snap["pending_decision_count"] == 0
    assert snap["pending_decisions"] == []
    assert client.get("/api/agent/inbox").json() == []
    assert (
        client.post(url + "/relay", json=body(client, url, question_id="live")).json()[
            "delivery_status"
        ]
        == "delivered"
    )


def test_live_escalation_resumes_once(work):
    client, start, _, _, answers, _ = work
    url = start("ask-unknown")
    _wait_until(lambda: client.get(url + "/snapshot").json()["pending_decisions"])
    (decision,) = client.get("/api/agent/inbox").json()
    assert decision["kind"] == "decision"
    assert client.post(
        url + "/decisions/" + decision["decision_id"] + "/resolve",
        json={
            "expected_version": 1,
            "attempt_id": decision["attempt_id"],
            "resolution": {"note": "保留"},
        },
    ).is_success
    _wait_until(lambda: answers)
    assert answers[0]["other_text"] == "保留"
    assert not client.get("/api/agent/inbox").json()


@pytest.mark.parametrize(
    "extra",
    [
        {"requested_paths": ["src/../outside"]},
        {"requested_paths": ["src-other/file.py"]},
        {"action_kind": "external"},
        {"action_kind": "merge"},
        {"action_kind": "permission"},
        {"action_kind": "memory_adoption"},
        {"question": "是否允许部署上线？"},
        {"question": "退款是否支持跨年？", "confirmed_rules": ["退款支持跨年"]},
    ],
)
def test_escalate_once(work, extra):
    client, start, _, _, _, _ = work
    url = start("wait")
    data = body(client, url, **extra)
    event = client.post(url + "/relay", json=data).json()
    assert event["message_type"] == "escalation"
    assert client.post(url + "/relay", json=data).json() == event
    assert client.post(url + "/relay", json=data | {"idempotency_key": "retry"}).json() == event
    snap = client.get(url + "/snapshot").json()
    assert snap["pending_decision_count"] == 1
    (decision,) = snap["inbox"]
    assert decision["blocking_item_ids"] == [data["item_id"]]
    assert decision["source_sender"] == data["attempt_id"]


def test_project_memory(work):
    client, start, canvas, state, _, _ = work
    repo = state.workspace.coordination
    cid = canvas.split("/")[-1]
    node = client.post(
        canvas + "/nodes",
        json=dict(title="退款时限", content="退款时限为七日", kind="decision", expected_rev=0),
    ).json()["node"]
    url = start("wait")
    data = body(client, url, question="退款时限为七日吗？")
    event = client.post(url + "/relay", json=data).json()
    assert event["payload"]["source_kind"] == "project_memory"
    assert node["id"] in event["payload"]["source_ref"]
    for status in ("pending", "rejected"):
        rule = status + "退款时限为三日"
        repo.insert(
            "memory_candidates",
            id=status,
            canvas_id=cid,
            kind="decision",
            title="期限",
            content=rule,
            status=status,
            created_at=now(),
            updated_at=now(),
        )
        event = client.post(
            url + "/relay", json=data | {"question": rule + "吗？", "idempotency_key": status}
        ).json()
        assert event["message_type"] == "escalation"


def test_completion_and_approval(work):
    client, start, canvas, _, _, path = work
    url = start("finish", "approval")
    snap = _wait_until(
        lambda: (
            s
            if (s := client.get(url + "/snapshot").json())["items"][0]["status"]
            == "awaiting_verification"
            and s["inbox"]
            else None
        )
    )
    assert snap["pending_decision_count"] == 1
    assert snap["inbox"][0]["kind"] == "approval"
    assert snap["inbox"][0]["item_id"] == snap["items"][1]["id"]
    assert any(i["summary"] == "done" for i in snap["briefing"]["data"]["items"])
    for kind in ("progress", "agent_qa", "memory_context", "follow_up"):
        assert client.post(
            url + "/messages", json={"message_type": kind, "plan_revision": 1}
        ).is_success
    home = client.post(canvas + "/bot-home", json={"workspace_dir": path}).json()
    assert home["pending_decision_count"] == 1
    assert home["inbox"] == snap["inbox"]
    assert any(e["message_type"] == "completion_report" for e in home["timeline"])


def test_explicit_relay_binds_question_and_clears_future(work, monkeypatch):
    # Simulate an interaction registered by a legacy worker before relay interception.
    monkeypatch.setattr("memcanvas_server.orchestration.relay.relay_live", lambda *_: False)
    client, start, _, _, answers, _ = work
    url = start("ask-rule")
    _wait_until(lambda: client.get("/api/agent/inbox").json())
    data = body(client, url, question_id="live")
    for bad in ({"question": "不同问题"}, {"run_id": "other"}, {"plan_revision": 2}):
        assert client.post(url + "/relay", json=data | bad).status_code == 409
    result = client.post(url + "/relay", json=data)
    assert result.json()["delivery_status"] == "delivered"
    _wait_until(lambda: answers)
    assert not client.get("/api/agent/inbox").json()
    assert client.post(url + "/relay", json=data).json() == result.json()
    assert len(answers) == 1


@pytest.mark.parametrize(
    "status, node_status, expected",
    [
        ("accepted", "active", "agent_qa"),
        ("pending", "active", "escalation"),
        ("rejected", "active", "escalation"),
        ("accepted", "archived", "escalation"),
    ],
)
def test_memory_provenance(work, status, node_status, expected):
    client, start, canvas, state, _, _ = work
    cid = canvas.split("/")[-1]
    repo = state.workspace.coordination
    rule = "相同金额返回原订单"
    repo.insert(
        "memory_candidates",
        id="source",
        canvas_id=cid,
        kind="decision",
        title="幂等策略",
        content=rule,
        status=status,
        created_at=now(),
        updated_at=now(),
    )
    repo.insert(
        "working_nodes",
        id="memory",
        canvas_id=cid,
        kind="decision",
        title="幂等策略",
        content=rule,
        status=node_status,
        metadata={"candidate_id": "source"},
        created_at=now(),
        updated_at=now(),
    )
    url = start("wait")
    result = client.post(url + "/relay", json=body(client, url, question=rule + "吗？")).json()
    assert result["message_type"] == expected
