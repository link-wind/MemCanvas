"""Fork and rewind without resuming a divergent native CLI thread."""

import asyncio
from contextlib import ExitStack

from fastapi import APIRouter, HTTPException

from memcanvas_server.contracts.sessions import (
    AgentSession,
    ForkRequest,
    RewindPreview,
    RewindRequest,
    RewindResult,
)
from memcanvas_server.runtime.session_history import fork, owning_bot, rewind

from .common import _ensure_canvas_role


def router(state, lock):
    api = APIRouter(prefix="/api/agent/sessions/{session_id}")

    def apply(sid, req, preview):
        ws = state.workspace
        # Keep the repository lock and recovery context until SQLite has committed.
        with ExitStack() as disk, ws.store.transaction() as conn:
            source = ws.runs.get_session(sid)
            _ensure_canvas_role(ws, "human", source.canvas_id, "write")
            bot = owning_bot(conn, sid)
            if isinstance(req, ForkRequest):
                result = fork(ws, conn, source, req.run_id, bot)
            else:
                result = rewind(ws, conn, sid, req, state.project_dir, disk=disk, preview=preview)
        return source, bot, result

    def apply_in_repo(sid, req, preview):
        with state.repo_workspace():
            return apply(sid, req, preview)

    async def mutate(sid, req, *, preview=False):
        async with lock:
            if isinstance(req, RewindRequest) and state.run_manager.active_for_session(sid):
                raise HTTPException(409, "Finish the active turn before rewinding.")
            if preview or (isinstance(req, RewindRequest) and req.restore_files):
                source, bot, result = await asyncio.to_thread(apply_in_repo, sid, req, preview)
            else:
                source, bot, result = apply(sid, req, preview)
            if preview:
                return result
            if isinstance(req, ForkRequest):
                sid = result["id"]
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

    @api.get("/rewind-preview")
    async def preview_rewind(session_id: str, run_id: str) -> RewindPreview:
        return await mutate(session_id, RewindRequest(run_id=run_id), preview=True)

    @api.post("/rewind")
    async def rewind_session(session_id: str, req: RewindRequest) -> RewindResult:
        return await mutate(session_id, req)

    return api
