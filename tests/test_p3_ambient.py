"""P3 acceptance uses a disposable workspace and a local scripted provider."""

import sqlite3
import time

import pytest
from scripted_dialect import ScriptedDialect
from fastapi.testclient import TestClient
from memcanvas.domain.models import Attachment
from memcanvas.storage.run_repo import AgentRunRecord
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_mcp.server import MemCanvasMCPServer
from memcanvas_server.app import create_app
from memcanvas_server.orchestration import ambient
from test_m3b_memory_cycle import _file_sha, _init_repo


def test_legacy_run_upgrade(tmp_path):
    path = tmp_path / "legacy.db"
    with MemCanvasWorkspace(path) as ws:
        ws.canvas.create_canvas("human", "Project", canvas_id="c")
        ws.runs.create_run(
            AgentRunRecord(
                id="old",
                canvas_id="c",
                model="m",
                actor_id="human",
                status="completed",
                prompt="original",
                created_at="then",
            )
        )
    with sqlite3.connect(path) as db:
        db.execute("ALTER TABLE agent_runs DROP COLUMN memory_hits_json")
        old = db.execute("SELECT * FROM agent_runs").fetchone()
    with MemCanvasWorkspace(path) as ws:
        assert ws.runs.get_run("old").memory_hits == []
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT * FROM agent_runs").fetchone() == (*old, "[]")
        ws.runs.update_run("old", memory_hits=[{"node_id": "n"}])
        assert ws.runs.update_run("old", status="completed").memory_hits == [{"node_id": "n"}]
        assert ws.runs.update_run("old", memory_hits=[]).memory_hits == []


@pytest.fixture
def project(tmp_path, monkeypatch):
    repo, directory = tmp_path / "repo", tmp_path / "ws"
    _init_repo(repo)
    app = create_app(directory, workspaces_root=tmp_path, allow_any_workspace=True)
    ScriptedDialect(monkeypatch, app, reply="Decision: Boot must use lazy loading.")
    with TestClient(app) as client:
        client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)}).raise_for_status()
        ws = app.state.memcanvas.workspace
        ws.canvas.create_canvas("human", "Boot", canvas_id="p3")
        yield client, ws, repo, directory


BASE = "/api/canvases/p3"


def _home(client, directory):
    return client.post(BASE + "/bot-home", json={"workspace_dir": str(directory)}).json()


def _launch(client, session=None):
    result = client.post(
        BASE + "/coding/runs",
        json={
            "session_id": session, "permission_mode": "read-only",

            "model": "m1",
            "prompt": "Boot architecture",
        },
    )
    result.raise_for_status()
    data = result.json()
    run = client.get("/api/agent/runs/" + data["run_id"]).json()["run"]
    assert data["memory_hits"] == run["memory_hits"]
    return run


