"""Production admission, workspace recovery, and WebSocket event regressions."""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient
from memcanvas.domain.models import EventRecord
from memcanvas.storage.run_repo import AgentRunRecord
from memcanvas.storage.sqlite_store import SQLiteStore
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_mcp import MemCanvasMCPServer
from memcanvas_server import create_app, main
from memcanvas_server.coding import runner
from memcanvas_server.file_lock import lock_exclusive
from memcanvas_server.state import ServerState
from starlette.testclient import WebSocketTestSession


def test_sidecar_process_liveness() -> None:
    assert main._is_process_alive(os.getpid()) is True
    assert main._is_process_alive(999_999_999) is False


def test_windows_pid_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    kernel = Mock()
    monkeypatch.setattr(ctypes, "windll", Mock(kernel32=kernel), raising=False)
    monkeypatch.setattr(main, "os", Mock())
    main.os.name = "nt"
    handle = 2**33
    kernel.OpenProcess.side_effect = [0, handle, handle, 0, 0, 0]
    kernel.GetLastError.side_effect = [87, 5, 87, 87]

    def active(process, code):
        assert process == handle
        ctypes.cast(code, ctypes.POINTER(ctypes.c_ulong))[0] = 259
        return True

    kernel.GetExitCodeProcess.side_effect = active
    assert main._is_process_alive(101) is True  # Fallback query succeeded.
    kernel.CloseHandle.assert_called_once_with(handle)
    kernel.GetExitCodeProcess.side_effect = None
    kernel.GetExitCodeProcess.return_value = False
    assert main._is_process_alive(102) is False
    assert kernel.CloseHandle.call_count == 2
    assert main._is_process_alive(103) is True  # Access denied.
    assert main._is_process_alive(104) is False
    main.os.kill.assert_not_called()


def test_exclusive_lock_released_on_close(tmp_path: Path) -> None:
    path = tmp_path / "workspace.lock"
    with path.open("a+b") as second:
        with path.open("a+b") as first:
            lock_exclusive(first)
            with pytest.raises(BlockingIOError):
                lock_exclusive(second, blocking=False)
        lock_exclusive(second, blocking=False)


def test_windows_coding_process_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    kill_tree = Mock()
    monkeypatch.setattr(runner, "_kill_windows_tree", kill_tree)
    monkeypatch.setattr(runner, "os", Mock())
    runner.os.name = "nt"
    process = Mock(pid=123, returncode=None, wait=AsyncMock())
    asyncio.run(runner._terminate_group(process))
    kill_tree.assert_called_once_with(123)
    process.kill.assert_called_once()
    process.wait.assert_awaited_once()


def test_workspace_open_enforces_resolved_root(tmp_path: Path) -> None:
    root = tmp_path / "allowed"
    initial = root / "initial"
    outside = tmp_path / "allowed-other"
    app = create_app(initial, workspaces_root=root)
    with MemCanvasMCPServer.from_workspace_dir(outside).workspace, TestClient(app) as client:
        alias = root / "escaped"
        alias.symlink_to(outside, target_is_directory=True)
        for rejected in (outside, alias, tmp_path.anchor):
            response = client.post("/api/workspace/open", json={"workspace_dir": str(rejected)})
            assert response.status_code == 403
            assert response.json()["code"] == "PERMISSION_DENIED"
            if rejected != tmp_path.anchor:
                assert "workspaces_root" in response.json()["message"]

        inside = root / "nested" / "workspace"
        response = client.post("/api/workspace/open", json={"workspace_dir": str(inside)})
        assert response.status_code == 200
        info = response.json()
        assert info["workspaces_root"] == str(root.resolve())
        assert {item["workspace_dir"] for item in info["known_workspaces"]} == {
            str(initial.resolve()),
            str(inside.resolve()),
        }


