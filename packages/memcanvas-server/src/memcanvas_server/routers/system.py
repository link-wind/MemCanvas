from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Literal

from fastapi import (
    APIRouter,
    FastAPI,
    HTTPException,
    Query,
    Request,
    Response,
)
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from memcanvas.storage.project_repo import current_project, project

from memcanvas_server.coding.accounts import account_agents, account_summary
from memcanvas_server.coding.adapters import list_coding_agents
from memcanvas_server.coding.catalog import AgentModelCatalogEntry
from memcanvas_server.coding.instances import ProviderInstanceId, Registry
from memcanvas_server.contracts import sessions
from memcanvas_server.demo import seed_media_app_demo, seed_scientific_demo
from memcanvas_server.routers.common import (
    _ensure_canvas_role,
    _is_valid_bearer_header,
)
from memcanvas_server.state import ServerState


def router(state: ServerState, workspace_change_lock: asyncio.Lock) -> APIRouter:
    api = APIRouter()

    @api.get("/api/health")
    def health(request: Request) -> dict[str, Any]:
        payload: dict[str, Any] = {"status": "ok", "version": "0.3.0"}
        if _is_valid_bearer_header(request.headers.get("Authorization"), state.auth_token):
            payload["workspace"] = state.workspace_info()
        return payload

    @api.post("/api/demo/seed")
    def seed_demo(template: Literal["scientific", "media_app"] = "scientific") -> dict[str, str]:
        if template == "media_app":
            return seed_media_app_demo(state.workspace, state.workspace_dir)
        return seed_scientific_demo(state.workspace)

    @api.get("/api/canvases/{canvas_id}/plans")
    async def list_plans(canvas_id: str) -> list[dict[str, Any]]:
        async with workspace_change_lock:
            ws = state.workspace
            _ensure_canvas_role(ws, "human", canvas_id, "read")
            return [ws.runs.get_plan(pid) for pid in ws.runs.plan_ids(canvas_id)]

    @api.get("/api/plans/{plan_id}")
    async def get_plan(plan_id: str) -> dict[str, Any]:
        async with workspace_change_lock:
            plan = state.workspace.runs.get_plan(plan_id)
            _ensure_canvas_role(state.workspace, "human", plan["canvas_id"], "read")
            return plan

    @api.post("/api/canvases/{canvas_id}/plans", include_in_schema=False)
    @api.post("/api/plans/{plan_id}/start", include_in_schema=False)
    @api.post("/api/plans/{plan_id}/pause", include_in_schema=False)
    @api.post("/api/plans/{plan_id}/cancel", include_in_schema=False)
    @api.post("/api/plans/{plan_id}/nodes/{node_id}/verify", include_in_schema=False)
    @api.post("/api/plans/{plan_id}/nodes/{node_id}/retry", include_in_schema=False)
    @api.post("/api/agent/runs/{run_id}/promote-proposal", include_in_schema=False)
    async def retired_plan_write() -> None:
        raise HTTPException(410, "Legacy plans are read-only. Use /api/canvases/{canvas_id}/tasks.")

    @api.post("/api/providers/config", include_in_schema=False)
    @api.post("/api/providers/ping", include_in_schema=False)
    async def retired_provider() -> None:
        raise HTTPException(410, "Provider gateway retired. Use /api/coding-agents.")

    @api.post("/api/canvases/{canvas_id}/agent/runs", include_in_schema=False)
    @api.post("/api/canvases/{canvas_id}/agent/stream", include_in_schema=False)
    async def retired_runtime() -> None:
        raise HTTPException(410, "Use /api/canvases/{canvas_id}/coding/runs with a local agent.")

    @api.get(
        "/api/coding-agents",
        response_model=None,
        responses={200: {"model": sessions.CodingAgentsResponse}},
    )
    def get_coding_agents() -> dict[str, Any]:
        preferences = state.coding_preferences()
        return {
            "account_agents": account_agents(),
            "agents": [
                agent.model_dump(mode="json")
                for agent in list_coding_agents(cli_overrides=preferences.cli_overrides)
            ],
            "preferred_coding_agent": preferences.preferred_coding_agent,
        }

    def catalog_scope(provider_instance_id):
        pid = current_project.get() or project(state.workspace.store._conn)["id"]
        return {
            "workspace_id": state.workspace_dir,
            "project_id": pid,
            "registry": Registry(state),
            "provider_instance_id": provider_instance_id,
        }

    @api.get("/api/coding-agents/catalog")
    async def catalog(
        wait_ms: int = Query(0, ge=0, le=4000),
        agent: sessions.CodingAgentId | None = None,
        provider_instance_id: ProviderInstanceId | None = None,
    ) -> list[AgentModelCatalogEntry]:
        return await state.run_manager.catalog.read(
            state.coding_preferences().cli_overrides,
            agent,
            wait_ms=wait_ms,
            **catalog_scope(provider_instance_id),
        )

    @api.post("/api/coding-agents/catalog/refresh")
    async def refresh_catalog(
        agent: sessions.CodingAgentId | None = None,
        provider_instance_id: ProviderInstanceId | None = None,
    ) -> list[AgentModelCatalogEntry]:
        return await state.run_manager.catalog.refresh(
            state.coding_preferences().cli_overrides, agent, **catalog_scope(provider_instance_id)
        )

    @api.get(
        "/api/coding-agents/{agent}/account",
        response_model=None,
        responses={200: {"model": sessions.AgentAccount}},
    )
    async def get_agent_account(agent: sessions.AccountAgent, response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        return await account_summary(agent, state.coding_preferences().cli_overrides)

    from . import host_mcp, provider_instances

    api.include_router(provider_instances.router(state))

    api.include_router(host_mcp.router(state))
    return api


def mount_web(app: FastAPI, web_dist_dir: str | Path | None) -> None:
    if web_dist_dir is not None:
        dist_path = Path(web_dist_dir).expanduser().resolve()
        index_html = dist_path / "index.html"
        if index_html.is_file():
            assets_dir = dist_path / "assets"
            if assets_dir.is_dir():
                app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="web-assets")

            @app.get("/", include_in_schema=False)
            def serve_index() -> FileResponse:
                return FileResponse(index_html)

            @app.get("/{full_path:path}", include_in_schema=False)
            def serve_spa_fallback(full_path: str) -> FileResponse:
                if full_path.startswith(("api/", "ws/")):
                    raise HTTPException(status_code=404, detail="Not found")
                candidate = (dist_path / full_path).resolve()
                if candidate.is_file() and candidate.is_relative_to(dist_path):
                    return FileResponse(candidate)
                return FileResponse(index_html)
