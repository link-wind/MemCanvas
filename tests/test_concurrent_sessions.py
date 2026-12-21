import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient
from memcanvas.storage.run_repo import AgentRunRecord, ExecutionCheckout
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_server.app import create_app


def test_session_migration_and_metadata(tmp_path: Path) -> None:
    path = tmp_path / "workspace.db"
    with MemCanvasWorkspace(path) as ws:
        ws.runs.create_session("old", "canvas")
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE execution_checkouts")
    conn.execute("DROP INDEX idx_run_session_key")
    conn.execute("ALTER TABLE agent_runs DROP COLUMN idempotency_key")
    conn.execute("ALTER TABLE agent_sessions DROP COLUMN bound_node_ids_json")
    conn.close()
    with MemCanvasWorkspace(path) as ws:
        assert ws.runs.list_checkouts(repo_root="repo") == []
        assert ws.runs.get_session("old").bound_node_ids == []
        ws.runs.update_session(
            "old",
            executor="codex",
            model="m",
            bound_node_ids=["n"],
            archived=True,
            external_session={"codex": "ext"},
        )
        ws.runs.create_run(
            AgentRunRecord(
                id="r",
                canvas_id="canvas",
                session_id="old",
                actor_id="human",
                model="m",
                prompt="test",
                created_at="today",
                idempotency_key="k",
                owner_instance_id="owner",
            )
        )
        ws.runs.update_run(
            "r", status="completed", artifacts={"test": True}, proposal_id="p", checkout_id="c"
        )
    with MemCanvasWorkspace(path) as ws:
        assert not ws.runs.list_sessions("canvas")
        (session,) = ws.runs.list_sessions("canvas", include_archived=True)
        assert session.bound_node_ids == ["n"] and session.external_session == {"codex": "ext"}
        run = ws.runs.find_idempotent_run("old", "k")
        assert run and run.artifacts == {"test": True} and run.owner_instance_id == "owner"
        assert (run.proposal_id, run.checkout_id) == ("p", "c")