def test_workspaces_root_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    initial = tmp_path / "initial"
    configured = tmp_path / "env-root"
    explicit = tmp_path / "explicit-root"
    monkeypatch.setenv("MEMCANVAS_WORKSPACES_ROOT", str(configured))
    for root, expected in ((None, configured), (explicit, explicit)):
        with TestClient(create_app(initial, workspaces_root=root)) as client:
            assert client.get("/api/workspace").json()["workspaces_root"] == str(expected.resolve())

    monkeypatch.setenv("MEMCANVAS_WORKSPACES_ROOT", "")
    with TestClient(create_app(initial)) as client:
        sibling = tmp_path / "sibling"
        response = client.post("/api/workspace/open", json={"workspace_dir": str(sibling)})
        assert response.status_code == 200
        assert response.json()["workspaces_root"] == str(tmp_path.resolve())


def test_allow_any_workspace_still_rejects_filesystem_root(tmp_path: Path) -> None:
    root = tmp_path / "allowed"
    outside = tmp_path / "outside"
    app = create_app(root / "initial", workspaces_root=root, allow_any_workspace=True)
    with TestClient(app) as client:
        response = client.post("/api/workspace/open", json={"workspace_dir": str(outside)})
        assert response.status_code == 200
        info = response.json()
        assert info["workspaces_root"] == str(root.resolve())
        known = {item["workspace_dir"] for item in info["known_workspaces"]}
        assert str(outside.resolve()) in known
        response = client.post("/api/workspace/open", json={"workspace_dir": tmp_path.anchor})
        assert response.status_code == 403


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
def test_loopback_does_not_require_auth(host: str) -> None:
    main.validate_server_security(host, None)


@pytest.mark.parametrize("host", ["0.0.0.0", "192.0.2.1", "::"])
def test_non_loopback_requires_auth_or_explicit_opt_out(host: str) -> None:
    with pytest.raises(ValueError, match="MEMCANVAS_AUTH_TOKEN"):
        main.validate_server_security(host, "")
    main.validate_server_security(host, "test-token")
    main.validate_server_security(host, None, allow_insecure_no_auth=True)


def test_cli_rejects_insecure_bind_before_opening_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = tmp_path / "untouched"
    argv = ["memcanvas-server", "--host", "0.0.0.0", "--workspace", str(workspace)]
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setenv("MEMCANVAS_AUTH_TOKEN", "")
    monkeypatch.setenv("MEMCANVAS_ALLOW_INSECURE_NO_AUTH", "0")
    with pytest.raises(SystemExit) as exc:
        main.main()
    assert exc.value.code == 2
    assert "MEMCANVAS_AUTH_TOKEN" in capsys.readouterr().err
    assert not workspace.exists()


@pytest.mark.parametrize(
    ("arguments", "environment", "allow_any", "root"),
    [
        (["--sidecar", "--seed-demo"], {}, True, None),
        (
            ["--host", "0.0.0.0"],
            {
                "MEMCANVAS_ALLOW_INSECURE_NO_AUTH": "TrUe",
                "MEMCANVAS_ALLOW_ANY_WORKSPACE": "YeS",
                "MEMCANVAS_SEED_DEMO": "ON",
                "MEMCANVAS_WORKSPACES_ROOT": "/data",
            },
            True,
            "/data",
        ),
        (
            ["--host", "0.0.0.0", "--allow-insecure-no-auth", "--dev", "--workspaces-root", "/cli"],
            {"MEMCANVAS_WORKSPACES_ROOT": "/env"},
            False,
            "/cli",
        ),
        (["--allow-any-workspace", "--seed-demo"], {}, True, None),
    ],
)
def test_cli_applies_workspace_and_demo_settings(
    arguments: list[str],
    environment: dict[str, str],
    allow_any: bool,
    root: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "MEMCANVAS_AUTH_TOKEN",
        "MEMCANVAS_ALLOW_INSECURE_NO_AUTH",
        "MEMCANVAS_ALLOW_ANY_WORKSPACE",
        "MEMCANVAS_SEED_DEMO",
        "MEMCANVAS_WORKSPACES_ROOT",
    ):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "argv", ["memcanvas-server", *arguments])
    monkeypatch.setattr(main, "_start_orphan_watchdog", Mock())
    create = Mock(side_effect=SystemExit(0))
    monkeypatch.setattr(main, "create_app", create)

    with pytest.raises(SystemExit) as exc:
        main.main()
    assert exc.value.code == 0
    assert create.call_args.kwargs["allow_any_workspace"] is allow_any
    assert create.call_args.kwargs["workspaces_root"] == root
    assert create.call_args.kwargs["auto_seed_demo"] is True


