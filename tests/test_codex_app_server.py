"""Exercise production Codex dispatch with an isolated, deterministic stdio peer."""

import asyncio
import json
import os
import signal
import subprocess
import time
from pathlib import Path
from unittest.mock import AsyncMock, Mock, call

import pytest
from fastapi.testclient import TestClient
from memcanvas_server.app import create_app
from memcanvas_server.coding import runner


@pytest.fixture
def desk(tmp_path, monkeypatch):
    cli = Path(__file__).resolve().parents[1] / "apps/desktop/e2e/fixtures/codex_cli.py"
    monkeypatch.setenv("MEMCANVAS_CODEX_BIN", str(cli))
    monkeypatch.setenv("MC_TEST_INTERRUPT", str(tmp_path / "interrupted"))
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-qm",
            "test",
            "--allow-empty",
        ],
        cwd=repo,
        check=True,
    )
    app = create_app(
        tmp_path / "workspace",
        workspaces_root=tmp_path,
        auto_seed_demo=False,
    )
    with TestClient(app) as client:
        client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)}).raise_for_status()
        cid = client.post("/api/canvases", json={"title": "Test"}).json()["id"]
        yield client, f"/api/canvases/{cid}"


def launch(desk, model, **opts):
    client, base = desk
    res = client.post(
        base + "/coding/runs",
        json={
            "prompt": "Check",
            "model": model,
            "coding_agent": "codex",
            "auto_sync_drift": False,
            "permission_mode": "ask",
            **opts,
        },
    )
    assert res.is_success, res.text
    return "/api/agent/runs/" + res.json()["run_id"]


def wait(client, path, field="finished"):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        data = client.get(path).json()
        if data["run"]["status"] != "running":
            assert field == "finished", data["run"]["terminated_reason"]
            return data["run"]
        if data.get(field):
            return data
        time.sleep(0.025)
    raise AssertionError(f"Timed out waiting for {field}")


def test_interactive_followup_replay_and_resume(desk):
    client, base = desk
    path = launch(desk, "multi")
    detail = wait(client, path, "pending_approvals")
    run = detail["run"]
    assert run["config"]["transport"] == "app-server"
    assert detail["streaming_text"] == "ready "
    approval = detail["pending_approvals"][0]
    assert approval["args"]["command"] == "git status --short"
    approve = {"approved": True, "approval_id": approval["approval_id"]}
    assert client.post(path + "/approve", json={**approve, "approve_all_in_run": True}).is_error
    assert client.post(path + "/approve", json=approve).is_success
    assert client.post(path + "/approve", json=approve).is_error
    q = wait(client, path, "pending_questions")["pending_questions"][0]
    data = {
        "question_id": q["question_id"],
        "answers": [{"question": "选择验证方式", "selected": ["本机"]}],
    }
    assert client.post(path + "/answer", json=data).is_error
    data["answers"].append({"question": "补充说明", "selected": [], "other_text": "核对结果"})
    assert client.post(path + "/answer", json=data).is_success
    assert client.post(path + "/answer", json=data).is_error
    steer = dict(session_id=run["session_id"], turn_id="turn", text="检查依赖")
    for invalid in [dict(turn_id="old"), dict(session_id="other")]:
        assert client.post(path + "/steer", json={**steer, **invalid}).status_code == 409
    assert client.post(path + "/steer", json=steer).json()["accepted"]
    result = wait(client, path)
    assert result["status"] == "completed" and result["final_answer"] == "ready answered done!"
    summary = result["cost"]["coding_summary"]
    assert summary["accepted_inputs"] == ["检查依赖"] and summary["turn_id"] == "turn"
    assert client.post(path + "/steer", json=steer).status_code == 409
    calls = result["traces"][0]["tool_calls"]
    assert len(calls) == 1 and calls[0]["ok"] and calls[0]["summary"]["output"] == "clean"
    assert not client.get("/api/agent/inbox").json()
    frames = [
        json.loads(line[6:])
        for line in client.get(path + "/events").text.splitlines()
        if line.startswith("data: ")
    ]
    assert [f["payload"]["phase"] for f in frames if f["event_type"] == "coding.phase"] == [
        "connecting", "initializing", "starting_turn", "waiting_first_token",
    ]
    assert [f["event_type"] for f in frames].count("tool.interaction_resolved") == 2
    assert frames[-1]["event_type"] == "run.completed"
    path = launch(desk, "basic", session_id=run["session_id"])
    assert (
        wait(client, path)["cost"]["coding_summary"]["external_session_id"]
        == summary["external_session_id"]
    )
    wrong = client.post(
        base + "/coding/runs",
        json={"prompt": "test", "coding_agent": "claude", "transport": "app-server"},
    )
    assert wrong.is_error


