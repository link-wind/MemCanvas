from __future__ import annotations

import hmac
import urllib.parse
from typing import Any

from fastapi import (
    HTTPException,
    UploadFile,
)
from memcanvas.compiler import try_load_local_embedder
from memcanvas.domain.models import ScopeRole
from memcanvas.workspace import MemCanvasWorkspace

from memcanvas_server.state import ServerState

_MAX_UPLOAD_BYTES = 25 * 1024 * 1024
_ALLOWED_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:1420",
    "http://127.0.0.1:1420",
    "tauri://localhost",
    "http://tauri.localhost",
    "https://tauri.localhost",
]


async def _read_upload_limited(file: UploadFile, max_bytes: int = _MAX_UPLOAD_BYTES) -> bytes:
    """Read UploadFile in chunks and abort immediately if it exceeds max_bytes."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            limit_mb = max_bytes // (1024 * 1024)
            raise HTTPException(status_code=413, detail=f"Upload exceeds {limit_mb}MB limit")
        chunks.append(chunk)
    return b"".join(chunks)


def _is_valid_bearer_header(header_value: str | None, auth_token: str | None) -> bool:
    if not auth_token:
        return True
    if not header_value or not header_value.startswith("Bearer "):
        return False
    supplied = header_value.removeprefix("Bearer ")
    return hmac.compare_digest(supplied, auth_token)


def _is_allowed_ws_origin(origin: str | None, host_header: str | None) -> bool:
    if not origin:
        return True
    if origin in _ALLOWED_CORS_ORIGINS:
        return True
    parsed = urllib.parse.urlparse(origin)
    if parsed.scheme in {"http", "https"} and host_header and parsed.netloc == host_header:
        return True
    return False


def _ensure_canvas_role(
    ws: MemCanvasWorkspace,
    actor_id: str,
    canvas_id: str,
    role: ScopeRole,
) -> None:
    ws.store.get_canvas(canvas_id)
    ws.scope.require(actor_id, canvas_id, role)


def _try_get_hybrid_embedder(state: ServerState) -> Any | None:
    if state._hybrid_embedder is None:
        state._hybrid_embedder = try_load_local_embedder(
            vector_cache_db=state.workspace_dir / "embedding_cache.sqlite3",
        )
    return state._hybrid_embedder
