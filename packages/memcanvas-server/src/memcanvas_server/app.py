"""FastAPI application factory exposing REST API and real-time WebSocket EventBus."""

from __future__ import annotations

import asyncio
import hmac
from pathlib import Path
from typing import Any, Literal

from fastapi import (
    FastAPI,
    HTTPException,
    Request,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from memcanvas.domain.errors import (
    ContainmentCycleError,
    ContractValidationError,
    InvalidReferenceError,
    MemCanvasError,
    NotFoundError,
    PermissionDeniedError,
    RevisionConflictError,
    RunConflictError,
    SnapshotInUseError,
)
from memcanvas.storage.project_repo import project_scope

from memcanvas_server.contracts.stream import register_stream_contracts
from memcanvas_server.demo import seed_media_app_demo, seed_scientific_demo
from memcanvas_server.orchestration.coordinator import Coordinator
from memcanvas_server.project_context import request_project
from memcanvas_server.routers import (
    git,
    memory,
    orchestration,
    projects,
    sessions,
    system,
)
from memcanvas_server.routers.common import (
    _ALLOWED_CORS_ORIGINS,
    _is_valid_bearer_header,
)
from memcanvas_server.runtime.lifespan import workspace_lifespan
from memcanvas_server.state import ServerState

_IMAGE_QUERY_TOKEN_SUFFIXES = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".ico", ".svg"}
)
_ERROR_STATUS: dict[type[MemCanvasError], int] = {
    NotFoundError: 404,
    PermissionDeniedError: 403,
    RevisionConflictError: 409,
    RunConflictError: 409,
    ContainmentCycleError: 409,
    SnapshotInUseError: 409,
    ContractValidationError: 422,
    InvalidReferenceError: 422,
}


def create_app(
    workspace_dir: str | Path,
    *,
    auth_token: str | None = None,
    auto_seed_demo: bool = False,
    demo_template: Literal["scientific", "media_app"] = "scientific",
    web_dist_dir: str | Path | None = None,
    workspaces_root: str | Path | None = None,
    allow_any_workspace: bool = False,
    event_poll_interval: float = 0.5,
) -> FastAPI:
    state = ServerState(
        workspace_dir,
        auth_token=auth_token,
        workspaces_root=workspaces_root,
        allow_any_workspace=allow_any_workspace,
    )
    if auto_seed_demo and not state.workspace.store.list_canvases():
        if demo_template == "media_app":
            seed_media_app_demo(state.workspace, state.workspace_dir)
        else:
            seed_scientific_demo(state.workspace)

    coordinator = Coordinator(state)

    workspace_change_lock = asyncio.Lock()
    lifespan = workspace_lifespan(state, coordinator, workspace_change_lock, event_poll_interval)
    app = FastAPI(title="MemCanvas Local Server", version="0.3.0", lifespan=lifespan)
    app.state.memcanvas = state

    @app.middleware("http")
    async def verify_session_token(request: Request, call_next: Any) -> Any:
        is_protected = request.url.path.startswith("/api/") and request.url.path != "/api/health"
        if state.auth_token and request.method != "OPTIONS" and is_protected:
            header_ok = _is_valid_bearer_header(
                request.headers.get("Authorization"), state.auth_token
            )
            query_token = request.query_params.get("token")
            suffix = Path(request.url.path).suffix.lower()
            query_ok = (
                request.url.path.startswith("/api/artifacts/raw/")
                and suffix in _IMAGE_QUERY_TOKEN_SUFFIXES
                and query_token is not None
                and hmac.compare_digest(query_token, state.auth_token)
            )
            if not header_ok and not query_ok:
                return JSONResponse(
                    status_code=401,
                    content={"code": "UNAUTHORIZED", "message": "Invalid session bearer token"},
                )
        try:
            pid = request_project(state, request)
        except HTTPException as exc:
            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
        with project_scope(pid):
            return await call_next(request)

    # Register CORSMiddleware after verify_session_token so CORS headers wrap 401 responses too.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_ALLOWED_CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )

    @app.exception_handler(MemCanvasError)
    async def handle_domain_error(_request: Request, exc: MemCanvasError) -> JSONResponse:
        status = _ERROR_STATUS.get(type(exc), 400)
        return JSONResponse(status_code=status, content=exc.to_dict())

    app.include_router(orchestration.router(state, coordinator, workspace_change_lock))
    app.include_router(projects.router(state, workspace_change_lock))
    app.include_router(git.router(state, coordinator, workspace_change_lock))
    app.include_router(memory.router(state, workspace_change_lock))
    app.include_router(sessions.router(state, workspace_change_lock))
    app.include_router(system.router(state, workspace_change_lock))
    register_stream_contracts(app)
    system.mount_web(app, web_dist_dir)
    return app
