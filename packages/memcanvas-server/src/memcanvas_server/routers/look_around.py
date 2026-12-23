"""Canvas and project patrols share authorization, storage and concurrency guards."""

import asyncio
from threading import Lock

from fastapi import APIRouter, Depends, HTTPException

from memcanvas_server.coding import look_around as engine
from memcanvas_server.coding import look_around_cli as cli
from memcanvas_server.contracts.look_around import (
    BotSuggestionsResponse,
    LookAroundRequest,
    LookAroundResponse,
    SuggestionAction,
    SuggestionActionResponse,
)

_running = set()
_guard = Lock()


def router(state, *, project=False):
    def canvas(canvas_id: str):
        return canvas_id

    def default(project_id: str):
        return state.default_canvas(project_id)

    prefix = "/api/projects/{project_id}" if project else "/api/canvases/{canvas_id}"
    api = APIRouter(prefix=prefix + "/bots/{bot_id}")
    target = Depends(default if project else canvas)

    def publish(cid, bid):
        state.hub.publish_raw({"event_type": "bot.updated", "canvas_id": cid, "entity_id": bid})

    @api.get("/suggestions")
    def suggestions(bot_id: str, cid: str = target) -> BotSuggestionsResponse:
        with state.repo_workspace() as (ws, _):
            bot = engine.get_bot(ws, cid, bot_id, "read")
            rows = engine.history(ws.store._conn, cid, bot_id, only_open=True)
            with _guard:
                running = (state.workspace_dir, bot_id) in _running
            return dict(
                canvas_id=cid,
                bot_id=bot_id,
                suggestions=rows,
                running=running,
                last_patrol_at=bot["last_patrol_at"],
            )

    @api.post("/look-around")
    async def patrol(bot_id: str, req: LookAroundRequest, cid: str = target) -> LookAroundResponse:
        with state.repo_workspace() as (ws, directory):
            bot = engine.get_bot(ws, cid, bot_id, "write")
            key = state.workspace_dir, bot_id
            with _guard:
                if key in _running:
                    raise HTTPException(409, "Patrol already running")
                _running.add(key)
        try:

            def collect():
                with state.repo_workspace() as (current, path):
                    if current is not ws or path != directory:
                        raise HTTPException(409, "Workspace changed")
                    local = list(engine.sense(ws, directory, bot))
                    if req.mode == "quick":
                        return local, None
                    previous = engine.history(ws.store._conn, cid, bot_id)
                    return local, (
                        state.coding_preferences(),
                        cli.build_prompt(directory, bot, local, previous),
                    )

            local, inspection = await asyncio.to_thread(collect)
            extra = await cli.inspect(inspection[0], bot, inspection[1]) if inspection else []
            with state.repo_workspace() as (current, path):
                if current is not ws or path != directory:
                    raise HTTPException(409, "Workspace changed")
                with ws.store.transaction() as db:
                    engine.get_bot(ws, cid, bot_id, "write")
                    result, changed = engine.reconcile(db, cid, bot_id, local, extra)
                if changed:
                    publish(cid, bot_id)
                return result
        finally:
            with _guard:
                _running.discard(key)

    @api.post("/suggestions/{suggestion_id}/action")
    def respond(
        bot_id: str, suggestion_id: str, req: SuggestionAction, cid: str = target
    ) -> SuggestionActionResponse:
        with state.repo_workspace() as (ws, _):
            with ws.store.transaction() as db:
                engine.get_bot(ws, cid, bot_id, "write")
                result = engine.act(db, cid, bot_id, suggestion_id, req.action)
            publish(cid, bot_id)
            return result

    return api
