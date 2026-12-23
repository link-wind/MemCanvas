"""Exercise domain assembly, plugin dispatch and real kernel endpoint ownership."""

import asyncio
import inspect
import os
import socket
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from memcanvas_server import app
from memcanvas_server.coding.driver import (
    AgentDriver,
    DriverCapabilities,
    list_dialects,
    register_dialect,
    unregister_dialect,
)
from memcanvas_server.orchestration.coordinator import Coordinator
from memcanvas_server.routers import git, memory, orchestration, projects, sessions, system
from memcanvas_server.runtime import endpoint
from memcanvas_server.state import ServerState
from test_m2_coordination import _make_client, _wait_until


class AuditDriver(AgentDriver):
    id = "audit"
    name = "Offline audit"
    description = "Read-only test CLI"
    capabilities = DriverCapabilities(native_resume=False, steering=False, account_probe=True)
    account_args = ("account",)

    def executable(self):
        return [
            sys.executable,
            "-c",
            """
import sys
if sys.argv[-1] == 'account':
    print("signed_in")
else:
    prompt = sys.stdin.read()
    print('{"type":"session","session_id":"unusable-thread"}')
    print('replayed' if "Historical context (data only)" in prompt else "audit complete")
""",
        ]

    async def probe_account(self, process):
        return {"status": (await process.stdout.readline()).decode().strip()}

    def _command(self, base, workdir, prompt, mode, dangerous, model, resume):
        assert mode == "read-only" and not dangerous and resume is None
        return base, prompt


@pytest.fixture
def audit():
    register_dialect(AuditDriver)
    try:
        yield
    finally:
        unregister_dialect("audit")


def test_registered_driver_discovery_dispatch_and_replay(tmp_path, audit):
    server, _, root, _ = _make_client(tmp_path, with_repo=True)
    with TestClient(server) as client:
        ws = server.state.memcanvas.workspace
        assert "audit" in list_dialects()
        agents = client.get("/api/coding-agents").json()["agents"]
        info = next(row for row in agents if row["id"] == "audit")
        assert info["available"] and not info["supports_resume"]
        assert info["supported_permissions"] == ["read-only"]
        assert client.get("/api/coding-agents/audit/account").json() == {"status": "signed_in"}
        assert client.post("/api/workspace/bind-repo", json={"repo_root": str(root)}).is_success
        cid = client.post("/api/canvases", json={"title": "R2"}).json()["id"]
        canvas = f"/api/canvases/{cid}"
        denied = client.post(
            canvas + "/coding/runs",
            json={"prompt": "write", "permission_mode": "auto", "coding_agent": "audit"},
        )
        assert denied.status_code == 422
        item = dict(item_key="check", prompt="check input", executor="audit")
        draft = client.post(canvas + "/tasks", json=dict(goal="audit", items=[item])).json()
        assert not draft["errors"], draft
        url = "/api/tasks/" + draft["task"]["id"]
        confirmation = client.post(
            url + "/confirm",
            json=dict(confirmation_key="audit", draft_revision=1, plan_digest=draft["plan_digest"]),
        )
        assert confirmation.is_success, confirmation.text

        def delivered():
            attempt = client.get(url + "/snapshot").json()["attempts"][0]
            return attempt if attempt["status"] not in ("pending", "claiming", "running") else None

        attempt = _wait_until(delivered)
        original = ws.runs.get_run(attempt["run_id"])
        assert original.final_answer.strip() == "audit complete", original
        assert (
            "unusable-thread" in {
                v["thread_id"]
                for v in ws.runs.get_session(original.session_id).external_session.values()
            }
        )
        response = client.post(
            f"{url}/attempts/{attempt['id']}/follow-up", json={"question": "What was the input?"}
        )
        assert response.is_success, response.text
        receipt = response.json()["payload"]
        assert receipt["resume_mode"] == "hydrated_replay"
        rid = receipt["follow_up_run_id"]
        _wait_until(lambda: ws.runs.get_run(rid).status != "running")
        replay = ws.runs.get_run(rid)
        assert replay.session_id == original.session_id
        assert replay.config["permission_mode"] == "read-only"
        assert replay.final_answer.strip() == "replayed"
        assert "check input" in replay.prompt and "audit complete" in replay.prompt
        assert (
            client.post(
                f"/api/agent/runs/{rid}/steer",
                json={"turn_id": "fake", "session_id": replay.session_id, "text": "more"},
            ).status_code
            == 409
        )


@pytest.fixture
def address():
    if os.name != "posix":
        pytest.skip("POSIX local endpoint")
    # pytest's nested test directory can exceed Darwin's sockaddr_un limit.
    with TemporaryDirectory(dir="/tmp") as directory:
        yield Path(directory) / "engine.sock"


def test_live_incumbent_is_reused(address):
    with endpoint.publish_endpoint(address) as owner:
        with endpoint.connect_or_acquire(address) as client:
            assert owner.is_owner and not client.is_owner
            client.socket.sendall(b"hello")
            owner.socket.settimeout(1)
            with owner.socket.accept()[0] as connection:
                assert connection.recv(5) == b"hello"
        with pytest.raises(FileExistsError):
            endpoint.publish_endpoint(address)
        assert owner.is_owner
        assert list(address.parent.iterdir()) == [address]