def _write_runs(directory: Path) -> list[AgentRunRecord]:
    timestamp = "2026-01-01T00:01:00+00:00"
    with MemCanvasWorkspace(directory / "memcanvas.db") as ws:
        canvas = ws.canvas.create_canvas("human", "Run recovery")
        return [
            ws.runs.create_run(
                AgentRunRecord(
                    id=status,
                    canvas_id=canvas.id,
                    actor_id="human",
                    model="mock",
                    prompt="Test prompt",
                    status=status,
                    terminated_reason="" if status == "running" else status,
                    created_at=timestamp,
                    finished_at=None if status == "running" else timestamp,
                )
            )
            for status in ("running", "completed", "failed", "cancelled")
        ]


def _assert_recovered(ws: MemCanvasWorkspace, records: list[AgentRunRecord]) -> None:
    for record in records:
        current = ws.runs.get_run(record.id)
        if record.status == "running":
            assert current.status == "interrupted"
            assert current.terminated_reason == "server_restarted"
            assert current.finished_at is not None
        else:
            assert current == record
    assert ws.runs.recover_orphaned_runs() == 0


def test_orphaned_runs_are_recovered_on_startup_and_switch(tmp_path: Path) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    first_records, second_records = _write_runs(first), _write_runs(second)
    app = create_app(first, workspaces_root=tmp_path)
    with TestClient(app) as client:
        _assert_recovered(app.state.memcanvas.workspace, first_records)
        with MemCanvasWorkspace(second / "memcanvas.db") as unopened:
            assert unopened.runs.get_run("running").status == "running"
        assert client.post("/api/workspace/open", json={"workspace_dir": str(second)}).is_success
        _assert_recovered(app.state.memcanvas.workspace, second_records)


def _mutate_from_mcp(
    server: MemCanvasMCPServer, canvas_id: str, *, node_id: str | None = None
) -> None:
    arguments: dict = {"canvas_id": canvas_id}
    if node_id is None:
        arguments["create_canvas_title"] = canvas_id
    else:
        arguments["upsert_nodes"] = [{"node_id": node_id, "kind": "module", "title": "MCP node"}]
    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": canvas_id,
            "method": "tools/call",
            "params": {
                "name": "memcanvas_mutate",
                "arguments": arguments,
            },
        }
    )
    assert response is not None and response["result"]["isError"] is False


def _receive_event(socket: WebSocketTestSession) -> dict:
    async def receive() -> dict:
        # TestClient's synchronous receive_json has no timeout.
        message = await asyncio.wait_for(socket._send_rx.receive(), timeout=2)
        return json.loads(message["text"])

    return socket.portal.call(receive)


