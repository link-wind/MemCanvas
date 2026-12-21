"""R3 delivery, reconnect and snapshot contracts."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from memcanvas_server.app import create_app
from memcanvas_server.contracts.bots import BotView
from memcanvas_server.contracts.tasks import TaskSnapshot
from memcanvas_server.runtime.event_bus import RevisionClock, WebSocketEventHub
from pydantic import TypeAdapter


def publish(hub, index):
    return hub.publish_raw(
        {
            "event_type": "task.updated",
            "canvas_id": "c",
            "payload": {"task_id": str(index)},
        }
    )


def test_clock_and_bounded_replay():
    clock = RevisionClock()
    assert [clock.next() for _ in range(3)] == [1, 2, 3]
    hub = WebSocketEventHub(capacity=2)
    start = hub.current_rev
    first, second, third = [publish(hub, i) for i in range(3)]
    assert [first.rev, second.rev, third.rev] == list(range(start + 1, start + 4))
    assert hub.replay(first.rev) == [second, third]
    assert hub.replay(third.rev) == []
    for cursor in (start, third.rev + 1):
        (reset,) = hub.replay(cursor)
        assert reset.event_type == "sync.reset"
        assert reset.rev == third.rev
    hub.publish_raw({"event_type": "workspace.switched"})
    assert hub.replay(third.rev)[0].event_type == "sync.reset"


def test_concurrent_publishers_ordered_fanout():
    class Socket:
        def __init__(self):
            self.received = []
            self.finished = asyncio.Event()

        async def accept(self):
            pass

        async def send_text(self, data):
            await asyncio.sleep(0)
            self.received.append(json.loads(data)["rev"])
            if len(self.received) == 101:
                self.finished.set()

    async def exercise():
        hub = WebSocketEventHub()
        a, b = Socket(), Socket()
        start = hub.current_rev
        publish(hub, 0)
        for socket in (a, b):
            await hub.connect(socket, since_rev=start)
        with ThreadPoolExecutor(max_workers=8) as executor:
            await asyncio.gather(
                *(
                    asyncio.get_running_loop().run_in_executor(executor, publish, hub, i)
                    for i in range(100)
                )
            )
        for socket in (a, b):
            await asyncio.wait_for(socket.finished.wait(), timeout=5)
            hub.disconnect(socket)
        assert a.received == b.received == list(range(start + 1, start + 102))
        assert not hub.has_clients

    asyncio.run(exercise())


def test_ws_replay_and_revisioned_http(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as client:
        state = app.state.memcanvas
        state.workspace.canvas.create_canvas("human", "Test", canvas_id="c")
        view = client.post(
            "/api/canvases/c/bot-home", json={"workspace_dir": str(tmp_path.resolve())}
        ).json()
        cursor = TypeAdapter(BotView).validate_python(view)["state_rev"]
        for i in range(3):
            publish(state.hub, i)
        with client.websocket_connect(f"/ws/events?since_rev={cursor}") as ws:
            for i in range(3):
                event = ws.receive_json()
                assert event["rev"] == cursor + i + 1
                assert event["canvas_id"] == "c"
                assert event["scope"] == "task"
                assert event["entity_id"] == event["payload"]["task_id"] == str(i)
            publish(state.hub, 4)
            assert ws.receive_json()["rev"] == cursor + 4
        with client.websocket_connect(f"/ws/events?since_rev={cursor + 999}") as ws:
            assert ws.receive_json()["event_type"] == "sync.reset"
            publish(state.hub, 5)
            assert ws.receive_json()["event_type"] == "task.updated"
        task = client.post("/api/canvases/c/tasks", json={"goal": "test", "bot_id": view["bot_id"]})
        assert task.is_success, task.text
        tid = task.json()["task"]["id"]
        snap = client.get(f"/api/tasks/{tid}/snapshot").json()
        validated = TypeAdapter(TaskSnapshot).validate_python(snap)
        assert validated["state_rev"] == state.hub.current_rev > cursor
