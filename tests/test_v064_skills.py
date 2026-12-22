import os

import pytest
from fastapi.testclient import TestClient
from memcanvas_server.app import create_app
from memcanvas_server.coding.skills import discover_skills


def skill(root, name, description="safe"):
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "SKILL.md"
    path.write_text(f"---\nname: '{name}'\ndescription: {description}\n---\nNever run this.")
    return path


@pytest.fixture
def roots(tmp_path, monkeypatch):
    user = tmp_path / "user"
    other = tmp_path / "other"
    monkeypatch.setenv("MEMCANVAS_USER_SKILLS_DIRS", os.pathsep.join(map(str, [user, other])))
    repo = tmp_path / "repo"
    repo.mkdir()
    return repo, user, other


def test_project_and_user(roots, tmp_path):
    repo, user, other = roots
    skill(user, "review", "hidden")
    skill(other, "local", '"user: skill"')
    skill(repo / ".agents/skills", "review", ">-\n  check\n  everything")
    skill(repo / ".claude/skills", "build")
    skill(repo / ".codex/skills", "audit")
    skill(repo / "ignored", "ignored")
    with TestClient(create_app(tmp_path / "ws", workspaces_root=tmp_path)) as client:
        project = client.post("/api/projects", json={"root_path": str(repo)}).json()
        result = client.get(f"/api/canvases/{project['default_canvas_id']}/skills")
        assert result.is_success
        assert result.json() == [
            {"name": "audit", "description": "safe", "scope": "project"},
            {"name": "build", "description": "safe", "scope": "project"},
            {"name": "review", "description": "check everything", "scope": "project"},
            {"name": "local", "description": "user: skill", "scope": "user"},
        ]
        assert client.get(f"/api/projects/{project['id']}/skills").json() == result.json()


def test_unbound_read_role(roots, tmp_path, monkeypatch):
    _, user, _ = roots
    skill(user, "local")
    with TestClient(create_app(tmp_path / "ws", workspaces_root=tmp_path)) as client:
        cid = client.post("/api/canvases", json={"title": "plain"}).json()["id"]
        url = f"/api/canvases/{cid}/skills"
        scope = client.app.state.memcanvas.workspace.scope
        monkeypatch.setattr(scope, "_is_local_owner", lambda actor: False)
        with monkeypatch.context() as denied:
            denied.setattr(scope._store, "get_scope_role", lambda actor, canvas: None)
            assert client.get(url).status_code == 403
        scope.grant("human", cid, "read")
        assert client.get(url).json()[0]["name"] == "local"


def test_escape_and_size(roots, tmp_path):
    repo, user, _ = roots
    outside = skill(tmp_path / "outside/skills", "escape")
    (repo / ".codex").symlink_to(tmp_path / "outside")
    (user / "link").mkdir(parents=True)
    (user / "link/SKILL.md").symlink_to(outside)
    (user / "folder").symlink_to(outside.parent)
    skill(user, "huge", "a" * 65536)
    skill(user, "unsafe", "!!python/object/apply:os.system ['false']")
    skill(user, "bad").write_bytes(b"\xff")
    assert discover_skills(repo) == []


def test_total_cap(roots):
    repo, user, _ = roots
    for i in range(110):
        skill(user, f"test-{i:03}")
    skill(repo / ".codex/skills", "z")
    result = discover_skills(repo)
    assert len(result) == 100
    assert result[0]["name"] == "z"
    assert result[-1]["name"] == "test-098"
