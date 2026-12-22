"""Fork and rewind without resuming a divergent native CLI thread."""

from fastapi import APIRouter, HTTPException

from memcanvas_server.contracts.sessions import (
    AgentSession,
    ForkRequest,
    RewindRequest,
    RewindResult,
)
from memcanvas_server.runtime.session_history import fork, owning_bot, rewind

from .common import _ensure_canvas_role


def router(state, lock):
    api = APIRouter(prefix="/api/agent/sessions/{session_id}")

    async def mutate(sid, req):
        async with lock:
            ws = state.workspace
            with ws.store.transaction() as conn:
                source = ws.runs.get_session(sid)
                _ensure_canvas_role(ws, "human", source.canvas_id, "write")
                bot = owning_bot(conn, sid)
                if isinstance(req, ForkRequest):
                    result = fork(ws, conn, source, req.run_id, bot)
                    sid = result["id"]
                else:
                    if state.run_manager.active_for_session(sid):
                        raise HTTPException(409, "Finish the active turn before rewinding.")
                    result = rewind(ws, conn, sid, req.run_id)
            payload = {"session_id": sid}
            if isinstance(req, RewindRequest):
                state.run_manager.turn_queue.pause(sid)
                payload["rewound_run_ids"] = result["rewound_run_ids"]
            state.hub.publish_raw(
                dict(event_type="session.updated", canvas_id=source.canvas_id, payload=payload)
            )
            if bot:
                state.hub.publish_raw(
                    dict(event_type="bot.updated", canvas_id=source.canvas_id, entity_id=bot)
                )
            return result

    @api.post("/fork", response_model=None, responses={200: {"model": AgentSession}})
    async def fork_session(session_id: str, req: ForkRequest):
        return await mutate(session_id, req)

    @api.post("/rewind")
    async def rewind_session(session_id: str, req: RewindRequest) -> RewindResult:
        return await mutate(session_id, req)

    return api
