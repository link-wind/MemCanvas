"""Offline HTTP, WebSocket and native interactive protocol tests."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from memcanvas.runtime import HITLDecision
from memcanvas_server.coding.attachments import store_attachment
from memcanvas_server.coding.dialects.acp import run_acp_session
from memcanvas_server.coding.driver import DriverCapabilities
from memcanvas_server.coding.interactions import Interactions
from memcanvas_server.runtime.session_runtime import ActiveRun
from test_codex_app_server import desk as desk
from test_codex_app_server import launch, wait
from test_composer_attachments import PNG_1X1


def test_queue_reorder(desk, monkeypatch):
    client, base = desk
    sid = client.post(base + "/sessions", json={"coding_agent": "codex"}).json()["id"]
    path = f"/api/agent/sessions/{sid}/queue"
    state = client.app.state.memcanvas
    queue = state.run_manager.turn_queue

    def add(text):
        return client.post(path, json={"prompt": text}).json()["id"]

    def reorder(*ids):
        return client.post(path + "/reorder", json={"item_ids": ids})

    a, b = add("A"), add("B")
    assert reorder().status_code == 422
    for ids in [(a,), (a, a), (b, "foreign")]:
        assert reorder(*ids).status_code == 409
    c = add("C")
    assert reorder(b, a).status_code == 409
    queue._sending[sid] = a
    assert reorder(b, c, a).status_code == 409
    del queue._sending[sid]
    queue.finished(sid, "failed")
    before = client.get(path).json()
    assert [x["id"] for x in before] == [a, b, c]
    rev = state.hub.current_rev
    response = reorder(c, b, a)
    rows = response.json()
    assert rows == client.get(path).json()
    assert [x["id"] for x in rows] == [c, b, a]
    assert all(x["state"] == "paused" and x["updated_at"] > before[0]["updated_at"] for x in rows)
    with client.websocket_connect(f"/ws/events?since_rev={rev}") as ws:
        event = ws.receive_json()
        assert event["event_type"] == "session.queue.updated"
        assert event["payload"] == {"session_id": sid, "count": 3, "paused": True}
    scope = state.workspace.scope
    monkeypatch.setattr(scope, "_is_local_owner", lambda actor: False)
    scope.grant("human", base.split("/")[-1], "read")
    assert reorder(a, b, c).status_code == 403


@pytest.mark.parametrize("driver", ["codex", "claude"])
def test_native_denial_and_question_attachment(driver, desk, tmp_path, monkeypatch):
    cli = Path(__file__).resolve().parents[1] / "apps/desktop/e2e/fixtures/claude_cli.py"
    monkeypatch.setenv("MEMCANVAS_CLAUDE_BIN", str(cli))
    client, base = desk
    path = launch(desk, "normal", coding_agent=driver, prompt="PHASE3_REVIEW")
    approval = wait(client, path, "pending_approvals")["pending_approvals"][0]
    assert approval["decline_feedback"] is (driver == "claude")
    body = dict(approval_id=approval["approval_id"], approved=False)
    assert client.post(path + "/approve", json={**body, "reason": "a" * 2001}).status_code == 422
    assert client.post(path + "/approve", json={**body, "reason": "只检查文档"}).is_success
    question = wait(client, path, "pending_questions")["pending_questions"][0]
    body = dict(
        question_id=question["question_id"],
        answers=[dict(question="请附带界面截图", selected=[], other_text="见附件")],
    )
    foreign = store_attachment(
        tmp_path / "other", "test", filename="other.png", content_type="image/png", data=PNG_1X1
    )
    body["attachments"] = [{"id": foreign.id}]
    assert client.post(path + "/answer", json=body).status_code == 404
    uploaded = client.post(
        base + "/composer-attachments", files={"file": ("review.png", PNG_1X1, "image/png")}
    ).json()
    body["attachments"] = [{"id": uploaded["id"], "name": "forged.png"}]
    assert client.post(path + "/answer", json=body).is_success
    assert wait(client, path)["status"] == "completed"
    spans = client.get(path).json()["spans"]
    assert [s["attributes"] for s in spans if s["name"] == "tool.interaction_resolved"] == [
        {"interaction_id": approval["approval_id"], "reason": "只检查文档"}
    ]
    events = [
        json.loads(line[6:])
        for line in client.get(path + "/events").text.splitlines()
        if line.startswith("data: ")
    ]
    assert any(
        e["event_type"] == "tool.interaction_resolved"
        and e["payload"].get("reason") == "只检查文档"
        for e in events
    )


def test_acp_strict_denial(tmp_path):
    async def run():
        active = ActiveRun(
            "run", "canvas", "session", capabilities=DriverCapabilities(approvals=True)
        )
        events = []

        def emit(event):
            events.append(event)
            if event.event_type == "tool.approval_required":
                assert event.payload["decline_feedback"] is False
                key = event.payload["approval_id"]
                active.pending_approvals[key].set_result(
                    HITLDecision(approval_id=key, approved=False, reason="只检查文档")
                )

        reader = asyncio.StreamReader()
        writer = Mock(drain=AsyncMock())
        for frame in [
            dict(id=1, result={}),
            dict(id=3, result={"sessionId": "s"}),
            dict(
                id=42,
                method="session/request_permission",
                params={
                    "toolCall": {"title": "write"},
                    "options": [
                        {"kind": "allow_once", "optionId": "yes"},
                        {"kind": "reject_once", "optionId": "no"},
                    ],
                },
            ),
            dict(id=4, result={}),
        ]:
            reader.feed_data((json.dumps({"jsonrpc": "2.0", **frame}) + "\n").encode())
        async for _ in run_acp_session(
            SimpleNamespace(stdout=reader, stdin=writer),
            prompt="hello",
            permission_mode="ask",
            workdir=tmp_path,
            cancel_event=active.cancel_event,
            interactions=Interactions(active, emit),
        ):
            pass
        assert json.loads(writer.write.call_args.args[0]) == {
            "jsonrpc": "2.0",
            "id": 42,
            "result": {"outcome": {"outcome": "selected", "optionId": "no"}},
        }
        assert events[-1].event_type == "tool.interaction_resolved"
        assert events[-1].payload["reason"] == "只检查文档"

    asyncio.run(run())