def test_websocket_forwards_mcp_writes_and_deduplicates_rest(tmp_path: Path) -> None:
    directory = tmp_path / "canvas"
    app = create_app(directory, event_poll_interval=0.05)
    mcp = MemCanvasMCPServer.from_workspace_dir(directory)
    with TestClient(app) as client, mcp.workspace:
        _mutate_from_mcp(mcp, "before_connect")
        assert client.portal is not None
        client.portal.call(asyncio.sleep, 0.15)
        with client.websocket_connect("/ws/events") as socket:
            first = _receive_event(socket)
            assert first["event_type"] == "canvas.created"
            assert first["canvas_id"] == "before_connect"

            _mutate_from_mcp(mcp, "external")
            external = _receive_event(socket)
            assert external["event_type"] == "canvas.created"
            assert external["canvas_id"] == "external"

            _mutate_from_mcp(mcp, "external", node_id="mcp_node")
            updated = _receive_event(socket)
            assert updated["event_type"] == "canvas.node_upserted"
            assert updated["canvas_id"] == "external"
            assert updated["payload"]["node_id"] == "mcp_node"

            response = client.post("/api/canvases", json={"title": "Local canvas"})
            assert response.is_success
            local = _receive_event(socket)
            assert local["event_type"] == "canvas.created"
            assert local["canvas_id"] == response.json()["id"]

            # The next poll must forward the new event without replaying the local write.
            _mutate_from_mcp(mcp, "after_rest")
            following = _receive_event(socket)
            assert following["canvas_id"] == "after_rest"
            assert first["seq"] < external["seq"] < updated["seq"] < local["seq"] < following["seq"]
            socket.send_text("ping")
            assert _receive_event(socket) == {"event_type": "pong"}


def test_poll_wins_after_commit_before_local_callback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = ServerState(tmp_path / "canvas")
    received: list[EventRecord] = []
    monkeypatch.setattr(state.hub, "publish_sync", received.append)
    publish = state._publish_workspace_event

    def publish_after_poll(workspace: MemCanvasWorkspace, event: EventRecord) -> None:
        assert state.poll_external_events(limit=1) == [event]
        publish(workspace, event)

    monkeypatch.setattr(state, "_publish_workspace_event", publish_after_poll)
    try:
        event = state.workspace.store.append_event(EventRecord(event_type="test", actor_id="human"))
        assert received == [event]
        assert state.poll_external_events() == []
    finally:
        state.close()


def test_poll_fills_sequence_gaps_and_restarts_at_new_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    state = ServerState(first, workspaces_root=tmp_path)
    received: list[EventRecord] = []
    monkeypatch.setattr(state.hub, "publish_sync", received.append)
    try:
        old_workspace = state.workspace
        with MemCanvasWorkspace(first / "memcanvas.db") as writer:
            external = writer.store.append_event(EventRecord(event_type="external", actor_id="mcp"))
            local = old_workspace.store.append_event(
                EventRecord(event_type="local", actor_id="human")
            )
        assert received == []
        assert state.poll_external_events(limit=1) == [external]
        assert state.poll_external_events(limit=1) == [local]
        assert received == [external, local]

        with MemCanvasWorkspace(second / "memcanvas.db") as writer:
            writer.canvas.create_canvas("human", "Existing canvas")
            state.switch_workspace(second)
            assert state.poll_external_events() == []
            newest = writer.store.append_event(EventRecord(event_type="new", actor_id="mcp"))
            state._publish_workspace_event(
                old_workspace, EventRecord(seq=newest.seq, event_type="stale", actor_id="human")
            )
            assert state.poll_external_events() == [newest]
        assert received == [external, local, newest]
    finally:
        state.close()


def test_event_subscribers_only_see_committed_records() -> None:
    store = SQLiteStore()
    seen: list[EventRecord] = []
    store.subscribe_events(seen.append)
    try:
        assert store.latest_event_seq() == 0
        with pytest.raises(ValueError, match="roll back"), store.transaction():
            store.append_event(EventRecord(event_type="rolled_back", actor_id="human"))
            assert seen == []
            raise ValueError("roll back")
        assert seen == []
        assert store.latest_event_seq() == 0

        with store.transaction():
            first = store.append_event(EventRecord(event_type="first", actor_id="human"))
            second = store.append_event(EventRecord(event_type="second", actor_id="human"))
            assert seen == []
        assert seen == [first, second]
        assert store.latest_event_seq() == second.seq
        assert store.list_events(limit=1) == [first]
        assert store.list_events(since_seq=first.seq or 0, limit=1) == [second]
    finally:
        store.close()
