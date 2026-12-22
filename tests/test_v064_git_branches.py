import subprocess
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from memcanvas.storage.run_repo import AgentRunRecord
from memcanvas_server.app import create_app
from memcanvas_server.coding.checkout import lock_repository

LIST = "/api/repo/git/branches"
SWITCH = "/api/repo/git/checkout"


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


@pytest.fixture
def project(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.email", "tests@example.invalid")
    git(repo, "config", "user.name", "Tests")
    (repo / "file").write_text("base")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "base")
    git(repo, "branch", "topic/local")
    with TestClient(create_app(tmp_path / "ws", workspaces_root=tmp_path)) as client:
        assert not client.get(LIST).json()["bound"]
        assert client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)}).is_success
        cid = client.post("/api/canvases", json={"title": "Git"}).json()["id"]
        yield client, repo, cid


def test_list_and_detached(project):
    client, repo, cid = project
    git(repo, "tag", "topic/local")
    git(repo, "update-ref", "refs/remotes/origin/remote", "HEAD")
    (repo / "untracked").write_text("dirty")
    result = client.get(LIST, params={"canvas_id": cid}).json()
    assert result["branches"] == ["main", "topic/local"]
    assert result["current"] == "main" and not result["detached"]
    assert result["dirty"] and result["dirty_count"] == 1
    git(repo, "switch", "--detach")
    result = client.get(LIST).json()
    assert result["detached"] and result["current"] is None
    assert result["head_sha"] == git(repo, "rev-parse", "HEAD")


def test_checkout_event(project):
    client, repo, cid = project
    with client.websocket_connect("/ws/events") as events:
        result = client.post(SWITCH, json={"branch": "topic/local", "canvas_id": cid})
        assert result.json()["current"] == git(repo, "branch", "--show-current") == "topic/local"
        assert events.receive_json()["event_type"] == "workspace.repo_updated"


def test_invalid_refs(project):
    client, repo, _ = project
    git(repo, "tag", "release")
    for ref in (
        "--force",
        "-",
        "unknown",
        "a..b",
        "main\n",
        "main\0",
        "release",
        "refs/heads/main",
        git(repo, "rev-parse", "HEAD"),
    ):
        assert client.post(SWITCH, json={"branch": ref}).status_code == 400
    assert git(repo, "branch", "--show-current") == "main"


def test_dirty_conflict(project):
    client, repo, _ = project
    (repo / "file").write_text("changed")
    git(repo, "commit", "-am", "change")
    (repo / "file").write_text("unsaved")
    assert client.post(SWITCH, json={"branch": "topic/local"}).status_code == 409
    assert (repo / "file").read_text() == "unsaved"
    assert git(repo, "branch", "--show-current") == "main"


def test_repository_busy(project):
    client, repo, _ = project
    with lock_repository(repo):
        assert client.post(SWITCH, json={"branch": "topic/local"}).status_code == 409


@pytest.mark.parametrize("mode,code", [("direct", 409), ("worktree", 200)])
def test_active_run(project, mode, code):
    client, _, cid = project
    ws = client.app.state.memcanvas.workspace
    ws.runs.create_run(
        AgentRunRecord(
            id="active",
            canvas_id=cid,
            actor_id="human",
            model="test",
            prompt="offline",
            config={"execution_location": mode},
            created_at=datetime.now(UTC).isoformat(),
        )
    )
    assert client.post(SWITCH, json={"branch": "topic/local"}).status_code == code


def test_read_only(project, monkeypatch):
    client, _, cid = project
    scope = client.app.state.memcanvas.workspace.scope
    monkeypatch.setattr(scope, "_is_local_owner", lambda actor: False)
    scope.grant("human", cid, "read")
    assert client.get(LIST, params={"canvas_id": cid}).is_success
    assert client.post(SWITCH, json={"branch": "topic/local", "canvas_id": cid}).status_code == 403


def test_non_git_directory(tmp_path):
    repo = tmp_path / "plain"
    repo.mkdir()
    with TestClient(create_app(tmp_path / "ws", workspaces_root=tmp_path)) as client:
        assert client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)}).is_success
        result = client.get(LIST).json()
        assert result["bound"] and not result["is_git_repo"]
        assert result["branches"] == [] and result["dirty_count"] == 0
        assert client.post(SWITCH, json={"branch": "main"}).status_code == 409


def test_non_conflicting_edits_survive_checkout(project):
    client, repo, _ = project
    (repo / "file").write_text("unsaved")
    response = client.post(SWITCH, json={"branch": "topic/local"})
    assert response.is_success and response.json()["dirty_count"] == 1
    assert (repo / "file").read_text() == "unsaved"
