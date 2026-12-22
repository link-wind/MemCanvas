"""Workspace revision log. Producers may run on SQLite or worker threads."""

import asyncio
import secrets
import threading
from collections import deque
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from memcanvas.domain.models import EventRecord
from pydantic import BaseModel, ConfigDict


class RuntimeEvent(BaseModel):
    model_config = ConfigDict(extra="allow", frozen=True)

    rev: int
    project_id: str | None = None
    canvas_id: str | None
    scope: str
    entity_id: str
    event_type: str
    payload: dict[str, Any]
    seq: int | None = None
    actor_id: str | None = None


class RevisionClock:
    def __init__(self, initial: int = 0):
        self._value = initial
        self._lock = threading.Lock()

    @property
    def current(self) -> int:
        with self._lock:
            return self._value

    def next(self) -> int:
        with self._lock:
            self._value += 1
            return self._value


def _envelope(data: dict[str, Any], rev: int) -> RuntimeEvent:
    payload = data.get("payload") or {}
    kind = data["event_type"].split(".")[0]
    scope = {
        "agent": "session",
        "bot": "bot",
        "task": "task",
        "workspace": "workspace",
        "catalog": "workspace",
        "checkout": "git",
        "session": "session",
        "sync": "workspace",
    }.get(kind, "memory")
    keys = (
        "attempt_id",
        "session_id",
        "task_id",
        "run_id",
        "bot_id",
        "node_id",
        "edge_id",
        "candidate_id",
        "checkout_id",
        "agent_id",
        "id",
    )
    entity = next((payload[k] for k in keys if payload.get(k)), None)
    return RuntimeEvent.model_validate(
        {
            "canvas_id": None,
            "scope": scope,
            "entity_id": str(entity or data.get("canvas_id") or "workspace"),
            **data,
            "rev": rev,
            "payload": payload,
        }
    )


class WebSocketEventHub:
    """One workspace stream across canvases. Replays and live sends share one FIFO per socket."""

    def __init__(self, capacity: int = 512, project_for=None):
        self.project_for = project_for
        if capacity < 1:
            raise ValueError("capacity must be positive")
        self._lock = threading.RLock()
        self._history: deque[RuntimeEvent] = deque(maxlen=capacity)
        # Random epoch well inside Number.MAX_SAFE_INTEGER. An old cursor on
        # either side of the current replay window requires an authoritative read.
        self._clock = RevisionClock(secrets.randbits(52))
        self._clients: dict[WebSocket, asyncio.Queue[RuntimeEvent]] = {}
        self._writers: dict[WebSocket, asyncio.Task] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def current_rev(self) -> int:
        with self._lock:
            return self._clock.current

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    @property
    def has_clients(self) -> bool:
        with self._lock:
            return bool(self._clients)

    def replay(self, since_rev: int) -> list[RuntimeEvent]:
        with self._lock:
            current = self.current_rev
            if not current - len(self._history) <= since_rev <= current:
                return [_envelope({"event_type": "sync.reset"}, current)]
            return [e for e in self._history if e.rev > since_rev]

    def publish_sync(self, event: EventRecord) -> None:
        self.publish_raw(event.model_dump(mode="json"))

    def publish_raw(self, data: dict[str, Any]) -> RuntimeEvent:
        if self.project_for and "project_id" not in data:
            data = {**data, "project_id": self.project_for(data.get("canvas_id"))}
        with self._lock:
            if data["event_type"] == "workspace.switched":
                self._history.clear()
                # Invalidate even the cursor immediately preceding the switch.
                self._clock.next()
            event = _envelope(data, self._clock.next())
            self._history.append(event)
            if self._clients and self._loop and not self._loop.is_closed():
                self._loop.call_soon_threadsafe(self._deliver, tuple(self._clients.values()), event)
            return event

    @staticmethod
    def _deliver(queues: tuple[asyncio.Queue, ...], event: RuntimeEvent) -> None:
        for queue in queues:
            if queue.full():
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(_envelope({"event_type": "sync.reset"}, event.rev))
            else:
                queue.put_nowait(event)

    async def connect(
        self,
        ws: WebSocket,
        *,
        since_rev: int | None = None,
        replay_events: list[EventRecord] | None = None,
        since_seq: int | None = None,
    ) -> None:
        await ws.accept()
        durable = []
        for record in replay_events or ():
            raw = record.model_dump(mode="json")
            if self.project_for:
                raw["project_id"] = self.project_for(record.canvas_id)
            durable.append(raw)
        queue: asyncio.Queue[RuntimeEvent] = asyncio.Queue(
            maxsize=max(512, self._history.maxlen or 0)
        )
        with self._lock:
            self.bind_loop(asyncio.get_running_loop())
            if since_rev is not None:
                for event in self.replay(since_rev):
                    queue.put_nowait(event)
            elif replay_events:
                # Legacy clients order these durable records by SQLite seq.
                for raw in durable:
                    queue.put_nowait(_envelope(raw, self.current_rev))
            self._clients[ws] = queue
            self._writers[ws] = asyncio.create_task(self._write(ws, queue, since_seq))

    async def _write(
        self, ws: WebSocket, queue: asyncio.Queue[RuntimeEvent], since_seq: int | None
    ) -> None:
        try:
            while True:
                event = await queue.get()
                pid = getattr(ws, "query_params", {}).get("project_id")
                if pid and event.project_id and event.project_id != pid:
                    continue
                if since_seq is not None and event.seq is not None:
                    if event.seq <= since_seq:
                        continue
                    since_seq = event.seq
                await ws.send_text(event.model_dump_json(exclude_unset=True))
        except (RuntimeError, OSError, WebSocketDisconnect):
            self.disconnect(ws)

    def disconnect(self, ws: WebSocket) -> None:
        with self._lock:
            self._clients.pop(ws, None)
            writer = self._writers.pop(ws, None)
            if writer and writer is not asyncio.current_task():
                writer.cancel()
