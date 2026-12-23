from __future__ import annotations

import asyncio
import hmac
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from memcanvas.domain.errors import NotFoundError
from memcanvas.engine.artifacts import load_workspace_repo_root

from memcanvas_server.bot_home import (
    HomeRequest,
    bot_home,
    create_bot_session,
)
from memcanvas_server.coding.attachments import format_attachments_section, resolve_attachments
from memcanvas_server.coding.bot_templates import TEMPLATES, BotTemplate
from memcanvas_server.coding.skills import discover_skills
from memcanvas_server.contracts import bots, runs, sessions
from memcanvas_server.contracts.skills import ComposerSkill
from memcanvas_server.orchestration.inbox import unified
from memcanvas_server.routers import look_around
from memcanvas_server.routers.attachments import router as attachments_router
from memcanvas_server.routers.common import _ensure_canvas_role, _is_allowed_ws_origin
from memcanvas_server.routers.queue import router as queue_router
from memcanvas_server.routers.session_history import router as history_router
from memcanvas_server.runtime.session_options import patch_session_options
from memcanvas_server.schemas import (
    AnswerQuestionRequest,
    ApproveToolRequest,
    CodexSteerRequest,
    CodingRunRequest,
    SessionCreate,
    SessionPatch,
)
from memcanvas_server.state import ServerState


