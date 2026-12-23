"""Real Git, the production SQLite router, and an offline coding agent."""

import subprocess
from pathlib import Path

import pytest
from memcanvas_server.coding import checkpoints
from memcanvas_server.coding.checkout import lock_repository
from test_codex_app_server import desk as desk
from test_codex_app_server import launch, wait


def git(path, *args):
    return subprocess.check_output(["git", "-C", path, *args], text=True).strip()


def turn(desk, **kwargs):
    run = wait(desk[0], launch(desk, "basic", **kwargs))
    assert run["status"] == "completed", run
    return run, f"/api/agent/sessions/{run['session_id']}/rewind"


def rewind(client, url, run, restore=True):
    return client.post(url, json={"run_id": run["id"], "restore_files": restore})


def test_turn_keeps_index_status_and_head(desk, tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / ".gitignore").write_text("ignored\n")
    (root / "ignored").write_text("private")
    (root / "sample").write_text("staged")
    git(root, "add", "sample")
    (root / "sample").write_text("before")
    (root / "other").write_text("new")
    before = git(root, "status", "--porcelain")
    index = (root / ".git/index").read_bytes()
    head = git(root, "rev-parse", "HEAD")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    run, _ = turn(desk)
    cp = run["config"]["checkpoint"]
    assert cp["scope"] == run["session_id"]
    for offset, key in enumerate(("pre_ref", "post_ref")):
        ref = cp[key]
        assert ref == f"refs/memcanvas/checkpoints/{cp['scope']}/ordinal/{cp['ordinal'] + offset}"
        assert git(root, "show", ref + ":sample") == "before"
        assert git(root, "show", ref + ":other") == "new"
        assert "ignored" not in git(root, "ls-tree", "--name-only", ref)
        assert git(root, "rev-parse", ref + "^") == head
        assert git(root, "log", "-1", "--format=%an", ref) == "MemCanvas"
    assert (root / ".git/index").read_bytes() == index
    assert git(root, "status", "--porcelain") == before
    assert git(root, "rev-parse", "HEAD") == head


def test_unborn(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "new").write_text("first")
    commit, _ = checkpoints.snapshot(
        tmp_path, "refs/memcanvas/checkpoints/test/ordinal/1", "test", save_index=True
    )
    assert git(tmp_path, "show", commit + ":new") == "first"
    assert not (tmp_path / ".git/index").exists()


@pytest.mark.parametrize("fail", [False, True])
def test_file_rewind_and_io_recovery(desk, tmp_path, monkeypatch, fail):
    client, base = desk
    ws = client.app.state.memcanvas.workspace
    root = tmp_path / "repo"
    (root / "sample").write_text("original index")
    git(root, "add", "sample")
    (root / "sample").write_text("original content")
    (root / "deleted").write_text("recover")
    (root / ".gitignore").write_text("ignored\n")
    att = client.post(base + "/composer-attachments", files={"file": ("note.txt", b"abc")}).json()
    run, url = turn(desk, attachments=[{"id": att["id"]}], prompt="try again")
    (root / "sample").write_text("later index")
    (root / "added").write_text("new")
    git(root, "add", "sample", "added")
    (root / "sample").write_text("later content")
    (root / "ignored").write_text("do not touch")
    (root / "deleted").unlink()
    (root / "untracked").write_text("new")
    session = ws.runs.get_session(run["session_id"])
    index = root / ".git/index"
    before = index.read_bytes()
    if fail:
        apply = checkpoints._apply_tree

        def inject(path, source, target, scratch):
            apply(path, source, target, scratch)
            if scratch.name == "forward":
                assert (root / "sample").read_text() == "original content"
                index.write_bytes(b"broken")
                raise OSError("simulated disk failure")

        monkeypatch.setattr(checkpoints, "_apply_tree", inject)
    response = rewind(client, url, run)
    assert (root / "ignored").read_text() == "do not touch"
    backup = git(root, "for-each-ref", "--format=%(refname)", "refs/memcanvas/pre-rewind")
    assert backup, response.text
    assert git(root, "show", backup + ":sample") == "later content"
    if fail:
        assert response.status_code == 409 and "Restored backup" in response.text, response.text
        assert (root / "sample").read_text() == "later content"
        assert (root / "added").read_text() == (root / "untracked").read_text() == "new"
        assert not (root / "deleted").exists()
        assert index.read_bytes() == before
        assert ws.runs.get_session(session.id) == session
        assert ws.runs.get_run(run["id"]).status == "completed"
    else:
        assert response.is_success, response.text
        data = response.json()
        assert data["files_restored"] and data["pre_rewind_ref"] == backup
        assert data["prompt"] == "try again" and data["restored_attachments"] == [att]
        assert (root / "sample").read_text() == "original content"
        assert git(root, "show", ":sample") == "original index"
        assert (root / "deleted").read_text() == "recover"
        assert not (root / "added").exists() and not (root / "untracked").exists()
        assert not ws.runs.get_session(session.id).external_session
        assert ws.runs.get_run(run["id"]).status == "rewound"


