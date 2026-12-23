"""Loop-local follow-ups. Admission is synchronous except for a live steer acknowledgement."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from memcanvas.domain.errors import NotFoundError, RunConflictError
from memcanvas.storage.project_repo import project_scope
from pydantic import BaseModel, Field, field_validator

from memcanvas_server.coding.attachments import ComposerAttachmentRef
from memcanvas_server.coding.driver import (
    CodingAgentId,
    CodingTransport,
    PermissionMode,
    list_dialects,
)
from memcanvas_server.coding.instances import ProviderInstanceId, Registry


class QueueOptions(BaseModel, extra="forbid"):
    reset_context: bool = False
    provider_instance_id: ProviderInstanceId | None = None
    coding_agent: CodingAgentId | None = None
    model: str | None = None
    reasoning_effort: str | None = None
    permission_mode: PermissionMode | None = None
    execution_location: Literal["direct", "worktree"] = "direct"
    transport: CodingTransport = "auto"
    focused_node_id: str | None = None
    attachments: list[ComposerAttachmentRef] = Field(default_factory=list)

    @field_validator("prompt", check_fields=False)
    @classmethod
    def nonempty(cls, value):
        if not value or not value.strip():
            raise ValueError("A non-empty prompt is required")
        return value


class QueueCreate(QueueOptions):
    prompt: str = Field(min_length=1)


class QueuePatch(QueueOptions):
    prompt: str | None = None


class QueuedTurnItem(QueueCreate):
    id: str
    session_id: str
    canvas_id: str
    project_id: str
    state: Literal["queued", "paused"]
    created_at: str
    updated_at: str


class SendNow(BaseModel, extra="forbid"):
    steer: bool = False


class QueueDelivery(BaseModel):
    run_id: str
    session_id: str
    steered: bool


class TurnQueue:
    def __init__(self, state, manager):
        self.state = state
        self.manager = manager
        self._queues: dict[str, list[QueuedTurnItem]] = {}
        self._sending: dict[str, str] = {}
        self._deferred: dict[str, str] = {}

    def clear(self):
        self._queues.clear()
        self._sending.clear()
        self._deferred.clear()

    def items(self, sid):
        return list(self._queues.get(sid, ()))

    def _publish(self, item):
        sid = item.session_id
        items = self._queues.get(sid)
        if not items:
            self._queues.pop(sid, None)
        self.state.hub.publish_raw(
            dict(
                event_type="session.queue.updated",
                project_id=item.project_id,
                canvas_id=item.canvas_id,
                payload=dict(
                    session_id=sid,
                    count=len(items or ()),
                    paused=bool(items and items[0].state == "paused"),
                ),
            )
        )

    def _find(self, sid, key):
        if sid in self._sending:
            raise RunConflictError("Waiting for a steer acknowledgement")
        for item in self._queues.get(sid, ()):
            if item.id == key:
                return item
        raise NotFoundError("Queued turn not found in this session")

    def enqueue(self, session, req):
        if session.archived:
            raise RunConflictError("Unarchive the session before queueing a turn")
        sid = session.id
        items = self._queues.get(sid, [])
        now = datetime.now(UTC).isoformat()
        values = req.model_dump(exclude_unset=True)
        agent = req.coding_agent or session.executor
        if agent not in list_dialects():
            agent = self.state.coding_preferences().preferred_coding_agent
        if values.get("permission_mode") is None:
            # A queued message must not implicitly upgrade a read-only run to a writer.
            values["permission_mode"] = "read-only"
        if agent == session.executor:
            values.setdefault("model", session.model or None)
            values.setdefault("reasoning_effort", session.reasoning_effort)
            values.setdefault("provider_instance_id", session.provider_instance_id)
        values["provider_instance_id"] = Registry(self.state).validate(
            agent, values.get("provider_instance_id")
        )
        values["coding_agent"] = agent
        item = QueuedTurnItem(
            **values,
            id=f"queue_{uuid4().hex}",
            session_id=sid,
            canvas_id=session.canvas_id,
            project_id=self.state.canvas_project(session.canvas_id),
            state=items[0].state if items else "queued",
            created_at=now,
            updated_at=now,
        )
        self._queues.setdefault(sid, []).append(item)
        self._publish(item)
        return item

    def reorder(self, sid: str, item_ids: list[str]) -> list[QueuedTurnItem]:
        if sid in self._sending:
            raise RunConflictError("Waiting for a steer acknowledgement")
        items = self.items(sid)
        by_id = {item.id: item for item in items}
        if not items or len(item_ids) != len(items) or set(item_ids) != by_id.keys():
            raise RunConflictError("Queue changed. Refresh before reordering.")
        update = {"state": items[0].state, "updated_at": datetime.now(UTC).isoformat()}
        self._queues[sid] = [by_id[key].model_copy(update=update) for key in item_ids]
        self._publish(self._queues[sid][0])
        return self.items(sid)

    def edit(self, sid, key, req):
        item = self._find(sid, key)
        values = req.model_dump(exclude_unset=True)
        if "permission_mode" in values and values["permission_mode"] is None:
            values["permission_mode"] = "read-only"
        if "coding_agent" in values and values["coding_agent"] != item.coding_agent:
            values.setdefault("model", None)
            values.setdefault("reasoning_effort", None)
            values.setdefault("transport", "auto")
            values.setdefault("provider_instance_id", None)
        if "provider_instance_id" in values:
            agent = values.get("coding_agent", item.coding_agent)
            values["provider_instance_id"] = Registry(self.state).validate(
                agent or self.state.workspace.runs.get_session(sid).executor,
                values["provider_instance_id"],
            )
        updated = item.model_copy(update={**values, "updated_at": datetime.now(UTC).isoformat()})
        items = self._queues[sid]
        items[items.index(item)] = updated
        self._publish(updated)
        return updated

    def delete(self, sid, key):
        item = self._find(sid, key)
        self._queues[sid].remove(item)
        self._publish(item)
        return item

    def pause(self, sid):
        if items := self._queues.get(sid):
            self._set_state(sid, "paused")
            self._publish(items[0])

    def _set_state(self, sid, state):
        for item in self._queues[sid]:
            if item.state != state:
                item.state = state
                item.updated_at = datetime.now(UTC).isoformat()

    def _launch(self, item):
        sid = item.session_id
        with project_scope(item.project_id):
            run_id = self.manager.start_coding_run(
                actor_id="human",
                session_id=sid,
                canvas_id=item.canvas_id,
                idempotency_key=item.id,
                inherit_session_options=False,
                **item.model_dump(include=set(QueueCreate.model_fields)),
            )
        # Remove only after successful admission, never on a validation or checkout error.
        self._queues[sid].remove(item)
        self._set_state(sid, "queued")
        self._publish(item)
        return QueueDelivery(run_id=run_id, session_id=sid, steered=False)

    async def send_now(self, sid, key, steer):
        item = self._find(sid, key)
        active = self.manager.active_for_session(sid)
        if not active:
            return self._launch(item)
        if item.reset_context:
            raise RunConflictError("Context reset requires a new turn.")
        if not steer:
            raise RunConflictError("Session busy. Keep this turn queued or request steer.")
        turn = active.turn
        self._sending[sid] = key
        delivered = False
        try:
            await self.manager.steer(active.run_id, sid, turn.turn_id if turn else "", item.prompt)
            if self._sending.get(sid) != key:
                raise RunConflictError("Workspace changed during steer")
            self._queues[sid].remove(item)
            self._publish(item)
            delivered = True
            return QueueDelivery(run_id=active.run_id, session_id=sid, steered=True)
        except (asyncio.CancelledError, ValueError) as exc:
            # A lost acknowledgement is ambiguous. Do not auto-replay a possible delivery.
            if isinstance(exc, asyncio.CancelledError) or isinstance(exc.__cause__, OSError):
                if self._sending.get(sid) == key:
                    self._deferred[sid] = "failed"
            raise
        finally:
            if self._sending.get(sid) == key:
                del self._sending[sid]
                if status := self._deferred.pop(sid, None):
                    self.finished(sid, status if delivered else "failed")

    def finished(self, sid, status):
        items = self._queues.get(sid)
        if not items:
            return
        if sid in self._sending:
            # The peer may close before the HTTP coroutine resumes after acknowledgement.
            self._deferred[sid] = status
            return
        head = items[0]
        if head.state == "paused":
            return
        if status == "completed":
            if self.manager.active_for_session(sid):
                return
            try:
                self._launch(head)
                return
            except Exception:
                logging.getLogger(__name__).exception("Queue admission failed for %s", sid)
        self.pause(sid)