def test_parallel_checkouts_scope_same_rpc_id_and_interrupt(desk, tmp_path):
    client, _ = desk
    a, b = [launch(desk, mode, execution_location="worktree") for mode in ("cancel", "deny")]
    x, y = [wait(client, path, "pending_approvals")["pending_approvals"][0] for path in (a, b)]
    assert x["args"]["cwd"] != y["args"]["cwd"]
    assert x["approval_id"] != y["approval_id"]
    assert len(client.get("/api/agent/inbox").json()) == 2
    cross = {"approval_id": x["approval_id"], "approved": True}
    assert client.post(b + "/approve", json=cross).is_error
    assert client.post(a + "/cancel").json()["cancelled"]
    assert wait(client, a)["status"] == "cancelled"
    assert (tmp_path / "interrupted").read_text().startswith("thread-")
    assert client.post(a + "/approve", json=cross).is_error
    assert client.post(
        b + "/approve", json={"approval_id": y["approval_id"], "approved": False}
    ).is_success
    assert wait(client, b)["status"] == "completed"
    assert not client.get("/api/agent/inbox").json()


@pytest.mark.parametrize(
    "model,reason",
    [
        ("bad-path", "checkout"),
        ("bad-sandbox", "sandbox"),
        ("error", "fixture failure"),
        ("lost", "disconnected"),
    ],
)
def test_rejects_mismatch_and_never_replays(desk, model, reason):
    client, base = desk
    run = wait(client, launch(desk, model, permission_mode="read-only"))
    assert run["status"] == "failed" and reason in run["terminated_reason"]
    assert len(client.get(base + "/agent/runs").json()) == 1
    assert not client.get("/api/agent/inbox").json()


def test_read_only_cannot_grant_escalation_and_review_displays_diff(desk):
    client, _ = desk
    assert wait(client, launch(desk, "deny", permission_mode="read-only"))["status"] == "completed"
    path = launch(desk, "file")
    key = wait(client, path, "pending_approvals")["pending_approvals"][0]["approval_id"]
    assert client.post(path + "/approve", json={"approval_id": key, "approved": True}).is_success
    approval = wait(client, path, "pending_approvals")["pending_approvals"][0]
    assert approval["args"]["changes"][0]["diff"] == "+fixture"
    assert client.post(
        path + "/approve", json={"approval_id": approval["approval_id"], "approved": False}
    ).is_success
    run = wait(client, path)
    assert run["status"] == "completed"
    assert not run["traces"][0]["tool_calls"][-1]["ok"]


@pytest.mark.parametrize("model", ["withdraw", "completed-early"])
def test_coordinator_routes_inbox_and_withdrawal(desk, model):
    client, base = desk
    draft = client.post(
        base + "/tasks",
        json={
            "goal": "Inspect",
            "items": [
                {
                    "item_key": "review",
                    "prompt": "Review",
                    "executor": "codex",
                    "model": model,
                    "permission_mode": "ask",
                    "execution_location": "worktree",
                }
            ],
        },
    ).json()
    assert not draft["errors"]
    tid = draft["task"]["id"]
    response = client.post(
        f"/api/tasks/{tid}/confirm",
        json={
            "confirmation_key": "offline",
            "draft_revision": draft["revision"],
            "plan_digest": draft["plan_digest"],
        },
    )
    assert response.is_success, response.text
    path = "/api/agent/runs/" + response.json()["attempts"][0]["run_id"]
    detail = wait(client, path, "pending_questions")
    assert not detail["pending_approvals"] and not detail["codex_turn"]["can_steer"]
    (question,) = client.get("/api/agent/inbox").json()
    assert (
        question["task_id"] == tid
        and question["attempt_id"] == response.json()["attempts"][0]["id"]
    )
    assert client.post(
        path + "/answer",
        json={
            "question_id": question["question_id"],
            "answers": [{"question": "选择验证方式", "selected": ["本机"]}],
        },
    ).is_success
    assert wait(client, path)["status"] == "completed"


def test_mac_gui_lookup_preserves_explicit_selection(monkeypatch):
    from memcanvas_server.coding import adapters

    monkeypatch.setattr(adapters.sys, "platform", "darwin")
    monkeypatch.delenv("MEMCANVAS_CODEX_BIN", raising=False)
    monkeypatch.setattr(
        adapters.shutil,
        "which",
        lambda name, path=None: "/opt/homebrew/bin/codex" if path else None,
    )
    adapter = adapters.CodexAdapter()
    assert adapter.executable() == ["/opt/homebrew/bin/codex"]
    env = {"PATH": "/usr/bin:/bin"}
    assert adapter.process_env(env)["PATH"] == "/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin"
    assert env["PATH"] == "/usr/bin:/bin"
    monkeypatch.setenv("MEMCANVAS_CODEX_BIN", "missing-cli")
    assert not adapter.executable()


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
@pytest.mark.parametrize("gone", [True, False])
def test_group_exit_race_requires_confirmed_disappearance(monkeypatch, gone):
    process = Mock(pid=42, wait=AsyncMock())
    kill = Mock(side_effect=[PermissionError(), ProcessLookupError() if gone else None])
    monkeypatch.setattr(runner.os, "killpg", kill)
    if gone:
        asyncio.run(runner._terminate_group(process))
        process.wait.assert_awaited_once()
    else:
        with pytest.raises(PermissionError):
            asyncio.run(runner._terminate_group(process))
    assert kill.call_args_list == [call(42, signal.SIGTERM), call(42, 0)]
