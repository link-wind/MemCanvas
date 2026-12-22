"""REST routes for workspace-scoped multimodal composer attachments."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import FileResponse

from memcanvas_server.coding.attachments import (
    ComposerAttachment,
    delete_attachment,
    load_attachment,
    store_attachment,
)
from memcanvas_server.routers.common import _ensure_canvas_role
from memcanvas_server.state import ServerState


def router(state: ServerState, workspace_change_lock: asyncio.Lock) -> APIRouter:
    api = APIRouter()

    @api.post(
        "/api/canvases/{canvas_id}/composer-attachments",
        response_model=ComposerAttachment,
    )
    async def upload_composer_attachment(
        canvas_id: str,
        file: UploadFile = File(...),
    ) -> ComposerAttachment:
        data = await file.read()
        async with workspace_change_lock:
            ws = state.workspace
            _ensure_canvas_role(ws, "human", canvas_id, "read")
            ws.store.get_canvas(canvas_id)
            return store_attachment(
                state.workspace_dir,
                canvas_id,
                filename=file.filename,
                content_type=file.content_type,
                data=data,
            )

    @api.get("/api/canvases/{canvas_id}/composer-attachments/{attachment_id}")
    async def get_composer_attachment(canvas_id: str, attachment_id: str) -> FileResponse:
        ws = state.workspace
        _ensure_canvas_role(ws, "human", canvas_id, "read")
        resolved = load_attachment(state.workspace_dir, attachment_id)
        return FileResponse(
            path=resolved.path,
            media_type=resolved.media_type,
            filename=resolved.name,
        )

    @api.delete("/api/canvases/{canvas_id}/composer-attachments/{attachment_id}")
    async def remove_composer_attachment(
        canvas_id: str, attachment_id: str
    ) -> dict[str, bool | str]:
        async with workspace_change_lock:
            ws = state.workspace
            _ensure_canvas_role(ws, "human", canvas_id, "read")
            deleted = delete_attachment(state.workspace_dir, attachment_id)
            return {"id": attachment_id, "deleted": deleted}

    return api