def test_isolated_checkout_and_staged_removal(desk, tmp_path, monkeypatch):
    client, _ = desk
    ws = client.app.state.memcanvas.workspace
    root = tmp_path / "repo"
    run, url = turn(desk, execution_location="worktree")
    cp = run["config"]["checkpoint"]
    assert cp["worktree_isolated"] and cp["scope"] == run["checkout_id"]
    path = Path(cp["workdir"])
    (path / "local").touch()
    (root / "local").touch()
    ws.runs.acquire_checkout_lease(lease_id="lease", checkout_id=cp["scope"], run_id=run["id"])
    assert rewind(client, url, run).status_code == 409
    ws.runs.release_checkout_lease(cp["scope"], run_id=run["id"])
    response = rewind(client, url, run)
    assert response.is_success, response.text
    assert not (path / "local").exists() and (root / "local").exists()
    rename = Path.rename
    moves = []

    def observe(source, dest):
        if source == path:
            moves.append(dest)
        return rename(source, dest)

    monkeypatch.setattr(Path, "rename", observe)
    result = client.post(f"/api/checkouts/{cp['scope']}/discard")
    assert result.is_success, result.text
    (staged,) = moves
    assert staged.parent == path.parent and staged.name.startswith(f".removing-{cp['scope']}-")
    assert not staged.exists() and not path.exists()
    assert str(path) not in git(root, "worktree", "list")
    assert cp["scope"] not in git(root, "branch")


def test_guards_and_conversation_only(desk, tmp_path):
    client, _ = desk
    root = tmp_path / "repo"
    run, url = turn(desk)
    (root / "later").touch()
    with lock_repository(root):
        assert rewind(client, url, run).status_code == 409
    for op in ["MERGE_HEAD", "REBASE_HEAD", "index.lock"]:
        marker = root / ".git" / op
        marker.touch()
        assert rewind(client, url, run).status_code == 409
        marker.unlink()
    git(root, "update-ref", "-d", run["config"]["checkpoint"]["pre_ref"])
    assert rewind(client, url, run).status_code == 409
    assert not git(root, "for-each-ref", "refs/memcanvas/pre-rewind")
    assert rewind(client, url, run, False).json()["files_restored"] is False
    assert (root / "later").exists()


def test_failed_capture_degrades(desk, monkeypatch):
    def timeout(*args, **kwargs):
        raise TimeoutError("slow checkpoint")

    monkeypatch.setattr(checkpoints, "snapshot", timeout)
    run, url = turn(desk)
    assert run["config"]["checkpoint_error"] == "slow checkpoint"
    assert rewind(desk[0], url, run).status_code == 409
    assert rewind(desk[0], url, run, False).is_success


