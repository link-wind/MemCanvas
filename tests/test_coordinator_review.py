"""The coordinator follows current attempts without assuming authority to run work."""

import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from memcanvas_server.app import create_app
from memcanvas_server.orchestration import reviews
from memcanvas_server.orchestration.briefing import build_brief


def test_dependency_chain_current_attempts_and_review_gates():
    items = []
    attempts = [dict(id="old", error="ignore me", status="failed")]
    for key, status, deps in [
        ("a", "awaiting_verification", ""),
        ("b", "failed", ""),
        ("c", "pending", "ab"),
        ("d", "pending", "b"),
        ("e", "pending", "cd"),
    ]:
        items.append(
            dict(
                id=key,
                item_key=key,
                title=key,
                status=status,
                attempt_id=key + "2",
                attempt=2,
                depends_on_item_ids=list(deps),
                execution_location="worktree",
                permission_mode="write",
                stale=False,
            )
        )
        attempts.append(dict(id=key + "2", status=status))
    snap = dict(
        task=dict(id="task", canvas_id="canvas", cancel_requested=False, status="running"),
        active_plan=dict(id="plan", draft_revision=2),
        drafts=[dict(revision=2, goal="confirmed"), dict(revision=3, goal="new")],
        draft=dict(revision=3, status="draft"),
        plan_diff=None,
        items=items,
        attempts=attempts,
        inbox=[dict(attempt_id="old", kind="decision", interaction_id="expired")],
        blocking_reasons={"c": ["dependencies"], "e": ["dependencies"], "d": ["dependencies"]},
    )
    brief = build_brief(snap)
    assert brief["data"]["goal"] == "confirmed"
    assert not brief["interactions"]
    assert "ignore me" not in json.dumps(brief)
    rows = brief["data"]["items"]
    assert rows[0]["key"] == "b" and rows[0]["action"] == "retry"
    assert rows[0]["affected"] == ["c", "d", "e"]
    assert rows[1]["action"] == "merge"
    assert next(r for r in rows if r["key"] == "c")["waiting_for"] == ["a", "b"]
    attempts[1]["handoff"] = dict(merged_sha="head", commands=[dict(exit_code=1)])
    snap["inbox"].append(dict(attempt_id="a2", kind="approval", interaction_id="approval"))
    latest = build_brief(snap)
    assert latest["version"] != brief["version"]
    assert latest["interactions"] == {"a2": "approval"}
    assert latest["data"]["items"][0]["action"] == "approval"
    snap["inbox"].clear()
    items[1]["status"] = "uncertain"
    assert [r["action"] for r in build_brief(snap)["data"]["items"]][:2] == [
        "check_launch",
        "inspect",
    ]
    items[1]["status"] = "interrupted"
    snap["task"]["status"] = "paused"
    assert "retry" not in [r["action"] for r in build_brief(snap)["data"]["items"]]
    snap["task"]["cancel_requested"] = True
    assert all(r["action"] == "stopped" for r in build_brief(snap)["data"]["items"])


@pytest.fixture
def pending(tmp_path, monkeypatch):
    cli = str(Path("apps/desktop/e2e/fixtures/codex_cli.py").resolve())
    monkeypatch.setenv("MEMCANVAS_CODEX_BIN", cli)
    monkeypatch.setenv("MEMCANVAS_CLAUDE_BIN", cli)
    monkeypatch.setenv("MC_FIXTURE_ROOT", str(tmp_path))
    ws = tmp_path / "ws"
    ws.mkdir()
    app = create_app(workspace_dir=ws, workspaces_root=tmp_path, auto_seed_demo=False)
    with TestClient(app) as client:
        cid = client.post("/api/canvases", json={"title": "Local"}).json()["id"]
        res = client.post(
            f"/api/canvases/{cid}/tasks",
            json={
                "goal": "check /Users/example/private and token=example_secret",
                "items": [
                    dict(
                        item_key="a",
                        title="Analyze",
                        prompt="M2_ITEM_A worker private data",
                        executor="codex",
                        transport="app-server",
                        model="fixture/plan",
                        provider="",
                    )
                ],
            },
        ).json()
        path = "/api/tasks/" + res["task"]["id"]
        assert not res["draft"]["errors"]
        assert client.get(path + "/snapshot").json()["briefing"] is None
        confirm = client.post(
            path + "/confirm",
            json=dict(
                confirmation_key="confirm_review",
                draft_revision=res["draft"]["revision"],
                plan_digest=res["draft"]["plan_digest"],
            ),
        )
        assert confirm.is_success, confirm.text
        for _ in range(120):
            snap = client.get(path + "/snapshot").json()
            if snap["items"][0]["status"] == "awaiting_verification":
                break
            time.sleep(0.05)
        assert snap["items"][0]["status"] == "awaiting_verification", snap["items"]
        req = dict(coding_agent="codex", language="zh", version=snap["briefing"]["version"])
        preview = client.post(path + "/review/preview", json=req)
        assert preview.is_success, preview.text
        context = preview.json()
        req["context_digest"] = context["context_digest"]
        yield client, path, req, context