def test_embedding_outside_write_lock_and_deletion_guards(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    with TestClient(app) as client:
        ws = app.state.memcanvas.workspace
        cid = ws.canvas.create_canvas("human", "test").id
        ws.canvas.create_canvas("human", "other")
        ws.canvas.upsert_node("human", cid, expected_rev=0, kind="module", title="Existing")
        locks = []

        class Probe:
            def embed(self, texts, **kwargs):
                locks.append(ws.store._conn.in_transaction)
                return [(1.0,)] * len(texts)

        ws.consolidation.propose_memory(
            "human", cid, [{"kind": "module", "title": "New"}], embedder=Probe()
        )
        assert locks == [False, False]
        ws.runs.create_session("session", cid)
        ws.runs.create_run(
            AgentRunRecord(
                id="r",
                session_id="session",
                canvas_id=cid,
                actor_id="human",
                model="m",
                prompt="test",
                created_at="today",
            )
        )
        assert client.delete(f"/api/canvases/{cid}").status_code == 409
        ws.runs.update_run("r", status="completed")
        checkout = ExecutionCheckout(
            id="c", canvas_id=cid, session_id="session", run_id="r", repo_root="repo",
            worktree_path="worktree", branch_name="branch", base_sha="abc",
            target_branch="main", created_at="today", updated_at="today",
        )
        ws.runs.create_checkout(checkout)
        assert ws.runs.get_run("r").checkout_id == "c"
        assert ws.runs.list_checkouts(repo_root="repo", canvas_id=cid) == [checkout]
        assert not ws.runs.list_checkouts(repo_root="other")
        assert not ws.runs.list_checkouts(repo_root="repo", canvas_id="other")
        assert client.delete(f"/api/canvases/{cid}").status_code == 409
        ws.runs.update_checkout_status(checkout, "merged")
        assert client.delete(f"/api/canvases/{cid}").status_code == 409
        ws.runs.update_checkout_status(ws.runs.get_checkout("c", repo_root="repo"), "discarded")
        assert client.delete(f"/api/canvases/{cid}").status_code == 200


def test_sessions_and_inbox_reconnect(tmp_path: Path, monkeypatch) -> None:
    import json

    from scripted_dialect import ScriptedDialect, gate
    from test_m2_coordination import _wait_until
    app = create_app(tmp_path)
    with TestClient(app) as client:
        state = app.state.memcanvas
        launched = ScriptedDialect(monkeypatch, app, lambda text: text, interact=gate).launched
        cid = state.workspace.canvas.create_canvas("human", "test").id
        other = state.workspace.canvas.create_canvas("human", "other").id
        base = f"/api/canvases/{cid}"
        sessions = [
            client.post(base + "/sessions", json={"title": name, "model": "mock"}).json()["id"]
            for name in ("a", "b")
        ]
        assert len(client.get(base + "/sessions").json()) == 2
        for kind in ("coding",):
            for canvas, session in ((other, sessions[0]), (cid, "missing")):
                for endpoint in ("runs", "stream"):
                    response = client.post(
                        f"/api/canvases/{canvas}/{kind}/{endpoint}",
                        json={"prompt": "bad", "session_id": session},
                    )
                    assert response.status_code == 404
        payloads = [
            {"prompt": prompt, "permission_mode":"read-only", "session_id": sid, "idempotency_key": "retry"}
            for prompt, sid in zip(("approve", "ask"), sessions, strict=True)
        ]
        url = base + "/coding/runs"
        a, b = [client.post(url, json=payload).json()["run_id"] for payload in payloads]
        assert a != b
        assert client.post(url, json=payloads[0]).json()["run_id"] == a
        assert client.post(url, json={**payloads[0], "idempotency_key": "new"}).status_code == 409
        assert client.delete(base).status_code == 409
        inbox = "/api/agent/inbox"
        _wait_until(lambda: len(client.get(inbox).json()) == 2)
        assert {(i["run_id"], i["kind"], i["session_id"]) for i in client.get(inbox).json()} == {
            (a, "approval", sessions[0]),
            (b, "question", sessions[1]),
        }
        ra, rb = [f"/api/agent/runs/{r}" for r in (a, b)]
        assert client.get(rb).json()["pending_questions"][0]["question_id"] == "same"
        assert client.get(ra).json()["pending_approvals"][0]["approval_id"] == "same"
        assert client.post(
            ra + "/approve", json={"approval_id": "same", "approved": True}
        ).is_success
        assert [i["run_id"] for i in client.get(inbox).json()] == [b]
        assert client.post(rb + "/answer", json={"question_id": "same", "skipped": True}).is_success
        assert client.get(inbox).json() == []
        for path in (ra, rb):

            def replay(cursor, path=path):
                data = client.get(path + f"/events?after_seq={cursor}").text
                return [
                    json.loads(line[6:]) for line in data.splitlines() if line.startswith("data: ")
                ]

            events = replay(0)
            assert [ev["seq"] for ev in events] == list(range(1, len(events)+1))
            assert events[-1]["event_type"] == "run.completed"
            assert replay(1) == events[1:]
            assert replay(len(events)) == []
        assert client.post(url, json=payloads[0]).json()["status"] == "completed"
        assert launched == [a, b]
        (row,) = client.get(base + "/agent/runs", params={"session_id": sessions[0]}).json()
        assert row["model"] == "mock" and row["final_answer"] == "approve"
        session_path = "/api/agent/sessions/" + sessions[0]
        assert client.patch(session_path, json={"archived": True}).json()["archived"]
        assert client.get(session_path).json()["turn_count"] == 1
        assert len(client.get(base + "/sessions").json()) == 1
        assert len(client.get(base + "/sessions?include_archived=true").json()) == 2


def test_recovery_respects_other_live_sidecars(tmp_path: Path) -> None:
    from memcanvas_server.state import ServerState

    first = ServerState(tmp_path)
    try:
        first.workspace.runs.create_run(
            AgentRunRecord(
                id="run",
                canvas_id="c",
                actor_id="human",
                model="m",
                prompt="test",
                created_at="today",
                owner_instance_id=first.instance_id,
                artifacts={"kept": True},
            )
        )
        second = ServerState(tmp_path)
        try:
            assert second.workspace.runs.get_run("run").status == "running"
        finally:
            second.close()
    finally:
        first.close()
    restarted = ServerState(tmp_path)
    try:
        run = restarted.workspace.runs.get_run("run")
        assert run.status == "interrupted" and run.artifacts == {"kept": True}
    finally:
        restarted.close()


def test_active_replay_and_bounded_buffer(tmp_path: Path) -> None:
    import asyncio

    from memcanvas.runtime import AgentEvent
    from memcanvas_server.run_manager import ActiveRun
    from memcanvas_server.state import ServerState

    state = ServerState(tmp_path)
    manager = state.run_manager
    active = ActiveRun(run_id="r", canvas_id="c", session_id="s", max_events=4)
    manager._active["r"] = active

    def emit(kind):
        manager._dispatch(active, AgentEvent(run_id="r", event_type=kind))

    async def reconnect():
        emit("run.started")
        first = manager.subscribe_sse("r")
        assert (await anext(first))[0] == 1
        await first.aclose()
        assert not active.subscribers and not active.cancel_event.is_set()
        emit("tool.called")
        again = manager.subscribe_sse("r", after_seq=1)
        assert (await anext(again))[0] == 2
        # New events arrive while replay is suspended on its last yield.
        for _ in range(8):
            emit("llm.delta")
        emit("run.completed")
        manager._finish(active)
        assert len(active.event_log) == 4
        assert [seq for seq, _ in active.event_log] == [1, 2, 10, 11]
        assert [entry[0] async for entry in again] == [10, 11]
        assert not active.subscribers

    try:
        asyncio.run(reconnect())
    finally:
        state.close()


def test_repository_deletion_protects_live_history_and_partial_updates(tmp_path: Path) -> None:
    import pytest
    from memcanvas.domain.errors import RunConflictError

    with MemCanvasWorkspace(tmp_path / "workspace.db") as ws:
        cid = ws.canvas.create_canvas("human", "test").id
        repo = ws.runs
        repo.create_session("s", cid)
        repo.register_run(
            AgentRunRecord(
                id="r",
                session_id="s",
                canvas_id=cid,
                actor_id="human",
                model="m",
                prompt="test",
                created_at="today",
            )
        )
        with pytest.raises(RunConflictError):
            repo.delete_run("r")
        with pytest.raises(RunConflictError):
            repo.delete_session("s")
        assert repo.update_run("r", artifacts={"ok": True}).finished_at is None
        terminal = repo.update_run("r", status="completed", final_answer="yes")
        patched = repo.update_run("r", proposal_id="p")
        assert patched.final_answer == "yes" and patched.artifacts == {"ok": True}
        assert patched.finished_at == terminal.finished_at
        repo.delete_run("r")
        assert not repo.list_runs(session_id="s")
        assert repo.get_session("s").turn_count == 0
        repo.delete_session("s")
        assert not repo.list_sessions(cid, include_archived=True)