def test_drift_provenance_and_timeline(project, monkeypatch):
    client, ws, repo, directory = project
    path = repo / "src/boot.py"
    for i, name in enumerate(
        ["Boot", "pending", "rejected", "dangling", "Other", "archived", "superseded"]
    ):
        if name in ("pending", "rejected"):
            ws.coordination.insert(
                "memory_candidates",
                id=name,
                canvas_id="p3",
                kind="decision",
                status=name,
                title=name,
                content=name,
                created_at="then",
                updated_at="then",
            )
        meta = {"candidate_id": name} if i in (1, 2, 3) else {}
        if name == "superseded":
            meta["superseded_by"] = "Boot"
        ws.canvas.upsert_node(
            "human",
            "p3",
            expected_rev=i,
            kind="decision",
            title=name,
            node_id=name,
            content="Other" if i == 4 else f"Boot {name}",
            metadata=meta,
            status="archived" if name == "archived" else "active",
            attachments=[
                Attachment(
                    type="code_ref",
                    title="src",
                    uri="src/boot.py" if not i else "src/pack.py",
                    sha256=_file_sha(path),
                )
            ],
        )
    ws.canvas.link_nodes(
        "human",
        "p3",
        expected_rev=7,
        src_ref="p3@HEAD:Boot",
        dst_ref="p3@HEAD:pending",
        relation="references",
        rationale="hidden rationale",
    )
    ws.canvas.commit_snapshot("human", "p3", expected_rev=8)
    path.write_text("return 42")
    checks = []
    original = ambient.check_code_ref_drift

    def check(att, **kwargs):
        checks.append(att.uri)
        return original(att, **kwargs)

    monkeypatch.setattr(ambient, "check_code_ref_drift", check)
    session = _home(client, directory)["bots"][0]["home_session_id"]
    run = _launch(client, session)
    assert checks == ["src/boot.py"]
    (hit,) = run["memory_hits"]
    assert hit["node_id"] == "Boot" and hit["version"] == 1
    assert hit["drifted"] and hit["drifted_files"] == ["src/boot.py"]
    home = _home(client, directory)
    assert home["pending_decision_count"] == 0 and home["timeline"][0]["memory_hits"] == [hit]
    mcp = MemCanvasMCPServer(ws, actor_id="human", workspace_dir=directory)
    overview = mcp.call_tool("memcanvas_overview", {"canvas_id": "p3"})
    assert {n["title"] for n in overview["nodes"]} == {"Boot", "Other"}
    compiled = mcp.call_tool("memcanvas_compile", {"canvas_id": "p3", "query": "Boot"})
    assert not any(
        f.get("node_id") in {"pending", "rejected", "dangling", "superseded"}
        for f in overview["lint"]["findings"]
    )
    assert not overview["edges"] and "hidden rationale" not in compiled["text"]
    inspected = mcp.call_tool(
        "memcanvas_compile",
        {
            "canvas_id": "p3",
            "query": "pending",
            "inspect_node_ref": "p3@v1:pending",
        },
    )
    assert "inspected_node" not in inspected
    for name in ("pending", "rejected", "dangling", "superseded"):
        assert f"Boot {name}" not in compiled["text"]
        assert not ws.store.search_working_nodes(name, ["p3"])


def _verify(client):
    task = client.post(
        BASE + "/tasks",
        json={
            "goal": "Boot",
            "items": [
                {
                    "item_key": "boot",
                    "executor": "codex",

                    "model": "m1",
                    "prompt": "Review boot",
                }
            ],
        },
    ).json()
    url = "/api/tasks/" + task["task"]["id"]
    generate = url + "/memory-candidates/generate"
    request = {"items": [{"title": "Boot", "content": "Boot must load lazily"}]}
    assert client.post(generate, json=request).status_code == 409
    client.post(
        url + "/confirm",
        json={
            "confirmation_key": "verify",
            "draft_revision": task["draft"]["revision"],
            "plan_digest": task["plan_digest"],
        },
    ).raise_for_status()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        item = client.get(url + "/snapshot").json()["items"][0]
        if item["status"] == "awaiting_verification":
            break
        time.sleep(0.04)
    assert client.post(generate, json=request).status_code == 409
    client.post(f"{url}/items/{item['id']}/verify", json={"expected_attempt": 1}).raise_for_status()
    return generate


def test_review_atomic_snapshot_and_new_session(project):
    client, ws, _, directory = project
    generate = _verify(client)
    (receipt,) = _home(client, directory)["tasks"][0]["attempts"][0]["memory_candidates"]
    assert receipt["content"] == "Boot must use lazy loading." and receipt["source_commit_sha"]
    assert receipt["status"] == "pending" and not ws.store.list_working_nodes("p3")
    assert not _launch(client)["memory_hits"]
    assert client.post(generate, json={}).json() == []
    (rejected,) = client.post(
        generate,
        json={"items": [{"title": "Boot alternative", "content": "Boot must load eagerly."}]},
    ).json()

    def review(c, decision):
        return client.post(
            BASE + "/memory-candidates/" + c["id"] + "/review",
            json={"decision": decision, "expected_rev": 0},
        )

    assert review(rejected, "reject").is_success
    assert review(rejected, "accept").status_code == 409
    result = review(receipt, "accept").json()
    (node,) = ws.store.get_snapshot("p3", result["snapshot_version"]).nodes
    assert node.id == result["node"]["id"] and node.content == receipt["content"]
    (hit,) = _launch(client)["memory_hits"]
    assert hit["node_id"] == node.id and hit["version"] == 1
    with MemCanvasWorkspace(ws.store.db_path) as other:
        mcp = MemCanvasMCPServer(other, actor_id="human", workspace_dir=directory)
        text = mcp.call_tool("memcanvas_compile", {"canvas_id": "p3", "query": "Boot"})["text"]
        assert receipt["content"] in text and "eagerly" not in text