def test_verified_suffix_and_missing_attachment(desk, tmp_path):
    client, base = desk
    root = tmp_path / "repo"
    att = client.post(base + "/composer-attachments", files={"file": ("gone.txt", b"abc")}).json()
    first, url = turn(desk, attachments=[{"id": att["id"]}])
    client.delete(att["url"]).raise_for_status()
    (root / "new").write_text("later")
    second, _ = turn(desk, session_id=first["session_id"])
    info = client.get(url + "-preview", params={"run_id": first["id"]}).json()
    assert info["restorable"] and info["turn_count"] == 2
    result = rewind(client, url, first).json()
    assert result["rewound_run_ids"] == [first["id"], second["id"]]
    assert result["restored_attachments"] == [] and not (root / "new").exists()


def test_cross_checkout_suffix_is_refused(desk, tmp_path):
    client, _ = desk
    root = tmp_path / "repo"
    first, url = turn(desk)
    second, _ = turn(desk, session_id=first["session_id"], execution_location="worktree")
    (root / "new").touch()
    assert rewind(client, url, first).status_code == 409
    assert (root / "new").exists()
    assert not git(root, "for-each-ref", "refs/memcanvas/pre-rewind")
    assert rewind(client, url, first, False).json()["rewound_run_ids"] == [
        first["id"],
        second["id"],
    ]


def test_rebound_repo_with_matching_objects_is_refused(desk, tmp_path):
    import shutil

    client, _ = desk
    run, url = turn(desk)
    other = tmp_path / "other"
    shutil.copytree(tmp_path / "repo", other)
    (other / "new").touch()
    client.post("/api/workspace/bind-repo", json={"repo_root": str(other)}).raise_for_status()
    assert rewind(client, url, run).status_code == 409
    assert (other / "new").exists()
    assert not git(other, "for-each-ref", "refs/memcanvas/pre-rewind")


def test_interrupted_write_restores_partial_tree(desk, tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "restore").write_text("before")
    run, url = turn(desk)
    (root / "restore").write_text("after")
    (root / "other").write_text("after")
    apply = checkpoints._apply_tree

    def interrupt(path, source, target, scratch):
        if scratch.name == "forward":
            (path / "restore").write_text("interrupted")
            (path / "other").unlink()
            raise OSError("partial write")
        apply(path, source, target, scratch)

    monkeypatch.setattr(checkpoints, "_apply_tree", interrupt)
    response = rewind(desk[0], url, run)
    assert response.status_code == 409 and "Restored backup" in response.text
    assert (root / "restore").read_text() == (root / "other").read_text() == "after"
    assert desk[0].app.state.memcanvas.workspace.runs.get_run(run["id"]).status == "completed"


def test_hardened_environment_and_index_isolation(tmp_path, monkeypatch):
    from memcanvas_server.coding.checkout import _git_result

    observed = {}

    def probe(argv, **options):
        observed.update(argv=argv, **options)

    monkeypatch.setenv("GIT_DIR", "/wrong")
    monkeypatch.setenv("GIT_INDEX_FILE", "/wrong")
    monkeypatch.setattr(subprocess, "run", probe)
    _git_result(
        tmp_path,
        "commit-tree",
        "tree",
        env_extra={"GIT_INDEX_FILE": "scratch"},
        input_text="message",
    )
    assert observed["input"] == "message"
    assert observed["argv"][3:-2] == [
        "-c",
        "safe.bareRepository=explicit",
        "-c",
        "gc.auto=0",
        "-c",
        "maintenance.auto=false",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "core.hooksPath=/dev/null",
    ]
    env = observed["env"]
    assert "GIT_DIR" not in env and env["GIT_INDEX_FILE"] == "scratch"
    assert env["GIT_CEILING_DIRECTORIES"] == str(tmp_path.parent)
    assert env["GIT_OPTIONAL_LOCKS"] == env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GIT_NO_LAZY_FETCH"] == "1"


def test_ignored_file_collision_is_never_overwritten(desk, tmp_path):
    root = tmp_path / "repo"
    (root / "secret").write_text("original")
    run, url = turn(desk)
    (root / ".gitignore").write_text("secret\n")
    (root / "secret").write_text("local")
    response = rewind(desk[0], url, run)
    assert response.status_code == 409 and "ignored" in response.text
    assert (root / "secret").read_text() == "local"
    assert desk[0].app.state.memcanvas.workspace.runs.get_run(run["id"]).status == "completed"