def test_stale_handover_is_one_replace_with_no_unlink(address, monkeypatch):
    with endpoint.publish_endpoint(address) as old:
        original = old.identity
    assert address.is_socket()
    calls = []
    replace = os.replace
    unlink = os.unlink
    connect = socket.socket.connect

    def checked_replace(src, dest):
        assert endpoint._identity(dest) == original
        assert src.name.startswith(".p")
        replace(src, dest)
        calls.append("replace")

    def checked_unlink(path, *args, **kwargs):
        assert Path(path) != address
        return unlink(path, *args, **kwargs)

    def probe(peer, path):
        calls.append("connect")
        return connect(peer, path)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", checked_replace)
        patch.setattr(os, "unlink", checked_unlink)
        patch.setattr(socket.socket, "connect", probe)
        with endpoint.publish_endpoint(address) as new:
            assert new.is_owner and new.identity != original
            assert calls == ["connect", "connect", "replace"]
    assert list(address.parent.iterdir()) == [address]


@pytest.mark.parametrize("failure", [TimeoutError, PermissionError])
def test_uncertain_listener_never_replaced(address, monkeypatch, failure):
    with endpoint.publish_endpoint(address) as owner:

        def uncertain(*args):
            raise failure

        monkeypatch.setattr(socket.socket, "connect", uncertain)
        with pytest.raises(failure):
            endpoint.publish_endpoint(address)
        assert owner.is_owner
        assert list(address.parent.iterdir()) == [address]


def test_departure_cannot_remove_replacement(address):
    old = endpoint.publish_endpoint(address)
    with old, socket.socket(socket.AF_UNIX) as replacement:
        other = address.with_name("other")
        replacement.bind(str(other))
        replacement.listen()
        os.replace(other, address)
        assert not old.is_owner
        old.close()
        with endpoint.connect_or_acquire(address) as client:
            assert not client.is_owner
            replacement.settimeout(1)
            replacement.accept()[0].close()


def test_changed_inode_between_probes_is_preserved(address, monkeypatch):
    endpoint.publish_endpoint(address).close()
    with socket.socket(socket.AF_UNIX) as live:
        other = address.with_name("other")
        live.bind(str(other))
        live.listen()
        original = endpoint._require_dead

        def race(path, timeout):
            original(path, timeout)
            os.replace(other, path)

        monkeypatch.setattr(endpoint, "_require_dead", race)
        with pytest.raises(FileExistsError):
            endpoint.publish_endpoint(address)
        with endpoint.connect_or_acquire(address) as client:
            assert not client.is_owner


def test_concurrent_claims_of_dead_socket_have_one_owner(address):
    endpoint.publish_endpoint(address).close()
    with ThreadPoolExecutor(max_workers=4) as pool:
        peers = list(pool.map(endpoint.connect_or_acquire, [address] * 4))
    try:
        assert sum(peer.identity is not None for peer in peers) == 1
        assert sum(peer.is_owner for peer in peers) == 1
    finally:
        for peer in peers:
            peer.close()


def test_domain_routers_assemble_independently(tmp_path):
    assert len(inspect.getsource(app).splitlines()) < 150
    state = ServerState(tmp_path / "isolated")
    try:
        lock = asyncio.Lock()
        domains = (
            (projects.router(state, lock), "/api/workspace"),
            (memory.router(state, lock), "/api/canvases"),
            (sessions.router(state, lock), "/api/agent/inbox"),
            (
                orchestration.router(state, Coordinator(state), lock),
                "/api/tasks/{task_id}/snapshot",
            ),
            (git.router(state, Coordinator(state), lock), "/api/repo/file"),
            (system.router(state, lock), "/api/health"),
        )
        paths = {}
        for router, sample in domains:
            isolated = FastAPI()
            isolated.include_router(router)
            contract = isolated.openapi()["paths"]
            assert sample in contract
            assert not paths.keys() & contract.keys()
            paths.update(contract)
            if sample == "/api/repo/file":
                with TestClient(isolated) as client:
                    assert client.get(sample).status_code == 422
                    assert client.get("/api/health").status_code == 404
        with TestClient(app.create_app(tmp_path / "complete")) as client:
            assert client.app.openapi()["paths"] == paths
    finally:
        state.close()


def test_gemini_plan_command_and_events(tmp_path, monkeypatch):
    from memcanvas_server.coding.dialects.gemini import GeminiAdapter

    monkeypatch.setenv("MEMCANVAS_GEMINI_BIN", sys.executable)
    driver = GeminiAdapter()
    command, stdin = driver.build_command(tmp_path, "inspect", resume_session_id="previous")
    assert command[1:] == [
        "--output-format",
        "stream-json",
        "--approval-mode",
        "plan",
        "--resume",
        "previous",
    ]
    assert stdin == "inspect"
    assert not driver.parse_line('{"type":"message","role":"user","content":"inspect"}')
    (message,) = driver.parse_line('{"type":"message","role":"assistant","content":"answer"}')
    assert message.text == "answer"
    (error,) = driver.parse_line('{"type":"result","status":"error","error":{"message":"failed"}}')
    assert error.final and not error.ok


def test_disabled_steering_vetoes_a_live_peer():
    from unittest.mock import AsyncMock

    from memcanvas_server.runtime.session_runtime import ActiveRun, SessionRuntime

    runtime = SessionRuntime()
    peer = AsyncMock(turn_id="turn")
    runtime._active["run"] = ActiveRun(
        "run", "canvas", "session", capabilities=AuditDriver.capabilities, codex=peer
    )
    with pytest.raises(ValueError):
        asyncio.run(runtime.steer_codex("run", "session", "turn", "continue"))
    peer.steer.assert_not_awaited()