def test_structured_only(project):
    client, ws, _, _ = project
    generate = _verify(client)
    for bad in (
        {"content": "User: hi Assistant: secret"},
        {"content": "line\ntool: raw"},
        {"content": "x" * 241},
        {"content": "All tests passed."},
        {"content": "A rule. Another rule."},
        {"kind": "evidence"},
        {"title": "[INFO] stdout: tool log"},
        {"test_summary": "pytest passed\nstdout: dump"},
        {"attempt_id": "foreign"},
        {"source_commit_sha": "deadbeef"},
    ):
        response = client.post(
            generate, json={"items": [{"title": "Boot", "content": "Boot must load lazily", **bad}]}
        )
        assert response.status_code in (409, 422), bad
    assert len(ws.coordination.rows("SELECT * FROM memory_candidates")) == 1


def test_missing_evidence(tmp_path, monkeypatch):
    app = create_app(tmp_path)
    ScriptedDialect(monkeypatch, app, "User: hello\nAssistant: Boot must use lazy loading")
    with TestClient(app) as client:
        ws = app.state.memcanvas.workspace
        ws.canvas.create_canvas("human", "Boot", canvas_id="p3")
        generate = _verify(client)
        assert (
            client.post(
                generate, json={"items": [{"title": "Boot", "content": "Boot must load lazily"}]}
            ).status_code
            == 409
        )
        assert client.get(BASE + "/memory-candidates").json() == []


def test_bound_modules_and_quiet_draft_receipt(project):
    client, ws, _, directory = project
    ws.canvas.upsert_node(
        "human", "p3", expected_rev=0, kind="module", node_id="parser", title="Parser"
    )
    ws.canvas.upsert_node(
        "human",
        "p3",
        expected_rev=1,
        kind="decision",
        node_id="rule",
        title="Reject empty input",
        metadata={"applicable_modules": ["parser"]},
    )
    home = _home(client, directory)
    sid = home["bots"][0]["home_session_id"]
    ws.runs.update_session(sid, bound_node_ids=["parser"])
    assert {h["node_id"] for h in _launch(client, sid)["memory_hits"]} == {"parser", "rule"}
    client.post(
        BASE + "/tasks", json={"goal": "Review", "references": [{"kind": "node", "ref": "parser"}]}
    ).raise_for_status()
    home = _home(client, directory)
    (event,) = [e for e in home["timeline"] if e["message_type"] == "memory_context"]
    assert {h["node_id"] for h in event["memory_hits"]} == {"parser", "rule"}
    assert home["pending_decision_count"] == 0


def test_snapshot_failure_rolls_back_review(project, monkeypatch):
    client, ws, _, _ = project
    _verify(client)
    (candidate,) = client.get(BASE + "/memory-candidates").json()
    commit = ws.canvas.commit_snapshot

    def fail_after_snapshot(*args, **kwargs):
        commit(*args, **kwargs)
        raise RuntimeError("snapshot failure")

    monkeypatch.setattr(ws.canvas, "commit_snapshot", fail_after_snapshot)
    with pytest.raises(RuntimeError, match="snapshot failure"):
        client.post(
            BASE + "/memory-candidates/" + candidate["id"] + "/review",
            json={"decision": "accept", "expected_rev": 0},
        )
    assert not ws.store.list_working_nodes("p3")
    assert ws.store.get_canvas("p3").latest_version == 0
    assert ws.coordination.get("memory_candidates", candidate["id"])["status"] == "pending"
