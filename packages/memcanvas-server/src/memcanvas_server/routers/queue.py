"""Session-owned queue operations, scoped by the same middleware as run requests."""

from fastapi import APIRouter, HTTPException

from memcanvas_server.contracts.queue import QueueReorder
from memcanvas_server.runtime.turn_queue import (
    QueueCreate,
    QueueDelivery,
    QueuedTurnItem,
    QueuePatch,
    SendNow,
)

from .common import _ensure_canvas_role


def router(state, lock):
    api = APIRouter(prefix="/api/agent/sessions/{session_id}/queue")
    queue = state.run_manager.turn_queue

    def checked(sid, role="write"):
        session = state.workspace.runs.get_session(sid)
        _ensure_canvas_role(state.workspace, "human", session.canvas_id, role)
        return session

    @api.get("")
    async def queued_turns(session_id: str) -> list[QueuedTurnItem]:
        async with lock:
            checked(session_id, "read")
            return queue.items(session_id)

    @api.post("")
    async def enqueue_turn(session_id: str, req: QueueCreate) -> QueuedTurnItem:
        async with lock:
            return queue.enqueue(checked(session_id), req)

    @api.post("/reorder")
    async def reorder_queued_turns(session_id: str, req: QueueReorder) -> list[QueuedTurnItem]:
        async with lock:
            checked(session_id)
            return queue.reorder(session_id, req.item_ids)

    @api.patch("/{item_id}")
    async def edit_turn(session_id: str, item_id: str, req: QueuePatch) -> QueuedTurnItem:
        async with lock:
            checked(session_id)
            return queue.edit(session_id, item_id, req)

    @api.delete("/{item_id}")
    async def remove_turn(session_id: str, item_id: str) -> QueuedTurnItem:
        async with lock:
            checked(session_id)
            return queue.delete(session_id, item_id)

    @api.post("/{item_id}/send-now")
    async def send_turn_now(
        session_id: str, item_id: str, req: SendNow | None = None
    ) -> QueueDelivery:
        async with lock:
            checked(session_id)
        # No global workspace lock while waiting for the CLI to acknowledge input.
        try:
            return await queue.send_now(session_id, item_id, bool(req and req.steer))
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    return api