def test_review_uses_only_previewed_data_replays_receipt_and_expires(pending, monkeypatch):
    client, path, req, context = pending
    calls = []

    async def generate(command, prompt):
        calls.append(prompt)
        assert "--ephemeral" in command[0]
        return json.dumps(
            {"summary": "Done", "observations": [{"key": "a", "note": "Review bundle"}]}
        )

    monkeypatch.setattr(reviews, "run_prompt", generate)
    for bad in [dict(coding_agent="claude"), dict(language="en"), dict(version="0" * 64)]:
        assert client.post(path + "/review", json=req | bad).status_code == 409
    assert not calls
    first = client.post(path + "/review", json=req)
    assert first.is_success, first.text
    assert client.post(path + "/review", json=req).json() == first.json()
    assert len(calls) == 1
    assert json.loads(calls[0].splitlines()[-1]) == context["context_summary"]
    for private in (
        "example_secret",
        "/Users/example",
        "worker private data",
        "session_id",
        "dispatch_key",
    ):
        assert private not in calls[0]
    snap = client.get(path + "/snapshot").json()
    assert snap["briefing"]["reviews"] == [first.json()]
    assert not snap["inbox"] and len(snap["attempts"]) == 1
    item = snap["items"][0]
    assert item["status"] == "awaiting_verification"
    client.post(
        path + "/items/" + item["id"] + "/verify", json={"expected_attempt": 1}
    ).raise_for_status()
    after = client.get(path + "/snapshot").json()
    assert after["task"]["status"] == "completed" and not after["briefing"]["reviews"]
    assert client.post(path + "/review", json=req).status_code == 409
    assert len(calls) == 1


def test_in_flight_review_does_not_lock_controls_or_publish_stale_advice(pending, monkeypatch):
    client, path, req, _ = pending
    entered = threading.Event()
    release = threading.Event()

    async def generate(command, prompt):
        entered.set()
        await asyncio.to_thread(release.wait, 5)
        return '{"summary":"late"}'

    monkeypatch.setattr(reviews, "run_prompt", generate)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(client.post, path + "/review", json=req)
        try:
            assert entered.wait(3)
            assert client.post(path + "/review", json=req).status_code == 409
            client.post(path + "/pause").raise_for_status()
        finally:
            release.set()
        assert future.result(timeout=3).status_code == 409
    assert not any(
        e["message_type"] == "coordinator.review"
        for e in client.get(path + "/messages").json()["events"]
    )


def test_review_invalid_advice_offline_and_changed_executable(pending, monkeypatch):
    client, path, req, _ = pending
    replies = iter(
        [
            '{"summary":"ok","action":"verify"}',
            '{"summary":"ok","observations":[{"key":"fake","note":"x"}]}',
            '{"summary":"ok","observations":[{"key":"a","note":"x"},{"key":"a","note":"y"}]}',
        ]
    )

    async def generate(command, prompt):
        return next(replies)

    monkeypatch.setattr(reviews, "run_prompt", generate)
    for error in [502, 502, 502, 503]:
        assert client.post(path + "/review", json=req).status_code == error
    monkeypatch.setenv("MEMCANVAS_CODEX_BIN", "/missing/cli")
    assert client.post(path + "/review", json=req).status_code == 409
    assert not client.get(path + "/snapshot").json()["briefing"]["reviews"]