def router(state: ServerState, workspace_change_lock: asyncio.Lock) -> APIRouter:
    api = APIRouter()
    api.include_router(history_router(state, workspace_change_lock))
    api.include_router(queue_router(state, workspace_change_lock))
    api.include_router(attachments_router(state, workspace_change_lock))
    api.include_router(look_around.router(state))
    api.include_router(look_around.router(state, project=True))

    @api.get("/api/bot-templates")
    def list_bot_templates() -> list[BotTemplate]:
        return TEMPLATES

    @api.get("/api/canvases/{canvas_id}/skills")
    def list_skills(canvas_id: str) -> list[ComposerSkill]:
        with state.repo_workspace() as (ws, directory):
            _ensure_canvas_role(ws, "human", canvas_id, "read")
            repo = load_workspace_repo_root(directory)
        return discover_skills(repo)

    @api.get("/api/projects/{project_id}/skills")
    def project_skills(project_id: str) -> list[ComposerSkill]:
        return list_skills(state.default_canvas(project_id))

    @api.post(
        "/api/canvases/{canvas_id}/bot-home",
        response_model=None,
        responses={200: {"model": bots.BotView}},
    )
    async def open_bot_home(canvas_id: str, req: HomeRequest) -> dict[str, Any]:
        async with workspace_change_lock:
            ws = state.workspace
            if req.workspace_dir != str(state.workspace_dir):
                raise HTTPException(409, "Workspace changed")
            _ensure_canvas_role(ws, "human", canvas_id, "read")
            rev = state.hub.current_rev
            result = bot_home(
                ws, canvas_id, req, state.run_manager.inbox(), prefs=state.coding_preferences()
            )
            if req.action != "open":
                rev = state.hub.publish_raw(
                    {
                        "event_type": "bot.updated",
                        "canvas_id": canvas_id,
                        "entity_id": result["bot_id"],
                    }
                ).rev
            return {**result, "state_rev": rev}

    @api.get(
        "/api/canvases/{canvas_id}/sessions",
        response_model=None,
        responses={200: {"model": list[sessions.AgentSession]}},
    )
    async def list_sessions(canvas_id: str, include_archived: bool = False) -> list[dict[str, Any]]:
        ws = state.workspace
        _ensure_canvas_role(ws, "human", canvas_id, "read")
        sessions = ws.runs.list_sessions(canvas_id, limit=-1, include_archived=include_archived)
        return [session.model_dump() for session in sessions]

    @api.post(
        "/api/canvases/{canvas_id}/sessions",
        response_model=None,
        responses={200: {"model": sessions.AgentSession}},
    )
    async def create_session(canvas_id: str, req: SessionCreate) -> dict[str, Any]:
        async with workspace_change_lock:
            ws = state.workspace
            # Preserve _switch_lock -> store lock order when reading preferences.
            prefs = state.coding_preferences()
            with ws.store.transaction():
                ws.store.get_canvas(canvas_id)
                session = create_bot_session(ws, canvas_id, req, prefs, state)
            return changed(session)

    @api.get(
        "/api/agent/sessions/{session_id}",
        response_model=None,
        responses={200: {"model": sessions.AgentSession}},
    )
    async def get_session(session_id: str) -> dict[str, Any]:
        return state.workspace.runs.get_session(session_id).model_dump()

    @api.patch(
        "/api/agent/sessions/{session_id}",
        response_model=None,
        responses={200: {"model": sessions.AgentSession}},
    )
    async def patch_session(session_id: str, req: SessionPatch) -> dict[str, Any]:
        async with workspace_change_lock:
            if req.archived is not None:
                with state.workspace.store.transaction() as conn:
                    if conn.execute(
                        "SELECT 1 FROM workbench_bots WHERE home_session_id=?", (session_id,)
                    ).fetchone():
                        raise HTTPException(409, "Archive the bot from its home instead")
            return changed(patch_session_options(state, session_id, req))

    def changed(session):
        state.hub.publish_raw(
            {
                "event_type": "session.updated",
                "canvas_id": session["canvas_id"],
                "payload": {"session_id": session["id"]},
            }
        )
        return session

    @api.post("/api/projects/{project_id}/bot-home", response_model=None,
              responses={200: {"model": bots.BotView}})
    async def project_home(project_id: str, req: HomeRequest | None = None):
        return await open_bot_home(state.default_canvas(project_id), req or HomeRequest(
            workspace_dir=str(state.workspace_dir)
        ))

    @api.get("/api/projects/{project_id}/sessions", response_model=None,
             responses={200: {"model": list[sessions.AgentSession]}})
    async def project_sessions(project_id: str, include_archived: bool = False):
        return await list_sessions(state.default_canvas(project_id), include_archived)

    @api.post("/api/projects/{project_id}/sessions", response_model=None,
              responses={200: {"model": sessions.AgentSession}})
    async def project_session(project_id: str, req: SessionCreate):
        return await create_session(state.default_canvas(project_id), req)

    @api.post("/api/projects/{project_id}/coding/runs", response_model=None,
              responses={200: {"model": runs.RunLaunch}})
    async def project_run(project_id: str, req: CodingRunRequest):
        return await launch_coding_run(state.default_canvas(project_id), req)

    def _launch_response(run_id: str) -> dict[str, Any]:
        run = state.workspace.runs.get_run(run_id)
        return {
            "run_id": run_id,
            "status": run.status,
            "session_id": run.session_id,
            "memory_hits": run.memory_hits,
            **{k: run.config[k] for k in ("handoff", "model_switch") if k in run.config},
        }

    @api.get("/api/agent/runs/{run_id}/events")
    async def run_events(run_id: str, after_seq: int = Query(0, ge=0)) -> StreamingResponse:
        state.workspace.runs.get_run(run_id)
        return _sse_run(run_id, after_seq, resumable=True)

    @api.get(
        "/api/agent/inbox",
        response_model=None,
        responses={200: {"model": list[sessions.AgentInboxItem]}},
    )
    async def agent_inbox() -> list[dict[str, Any]]:
        return unified(state.workspace, state.run_manager.inbox())

    def _sse_run(run_id: str, after_seq: int = 0, *, resumable: bool = False) -> StreamingResponse:
        async def _event_generator() -> AsyncIterator[str]:
            async for entry in state.run_manager.subscribe_sse(run_id, after_seq=after_seq):
                if entry is None:
                    yield ": keepalive\n\n"
                    continue
                seq, event = entry
                payload = event.model_dump(mode="json")
                if resumable:
                    payload["seq"] = seq
                    yield f"id: {seq}\n"
                data = json.dumps(payload, ensure_ascii=False)
                yield f"event: {event.event_type}\ndata: {data}\n\n"

        return StreamingResponse(
            _event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @api.post(
        "/api/canvases/{canvas_id}/coding/runs",
        response_model=None,
        responses={200: {"model": runs.RunLaunch}},
    )
    async def launch_coding_run(canvas_id: str, req: CodingRunRequest) -> dict[str, Any]:
        async with workspace_change_lock:
            run_id = state.run_manager.start_coding_run(canvas_id=canvas_id, **req.launch_options())
            return _launch_response(run_id)

    @api.post("/api/canvases/{canvas_id}/coding/stream")
    async def stream_coding_agent(canvas_id: str, req: CodingRunRequest) -> StreamingResponse:
        async with workspace_change_lock:
            run_id = state.run_manager.start_coding_run(canvas_id=canvas_id, **req.launch_options())
        return _sse_run(run_id)

    @api.get(
        "/api/canvases/{canvas_id}/agent/runs",
        response_model=None,
        responses={200: {"model": list[runs.PersistedAgentRun]}},
    )
    async def list_canvas_agent_runs(
        canvas_id: str, limit: int = 20, session_id: str | None = None
    ) -> list[dict[str, Any]]:
        if session_id is not None:
            session = state.workspace.runs.get_session(session_id)
            if session.canvas_id != canvas_id:
                raise NotFoundError("Session not found on this canvas")
        _ensure_canvas_role(state.workspace, "human", canvas_id, "read")
        runs = state.workspace.runs.list_runs(canvas_id, limit, session_id=session_id)
        payload: list[dict[str, Any]] = []
        for r in runs:
            item = r.model_dump(mode="json")
            if (
                r.status == "running"
                and not state.run_manager.is_run_active(r.id)
                and not (r.owner_instance_id and state.owner_alive(r.owner_instance_id))
            ):
                item["status"] = "interrupted"
                item["terminated_reason"] = item.get("terminated_reason") or "interrupted"
            payload.append(item)
        return payload

    @api.get(
        "/api/agent/runs/{run_id}",
        response_model=None,
        responses={200: {"model": runs.AgentRunDetail}},
    )
    async def get_agent_run_detail(run_id: str) -> dict[str, Any]:
        run = state.workspace.runs.get_run(run_id)
        _ensure_canvas_role(state.workspace, "human", run.canvas_id, "read")
        spans = state.workspace.runs.list_spans(run_id)
        record = run.model_dump(mode="json")
        if (
            run.status == "running"
            and not state.run_manager.is_run_active(run_id)
            and not (run.owner_instance_id and state.owner_alive(run.owner_instance_id))
        ):
            record.update(status="interrupted", terminated_reason="interrupted")
        return {
            "run": record,
            **state.run_manager.output_snapshot(run_id),
            "spans": [s.model_dump(mode="json") for s in spans],
            "codex_turn": state.run_manager.codex_turn(run_id),
            "pending_approvals": state.run_manager.pending_approvals(run_id),
            "pending_questions": state.run_manager.pending_questions(run_id),
            "event_seq": state.run_manager.event_seq(run_id),
        }

    @api.get("/api/agent/runs/{run_id}/otlp")
    def export_agent_run_otlp(run_id: str) -> dict[str, Any]:
        """Export durable run & span tree as standard OpenTelemetry OTLP/JSON."""
        return state.workspace.runs.export_otlp_json(run_id)

    @api.post("/api/agent/runs/{run_id}/cancel")
    async def cancel_agent_run(run_id: str) -> dict[str, Any]:
        cancelled = state.run_manager.cancel_run(run_id)
        return {"run_id": run_id, "cancelled": cancelled}

    @api.post("/api/agent/runs/{run_id}/steer", response_model=sessions.SteerReceipt)
    async def steer_turn(run_id: str, req: CodexSteerRequest) -> dict[str, Any]:
        run = state.workspace.runs.get_run(run_id)
        _ensure_canvas_role(state.workspace, "human", run.canvas_id, "write")
        try:
            await state.run_manager.steer(run_id, **req.model_dump())
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"run_id": run_id, "turn_id": req.turn_id, "accepted": True}

    @api.post("/api/agent/runs/{run_id}/approve")
    async def approve_agent_tool(run_id: str, req: ApproveToolRequest) -> dict[str, Any]:
        resolved = state.run_manager.resolve_approval(
            run_id,
            req.approval_id,
            approved=req.approved,
            reason=req.reason,
            approve_all_in_run=req.approve_all_in_run,
        )
        if not resolved:
            raise HTTPException(
                status_code=404,
                detail=f"No pending approval '{req.approval_id}' for run '{run_id}'",
            )
        return {
            "run_id": run_id,
            "approval_id": req.approval_id,
            "approved": req.approved,
            "approve_all_in_run": req.approve_all_in_run,
        }

    @api.post("/api/agent/runs/{run_id}/answer")
    async def answer_agent_question(run_id: str, req: AnswerQuestionRequest) -> dict[str, Any]:
        with state.repo_workspace() as (_, ws_dir):
            files = resolve_attachments(ws_dir, req.attachments)
        resolved = state.run_manager.resolve_question(
            run_id,
            req.question_id,
            attachment_context=format_attachments_section(files),
            answers=req.answers,
            skipped=req.skipped,
        )
        if not resolved:
            raise HTTPException(
                status_code=404,
                detail=f"No pending question '{req.question_id}' for run '{run_id}'",
            )
        return {
            "run_id": run_id,
            "question_id": req.question_id,
            "skipped": req.skipped,
        }

    # ------------------------------------------------------------------
    # Real-Time WebSocket Event Stream
    # ------------------------------------------------------------------

    @api.websocket("/ws/events")
    async def ws_events(
        websocket: WebSocket,
        token: str | None = None,
        since_seq: int | None = None,
        since_rev: int | None = None,
    ) -> None:
        if not _is_allowed_ws_origin(
            websocket.headers.get("origin"), websocket.headers.get("host")
        ):
            await websocket.close(code=4403)
            return
        if state.auth_token and (token is None or not hmac.compare_digest(token, state.auth_token)):
            await websocket.close(code=4401)
            return
        replay_events = (
            state.workspace.store.list_events(since_seq=since_seq, limit=500)
            if since_seq is not None and since_rev is None
            else None
        )
        await state.hub.connect(
            websocket,
            replay_events=replay_events,
            since_seq=since_seq if since_rev is None else None,
            since_rev=since_rev,
        )
        try:
            while True:
                # Keepalive receive loop (client can send "ping").
                msg = await websocket.receive_text()
                if msg == "ping":
                    await websocket.send_text('{"event_type":"pong"}')
        except WebSocketDisconnect:
            pass
        finally:
            state.hub.disconnect(websocket)

    return api
