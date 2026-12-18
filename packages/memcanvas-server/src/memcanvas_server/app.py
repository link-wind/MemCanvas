"""FastAPI application factory exposing REST API and real-time WebSocket EventBus."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import mimetypes
import os
import sqlite3
import urllib.parse
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any, Literal

from fastapi import (
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from memcanvas.compiler import CompilerConfig
from memcanvas.domain.errors import (
    ContainmentCycleError,
    ContractValidationError,
    InvalidReferenceError,
    MemCanvasError,
    NotFoundError,
    PermissionDeniedError,
    RevisionConflictError,
    SnapshotInUseError,
)
from memcanvas.domain.models import (
    AttachmentType,
    CanvasSnapshot,
    Capsule,
    Node,
    NodeRef,
    NodeViewState,
    ScopeRole,
)
from memcanvas.engine.artifacts import (
    hydrate_code_ref_attachment,
    load_workspace_repo_root,
    read_code_ref_preview,
)
from memcanvas.engine.code_symbols import query_symbol_impact
from memcanvas.engine.compaction import compact_subcanvas
from memcanvas.engine.export_backup import (
    MAX_BACKUP_BYTES,
    create_workspace_backup_zip,
    export_canvas_markdown,
    restore_workspace_backup_zip,
    safe_download_stem,
)
from memcanvas.engine.memory import memory_file_path, read_workspace_memory, write_workspace_memory
from memcanvas.engine.repo_sync import (
    analyze_canvas_drift,
    get_repo_status,
    init_canvas_from_repo,
    read_workspace_meta,
    refresh_canvas_code_refs,
    trace_bound_canvas_node_impact,
)
from memcanvas.runtime import run_epistemic_lint
from memcanvas.workspace import MemCanvasWorkspace

from memcanvas_server.coding.adapters import list_coding_agents
from memcanvas_server.demo import seed_media_app_demo, seed_scientific_demo
from memcanvas_server.ingestion import ingest_markdown_text, ingest_pdf_bytes
from memcanvas_server.schemas import (
    AddAttachmentRequest,
    AgentRunRequest,
    AnswerQuestionRequest,
    ApproveToolRequest,
    BindRepoRequest,
    CodePreviewRequest,
    CodingPreferences,
    CodingRunRequest,
    CompactSubcanvasRequest,
    CompileContextRequest,
    ConfigureProviderRequest,
    CreateCanvasRequest,
    CreateSnapshotRequest,
    ExpandCapsuleRequest,
    ImportCapsuleRequest,
    ImportRepoRequest,
    InitFromRepoRequest,
    LinkEdgesRequest,
    OpenWorkspaceRequest,
    PackCanvasRequest,
    PingProviderRequest,
    ProposeMemoryRequest,
    ReviewProposalRequest,
    RouteCompileRequest,
    SaveViewStateRequest,
    SearchCorpusRequest,
    SyncDriftRequest,
    TraceImpactRequest,
    UpdateCodingPreferencesRequest,
    UpdateEdgeRequest,
    UpdateMemoryRequest,
    UpsertNodeRequest,
    ValidateCompositionRequest,
)
from memcanvas_server.state import ServerState
from memcanvas_server.toolsets import sanitize_artifact_filename

_LOGGER = logging.getLogger(__name__)
_HYBRID_EMBEDDER: Any | None = None
_MAX_UPLOAD_BYTES = 25 * 1024 * 1024
_MAX_BACKUP_UPLOAD_BYTES = MAX_BACKUP_BYTES + 2 * 1024 * 1024
_IMAGE_QUERY_TOKEN_SUFFIXES = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".ico", ".svg"}
)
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


def _select_default_provider(state: ServerState) -> str:
    providers = state.gateway.providers
    if os.environ.get("MAGPIE_BASE_URL") or os.environ.get("MAGPIE_API_KEY"):
        if "magpie" in providers:
            return "magpie"
    if os.environ.get("OPENAI_API_KEY") and "openai" in providers:
        return "openai"
    if os.environ.get("ANTHROPIC_API_KEY") and "anthropic" in providers:
        return "anthropic"
    if os.environ.get("GEMINI_API_KEY") and "gemini" in providers:
        return "gemini"
    if os.environ.get("DEEPSEEK_API_KEY") and "deepseek" in providers:
        return "deepseek"
    if "magpie" in providers:
        return "magpie"
    return next(iter(providers.keys()), "magpie")


def _ensure_canvas_role(
    ws: MemCanvasWorkspace,
    actor_id: str,
    canvas_id: str,
    role: ScopeRole,
) -> None:
    ws.store.get_canvas(canvas_id)
    ws.scope.require(actor_id, canvas_id, role)


def _try_get_hybrid_embedder(state: ServerState) -> Any | None:
    """Lazily initialize workspace-scoped FastEmbedder when cached local weights exist."""
    if state._hybrid_embedder is not None:
        return state._hybrid_embedder
    try:
        from memcanvas.engine.embeddings import FastEmbedder

        cache_db = state.workspace_dir / "embedding_cache.sqlite3"
        state._hybrid_embedder = FastEmbedder(
            vector_cache_db=cache_db,
            local_files_only=True,
        )
        return state._hybrid_embedder
    except Exception:
        return None

_ERROR_STATUS: dict[type[MemCanvasError], int] = {
    NotFoundError: 404,
    PermissionDeniedError: 403,
    RevisionConflictError: 409,
    ContainmentCycleError: 409,
    SnapshotInUseError: 409,
    ContractValidationError: 422,
    InvalidReferenceError: 422,
}


def create_app(
    workspace_dir: str | Path,
    *,
    auth_token: str | None = None,
    providers_toml: str | Path | None = None,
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
        providers_toml=providers_toml,
        workspaces_root=workspaces_root,
        allow_any_workspace=allow_any_workspace,
    )
    if auto_seed_demo and not state.workspace.store.list_canvases():
        if demo_template == "media_app":
            seed_media_app_demo(state.workspace, state.workspace_dir)
        else:
            seed_scientific_demo(state.workspace)

    async def poll_workspace_events() -> None:
        while True:
            await asyncio.sleep(event_poll_interval)
            # Preserve events written before the first client connects.
            if state.hub.has_clients:
                try:
                    await asyncio.to_thread(state.poll_external_events)
                except sqlite3.Error:
                    _LOGGER.exception("Failed to poll workspace events")

    workspace_change_lock = asyncio.Lock()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        state.hub.bind_loop(asyncio.get_running_loop())
        poll_task = asyncio.create_task(poll_workspace_events())
        try:
            yield
        finally:
            poll_task.cancel()
            try:
                with suppress(asyncio.CancelledError):
                    await poll_task
            finally:
                await state.run_manager.stop_workspace_runs()
                state.close()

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

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        if request.url.path == "/api/providers/config":
            errors = [
                {key: error[key] for key in ("type", "loc", "msg")}
                for error in exc.errors()
            ]
            return JSONResponse(status_code=422, content={"detail": errors})
        return await request_validation_exception_handler(request, exc)

    # ------------------------------------------------------------------
    # Health & Workspace Management
    # ------------------------------------------------------------------

    @app.get("/api/health")
    def health(request: Request) -> dict[str, Any]:
        payload: dict[str, Any] = {"status": "ok", "version": "0.3.0"}
        if _is_valid_bearer_header(request.headers.get("Authorization"), state.auth_token):
            payload["workspace"] = state.workspace_info()
        return payload

    @app.get("/api/workspace")
    def get_workspace() -> dict[str, Any]:
        return state.workspace_info()

    @app.get("/api/workspace/tree")
    def get_workspace_tree(include_search: bool = False) -> dict[str, Any]:
        ws = state.workspace
        canvases_payload: list[dict[str, Any]] = []
        for cvs in ws.store.list_canvases():
            nodes = [n for n in ws.store.list_working_nodes(cvs.id) if n.status != "archived"]
            active_ids = {n.id for n in nodes}
            edges = []
            for e in ws.store.list_working_edges(cvs.id):
                if e.status != "active":
                    continue
                src = NodeRef.parse(e.src_ref)
                dst = NodeRef.parse(e.dst_ref)
                if (
                    src.canvas_id == cvs.id
                    and dst.canvas_id == cvs.id
                    and src.node_id in active_ids
                    and dst.node_id in active_ids
                ):
                    edges.append(
                        {
                            "id": e.id,
                            "src_id": src.node_id,
                            "dst_id": dst.node_id,
                            "relation": str(e.relation),
                        }
                    )
            canvases_payload.append(
                {
                    "id": cvs.id,
                    "title": cvs.title,
                    "description": cvs.description,
                    "working_rev": cvs.working_rev,
                    "latest_version": cvs.latest_version,
                    "nodes": [
                        {
                            "id": n.id,
                            "kind": n.kind,
                            "title": n.title,
                            "progress": n.progress,
                            "capsule_id": n.metadata.get("capsule_id"),
                            "attachment_count": len(n.attachments),
                            **(
                                {
                                    "content": n.content,
                                    "attachment_paths": [att.uri for att in n.attachments],
                                }
                                if include_search
                                else {}
                            ),
                        }
                        for n in nodes
                    ],
                    "edges": edges,
                }
            )
        return {"workspace": state.workspace_info(), "canvases": canvases_payload}

    @app.post("/api/workspace/open")
    async def open_workspace(req: OpenWorkspaceRequest) -> dict[str, Any]:
        async with workspace_change_lock:
            target = await asyncio.to_thread(state.resolve_workspace_target, req.workspace_dir)
            await state.run_manager.stop_workspace_runs()
            return await asyncio.to_thread(state.switch_workspace, target)

    @app.get("/api/workspace/memory")
    def get_workspace_memory() -> dict[str, Any]:
        with state.repo_workspace() as (_, directory):
            path = memory_file_path(directory)
            return {
                "content": read_workspace_memory(directory, max_chars=None),
                "path": str(path),
                "exists": path.is_file(),
            }

    @app.put("/api/workspace/memory")
    def update_workspace_memory(req: UpdateMemoryRequest) -> dict[str, Any]:
        with state.repo_workspace() as (_, directory):
            path = write_workspace_memory(directory, req.content)
            return {"content": req.content, "path": str(path), "bytes": path.stat().st_size}

    @app.get("/api/workspace/coding-preferences")
    def get_coding_preferences() -> CodingPreferences:
        return state.coding_preferences()

    @app.put("/api/workspace/coding-preferences")
    def update_coding_preferences(req: UpdateCodingPreferencesRequest) -> CodingPreferences:
        return state.update_coding_preferences(req)

    @app.get("/api/workspace/backup")
    def backup_workspace() -> Response:
        with state.repo_workspace() as (ws, directory):
            filename = f"{safe_download_stem(directory.name, 'memcanvas')}_backup.zip"
            data = create_workspace_backup_zip(ws, directory)
        return Response(
            data, media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.post("/api/workspace/restore")
    async def restore_workspace(
        file: Annotated[UploadFile, File()],
        target_name: Annotated[str | None, Form()] = None,
        overwrite_current: Annotated[bool, Form()] = False,
    ) -> dict[str, Any]:
        data = await _read_upload_limited(file, _MAX_BACKUP_UPLOAD_BYTES)
        async with workspace_change_lock:
            try:
                target = state.restore_target(target_name, overwrite_current)
                target.parent.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(dir=target.parent, prefix=".memcanvas-upload-") as tmp:
                    staged = Path(tmp) / "workspace"
                    summary = await asyncio.to_thread(
                        restore_workspace_backup_zip, data, staged
                    )
                    sanitized = await asyncio.to_thread(state.sanitize_restored_metadata, staged)
                    await state.run_manager.stop_workspace_runs()
                    info = await asyncio.to_thread(
                        state.activate_restored_workspace, staged, target,
                        overwrite_current=overwrite_current,
                    )
            except FileExistsError as exc:
                raise HTTPException(
                    status_code=409, detail="Restore target already exists."
                ) from exc
        return {**info, "file_count": summary["file_count"], **sanitized}

    @app.post("/api/workspace/bind-repo")
    def bind_repo(req: BindRepoRequest) -> dict[str, Any]:
        return state.bind_repo(**req.model_dump())

    @app.post("/api/workspace/import-repo")
    async def import_repo(req: ImportRepoRequest) -> dict[str, Any]:
        async with workspace_change_lock:
            await state.run_manager.stop_workspace_runs()
            return await asyncio.to_thread(state.import_repo_workspace, **req.model_dump())

    @app.get("/api/workspace/code-symbols")
    async def get_code_symbols(
        file_path: str | None = None,
        symbol: str | None = None,
        max_depth: int = 2,
    ) -> dict[str, Any]:
        depth = max(0, min(4, max_depth))
        with state.repo_workspace() as (_, directory):
            repo_root = load_workspace_repo_root(directory)
            if repo_root is None:
                return {
                    "repo_bound": False,
                    "repo_root": None,
                    "file_path": file_path,
                    "symbol_name": symbol,
                    "matched_symbols": [],
                    "direct_imports": [],
                    "direct_importers": [],
                    "transitive_importers": [],
                    "affected_files": [],
                    "total_files_indexed": 0,
                    "total_symbols": 0,
                    "truncated": False,
                }
            meta = read_workspace_meta(directory)
            repo_cfg = meta.get("repo") if isinstance(meta.get("repo"), dict) else {}
            ignored = repo_cfg.get("ignored_globs")
            ignored_globs = [str(g) for g in ignored] if isinstance(ignored, list) else None
        try:
            impact = await asyncio.to_thread(
                query_symbol_impact,
                repo_root,
                file_path=file_path,
                symbol_name=symbol,
                ignored_globs=ignored_globs,
                max_depth=depth,
            )
        except ValueError as exc:
            raise InvalidReferenceError(str(exc)) from exc
        return {"repo_bound": True, **impact}

    @app.get("/api/workspace/repo-status")
    def repo_status(canvas_id: str | None = None) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            scope_ids = [canvas_id] if canvas_id is not None else [
                canvas.id for canvas in ws.store.list_canvases()
            ]
            for cid in scope_ids:
                _ensure_canvas_role(ws, "human", cid, "read")
            return get_repo_status(ws, directory, canvas_id=canvas_id)

    @app.post("/api/demo/seed")
    def seed_demo(template: Literal["scientific", "media_app"] = "scientific") -> dict[str, str]:
        if template == "media_app":
            return seed_media_app_demo(state.workspace, state.workspace_dir)
        return seed_scientific_demo(state.workspace)

    # ------------------------------------------------------------------
    # Canvases, Nodes, Edges, Isolated UI View State
    # ------------------------------------------------------------------

    @app.get("/api/canvases")
    def list_canvases() -> list[dict[str, Any]]:
        return [c.model_dump(mode="json") for c in state.workspace.store.list_canvases()]

    @app.get("/api/canvases/{canvas_id}/export", response_model=None)
    def export_canvas(
        canvas_id: str,
        format: Literal["markdown", "json"] = "markdown",
        download: bool = False,
    ) -> Response | dict[str, Any]:
        with state.repo_workspace() as (ws, _):
            _ensure_canvas_role(ws, "human", canvas_id, "read")
            exported = export_canvas_markdown(ws, "human", canvas_id)
        if not download:
            return exported
        filename = exported["filename"]
        if format == "json":
            return JSONResponse(
                exported,
                headers={
                    "Content-Disposition": f'attachment; filename="{Path(filename).stem}.json"'
                },
            )
        return Response(
            exported["markdown"], media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.post("/api/canvases")
    def create_canvas(req: CreateCanvasRequest) -> dict[str, Any]:
        cvs = state.workspace.canvas.create_canvas(
            req.actor_id,
            req.title,
            canvas_id=req.canvas_id,
            description=req.description,
        )
        return cvs.model_dump(mode="json")

    @app.post("/api/canvases/init-from-repo")
    def init_from_repo(req: InitFromRepoRequest) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            if req.canvas_id is not None:
                _ensure_canvas_role(ws, req.actor_id, req.canvas_id, "admin")
            return init_canvas_from_repo(ws, directory, **req.model_dump())

    @app.post("/api/canvases/{canvas_id}/sync-drift")
    def sync_drift(canvas_id: str, req: SyncDriftRequest) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            if req.action == "analyze":
                _ensure_canvas_role(ws, req.actor_id, canvas_id, "read")
                return analyze_canvas_drift(
                    ws, directory, req.actor_id, canvas_id,
                    base_ref=req.base_ref, head_ref=req.head_ref, changed_files=req.changed_files,
                )
            _ensure_canvas_role(ws, req.actor_id, canvas_id, "write")
            return refresh_canvas_code_refs(
                ws,
                directory,
                req.actor_id,
                canvas_id,
                node_ids=req.node_ids,
                expected_rev=req.expected_rev,
                expected_hashes=req.expected_hashes,
                expected_file_hashes=req.expected_file_hashes,
                mark_verified=req.mark_verified,
            )

    @app.delete("/api/canvases/{canvas_id}")
    def delete_canvas(canvas_id: str, actor_id: str = "human") -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, actor_id, canvas_id, "write")
        deleted = ws.canvas.delete_canvas(actor_id, canvas_id)
        return {"deleted": True, **deleted}

    def _preview_node(node: Node, exported: bool) -> dict[str, Any]:
        zone = node.metadata.get("zone")
        extension = node.metadata.get("extension_point")
        code_ref = next(
            (att.title or Path(att.uri).name for att in node.attachments if att.type == "code_ref"),
            None,
        )
        return {
            "id": node.id,
            "kind": node.kind,
            "title": node.title,
            "content": node.content,
            "progress": node.progress,
            "zone": zone if zone in ("entry", "core", "external", "crosscutting") else None,
            "extension_point": extension if isinstance(extension, (bool, str)) else None,
            "exported": exported,
            "attachment_count": len(node.attachments),
            "primary_code_ref": code_ref,
        }

    def _preview_node_tier(node: dict[str, Any]) -> int:
        if node["kind"] in ("module", "capsule", "artifact"):
            return 0 if node["exported"] else 1
        return 2 if node["kind"] in ("decision", "claim", "question") else 3

    def _build_capsule_previews(
        ws: MemCanvasWorkspace, capsules: dict[str, Capsule]
    ) -> dict[str, Any]:
        previews = {}
        for capsule_id, cap in capsules.items():
            try:
                snapshot = ws.store.get_snapshot(cap.source_canvas_id, cap.source_version)
            except (NotFoundError, InvalidReferenceError):
                # The store also validates edge refs while loading the snapshot.
                continue

            exported = set(cap.contract.exported_node_ids)
            nodes = [
                _preview_node(n, n.id in exported) for n in snapshot.nodes if n.status != "archived"
            ]
            nodes.sort(key=_preview_node_tier)
            active_ids = {n["id"] for n in nodes}
            edges = []
            for edge in snapshot.edges:
                if edge.status != "active":
                    continue
                try:
                    src = NodeRef.parse(edge.src_ref)
                    dst = NodeRef.parse(edge.dst_ref)
                except InvalidReferenceError:
                    continue
                if (
                    src.canvas_id == cap.source_canvas_id
                    and dst.canvas_id == cap.source_canvas_id
                    and src.node_id in active_ids
                    and dst.node_id in active_ids
                ):
                    edges.append(
                        {
                            "id": edge.id,
                            "src_id": src.node_id,
                            "dst_id": dst.node_id,
                            "relation": edge.relation,
                            "rationale": edge.rationale,
                        }
                    )
            previews[capsule_id] = {
                "capsule_id": cap.id,
                "source_canvas_id": cap.source_canvas_id,
                "source_version": cap.source_version,
                "node_count": len(nodes),
                "edge_count": len(edges),
                "nodes": nodes,
                "edges": edges,
            }
        return previews

    @app.get("/api/canvases/{canvas_id}")
    def get_canvas_detail(canvas_id: str, actor_id: str = "human") -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, actor_id, canvas_id, "read")
        canvas = ws.canvas.get_canvas(actor_id, canvas_id)
        nodes = ws.canvas.list_working_nodes(actor_id, canvas_id)
        edges = ws.canvas.list_working_edges(actor_id, canvas_id)
        imports = ws.store.list_canvas_imports(canvas_id)
        views = ws.store.list_view_states(canvas_id)
        capsules = {imp.capsule_id: ws.store.get_capsule(imp.capsule_id) for imp in imports}
        capsules_by_id = {cid: cap.model_dump(mode="json") for cid, cap in capsules.items()}
        return {
            "canvas": canvas.model_dump(mode="json"),
            "nodes": [n.model_dump(mode="json") for n in nodes],
            "edges": [e.model_dump(mode="json") for e in edges],
            "imports": [i.model_dump(mode="json") for i in imports],
            "imported_capsules": capsules_by_id,
            "imported_capsule_previews": _build_capsule_previews(ws, capsules),
            "view_states": [v.model_dump(mode="json") for v in views],
        }

    @app.post("/api/canvases/{canvas_id}/nodes")
    def upsert_node(canvas_id: str, req: UpsertNodeRequest) -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, req.actor_id, canvas_id, "write")
        existing = None
        if req.node_id:
            try:
                existing = ws.store.get_working_node(canvas_id, req.node_id)
            except NotFoundError:
                existing = None
        if req.attachments is not None:
            allowed_roots = state.allowed_code_roots()
            hydrated_atts = [
                hydrate_code_ref_attachment(
                    a, base_dir=state.workspace_dir, allowed_roots=allowed_roots
                )
                for a in req.attachments
            ]
        elif existing is not None:
            hydrated_atts = existing.attachments
        else:
            hydrated_atts = []
        progress = (
            req.progress
            if "progress" in req.model_fields_set
            else (existing.progress if existing else None)
        )
        metadata = (
            req.metadata
            if ("metadata" in req.model_fields_set and req.metadata is not None)
            else (existing.metadata if existing else {})
        )
        node, new_rev = ws.canvas.upsert_node(
            req.actor_id,
            canvas_id,
            expected_rev=req.expected_rev,
            node_id=req.node_id,
            kind=req.kind,
            title=req.title,
            content=req.content,
            source_ref=req.source_ref,
            status=req.status,
            progress=progress,
            attachments=hydrated_atts,
            metadata=metadata,
        )
        return {"node": node.model_dump(mode="json"), "working_rev": new_rev}

    @app.post("/api/canvases/{canvas_id}/nodes/{node_id}/attachments")
    def attach_node_artifact(
        canvas_id: str,
        node_id: str,
        req: AddAttachmentRequest,
    ) -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, req.actor_id, canvas_id, "write")
        hydrated = hydrate_code_ref_attachment(
            req.attachment,
            base_dir=state.workspace_dir,
            allowed_roots=state.allowed_code_roots(),
        )
        node, new_rev = ws.canvas.add_node_attachment(
            req.actor_id,
            canvas_id,
            node_id,
            hydrated,
            expected_rev=req.expected_rev,
        )
        return {
            "node": node.model_dump(mode="json"),
            "attachment": hydrated.model_dump(mode="json"),
            "working_rev": new_rev,
        }

    @app.delete("/api/canvases/{canvas_id}/nodes/{node_id}/attachments/{attachment_id}")
    def detach_node_artifact(
        canvas_id: str,
        node_id: str,
        attachment_id: str,
        expected_rev: int,
        actor_id: str = "human",
    ) -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, actor_id, canvas_id, "write")
        node, new_rev = ws.canvas.remove_node_attachment(
            actor_id,
            canvas_id,
            node_id,
            attachment_id,
            expected_rev=expected_rev,
        )
        return {"node": node.model_dump(mode="json"), "working_rev": new_rev}

    @app.get("/api/canvases/{canvas_id}/lint")
    def lint_canvas_live(canvas_id: str, actor_id: str = "human") -> dict[str, Any]:
        """Run zero-LLM deterministic architecture/epistemic & code_ref drift diagnostics."""
        with state.repo_workspace() as (ws, directory):
            _ensure_canvas_role(ws, actor_id, canvas_id, "read")
            return run_epistemic_lint(ws, actor_id, canvas_id, base_dir=directory)

    @app.post("/api/canvases/{canvas_id}/edges")
    def link_edges(canvas_id: str, req: LinkEdgesRequest) -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, req.actor_id, canvas_id, "write")
        edges, new_rev = ws.canvas.link_nodes_batch(
            req.actor_id,
            canvas_id,
            expected_rev=req.expected_rev,
            links=[e.model_dump() for e in req.edges],
        )
        return {
            "edges": [e.model_dump(mode="json") for e in edges],
            "working_rev": new_rev,
        }

    @app.patch("/api/canvases/{canvas_id}/edges/{edge_id}")
    def update_edge(canvas_id: str, edge_id: str, req: UpdateEdgeRequest) -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, req.actor_id, canvas_id, "write")
        edge, new_rev = ws.canvas.update_edge(
            req.actor_id,
            canvas_id,
            edge_id,
            expected_rev=req.expected_rev,
            relation=req.relation,
            rationale=req.rationale,
            status=req.status,
        )
        return {"edge": edge.model_dump(mode="json"), "working_rev": new_rev}

    @app.delete("/api/canvases/{canvas_id}/edges/{edge_id}")
    def delete_edge(
        canvas_id: str,
        edge_id: str,
        expected_rev: int,
        actor_id: str = "human",
    ) -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, actor_id, canvas_id, "write")
        edge, new_rev = ws.canvas.update_edge(
            actor_id,
            canvas_id,
            edge_id,
            expected_rev=expected_rev,
            status="archived",
        )
        return {"edge": edge.model_dump(mode="json"), "working_rev": new_rev}

    @app.put("/api/canvases/{canvas_id}/view-state")
    def save_view_state(canvas_id: str, req: SaveViewStateRequest) -> dict[str, Any]:
        """Persist pure UI node coordinates/pinning without incrementing semantic working_rev."""
        ws = state.workspace
        existing_vs = {v.node_id: v for v in ws.store.list_view_states(canvas_id)}
        saved: list[dict[str, Any]] = []
        for item in req.items:
            prev = existing_vs.get(item.node_id)
            pinned_ctx = (
                item.pinned_to_context
                if item.pinned_to_context is not None
                else (prev.pinned_to_context if prev is not None else False)
            )
            vs = ws.store.upsert_view_state(
                NodeViewState(
                    canvas_id=canvas_id,
                    node_id=item.node_id,
                    x=item.x,
                    y=item.y,
                    width=item.width,
                    height=item.height,
                    collapsed=item.collapsed,
                    pinned_by_user=item.pinned_by_user,
                    pinned_to_context=pinned_ctx,
                    color=item.color,
                )
            )
            saved.append(vs.model_dump(mode="json"))
        return {"saved": len(saved), "view_states": saved}

    def _compute_snapshot_diff(
        prev_snap: CanvasSnapshot | None,
        cur_snap: CanvasSnapshot,
    ) -> dict[str, list[str]]:
        """Compute active node additions, modifications, and removals between adjacent snapshots."""
        prev_active = (
            {n.id: n for n in prev_snap.nodes if n.status != "archived"}
            if prev_snap is not None
            else {}
        )
        cur_active = {n.id: n for n in cur_snap.nodes if n.status != "archived"}

        def _sig(node: Any) -> tuple[Any, ...]:
            return (
                node.kind,
                node.title,
                node.content,
                node.progress,
                node.source_ref,
                node.metadata.get("zone"),
                node.metadata.get("extension_point"),
                len(node.attachments),
            )

        added = [nid for nid in cur_active if nid not in prev_active]
        modified = [
            nid
            for nid, node in cur_active.items()
            if nid in prev_active and _sig(node) != _sig(prev_active[nid])
        ]
        removed = [nid for nid in prev_active if nid not in cur_active]
        return {
            "added_node_ids": added,
            "modified_node_ids": modified,
            "removed_node_ids": removed,
        }


    # ------------------------------------------------------------------
    # Composition (Pack / Import / Expand) & Context Compiler
    # ------------------------------------------------------------------

    @app.post("/api/canvases/{canvas_id}/snapshots")
    def create_canvas_snapshot(canvas_id: str, req: CreateSnapshotRequest) -> dict[str, Any]:
        """Commit an immutable milestone snapshot without requiring Capsule packing."""
        ws = state.workspace
        _ensure_canvas_role(ws, req.actor_id, canvas_id, "write")
        cvs = ws.store.get_canvas(canvas_id)
        expected_rev = req.expected_rev if req.expected_rev is not None else cvs.working_rev
        prev_snaps = ws.store.list_snapshots(canvas_id)
        prev_snap = prev_snaps[-1] if prev_snaps else None
        snapshot, new_rev = ws.canvas.commit_snapshot(
            req.actor_id,
            canvas_id,
            expected_rev=expected_rev,
            commit_msg=req.commit_msg.strip(),
        )
        diff = _compute_snapshot_diff(prev_snap, snapshot)
        return {
            "snapshot": {
                "canvas_id": snapshot.canvas_id,
                "version": snapshot.version,
                "parent_version": snapshot.parent_version,
                "commit_msg": snapshot.commit_msg,
                "created_at": snapshot.created_at.isoformat(),
                "node_count": sum(1 for n in snapshot.nodes if n.status != "archived"),
                "edge_count": sum(1 for e in snapshot.edges if e.status == "active"),
                "diff": diff,
            },
            "working_rev": new_rev,
        }

    @app.get("/api/canvases/{canvas_id}/snapshots")
    def list_canvas_snapshots(canvas_id: str, actor_id: str = "human") -> list[dict[str, Any]]:
        """List all immutable milestone snapshots with incremental node diffs."""
        ws = state.workspace
        _ensure_canvas_role(ws, actor_id, canvas_id, "read")
        snaps = ws.store.list_snapshots(canvas_id)
        items: list[dict[str, Any]] = []
        prev: CanvasSnapshot | None = None
        for snap in snaps:
            items.append(
                {
                    "canvas_id": snap.canvas_id,
                    "version": snap.version,
                    "parent_version": snap.parent_version,
                    "commit_msg": snap.commit_msg,
                    "created_at": snap.created_at.isoformat(),
                    "node_count": sum(1 for n in snap.nodes if n.status != "archived"),
                    "edge_count": sum(1 for e in snap.edges if e.status == "active"),
                    "diff": _compute_snapshot_diff(prev, snap),
                }
            )
            prev = snap
        return items

    @app.get("/api/canvases/{canvas_id}/snapshots/{version}")
    def get_canvas_snapshot_detail(
        canvas_id: str,
        version: int,
        actor_id: str = "human",
    ) -> dict[str, Any]:
        """Return frozen nodes/edges and incremental diff for read-only Timeline Replay."""
        ws = state.workspace
        _ensure_canvas_role(ws, actor_id, canvas_id, "read")
        snaps = ws.store.list_snapshots(canvas_id)
        target: CanvasSnapshot | None = None
        prev: CanvasSnapshot | None = None
        for snap in snaps:
            if snap.version == version:
                target = snap
                break
            prev = snap
        if target is None:
            raise NotFoundError(
                f"Snapshot '{canvas_id}@v{version}' not found",
                details={"canvas_id": canvas_id, "version": version},
            )
        return {
            "canvas_id": target.canvas_id,
            "version": target.version,
            "parent_version": target.parent_version,
            "commit_msg": target.commit_msg,
            "created_at": target.created_at.isoformat(),
            "nodes": [n.model_dump(mode="json") for n in target.nodes],
            "edges": [e.model_dump(mode="json") for e in target.edges],
            "diff": _compute_snapshot_diff(prev, target),
        }

    @app.post("/api/canvases/{canvas_id}/pack")
    def pack_canvas(canvas_id: str, req: PackCanvasRequest) -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, req.actor_id, canvas_id, "write")
        cap, new_rev = ws.service.pack_capsule(
            req.actor_id,
            canvas_id,
            req.contract,
            expected_rev=req.expected_rev,
            commit_msg=req.commit_msg,
        )
        return {"capsule": cap.model_dump(mode="json"), "working_rev": new_rev}

    @app.post("/api/canvases/{canvas_id}/compact")
    def compact_canvas_cluster(canvas_id: str, req: CompactSubcanvasRequest) -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, req.actor_id, canvas_id, "write")
        return compact_subcanvas(
            ws,
            req.actor_id,
            canvas_id,
            req.node_ids,
            subcanvas_title=req.subcanvas_title,
            purpose=req.purpose,
            caveats=req.caveats,
            expected_rev=req.expected_rev,
        )

    @app.post("/api/canvases/{canvas_id}/import")
    def import_capsule(canvas_id: str, req: ImportCapsuleRequest) -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, req.actor_id, canvas_id, "write")
        node, new_rev, findings = ws.service.import_capsule(
            req.actor_id,
            canvas_id,
            req.capsule_id,
            expected_rev=req.expected_rev,
            node_id=req.node_id,
        )
        return {
            "node": node.model_dump(mode="json"),
            "working_rev": new_rev,
            "composition_findings": [f.model_dump(mode="json") for f in findings],
        }

    @app.post("/api/canvases/{canvas_id}/validate-composition")
    def validate_canvas_composition(
        canvas_id: str, req: ValidateCompositionRequest
    ) -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, req.actor_id, canvas_id, "read")
        findings = ws.service.validate_composition(
            req.actor_id,
            canvas_id,
            enable_semantic_review=req.enable_semantic_review,
            gateway=state.gateway if req.enable_semantic_review else None,
            model=req.model,
            provider_name=req.provider,
        )
        return {
            "canvas_id": canvas_id,
            "semantic_review_enabled": req.enable_semantic_review,
            "finding_count": len(findings),
            "findings": [f.model_dump(mode="json") for f in findings],
        }

    @app.post("/api/canvases/{canvas_id}/compile")
    def compile_context(canvas_id: str, req: CompileContextRequest) -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, req.actor_id, canvas_id, "read")
        cfg = CompilerConfig(
            enable_edges=req.enable_edges,
            enable_expansion_hints=req.enable_expansion_hints,
            enable_semantic=req.enable_semantic,
        )
        embedder = _try_get_hybrid_embedder(state) if req.enable_semantic else None
        compiled = ws.service.compile_context(
            req.actor_id,
            canvas_id=canvas_id,
            query=req.query,
            token_budget=req.token_budget,
            config=cfg,
            focused_node_ids=req.focused_node_ids,
            pinned_node_ids=req.pinned_node_ids,
            include_proposed=req.include_proposed,
            use_cache=req.use_cache,
            embedder=embedder,
        )
        return compiled.model_dump(mode="json")

    @app.post("/api/workspace/route-compile")
    def route_compile_workspace(req: RouteCompileRequest) -> dict[str, Any]:
        ws = state.workspace
        cfg = CompilerConfig(
            enable_edges=req.enable_edges,
            enable_expansion_hints=req.enable_expansion_hints,
            enable_semantic=req.enable_semantic,
        )
        embedder = _try_get_hybrid_embedder(state) if req.enable_semantic else None
        compiled = ws.service.compile_context(
            req.actor_id,
            canvas_id=None,
            query=req.query,
            token_budget=req.token_budget,
            max_canvases=req.max_canvases,
            config=cfg,
            include_proposed=req.include_proposed,
            embedder=embedder,
        )
        return compiled.model_dump(mode="json")

    @app.get("/api/canvases/{canvas_id}/proposals")
    def list_canvas_proposals(canvas_id: str, actor_id: str = "human") -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, actor_id, canvas_id, "read")
        proposals = ws.service.list_proposals(actor_id, canvas_id)
        return {
            "canvas_id": canvas_id,
            "proposals": [p.model_dump(mode="json") for p in proposals],
        }

    @app.post("/api/canvases/{canvas_id}/proposals")
    def propose_canvas_memory(canvas_id: str, req: ProposeMemoryRequest) -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, req.actor_id, canvas_id, "write")
        embedder = _try_get_hybrid_embedder(state)
        proposal = ws.service.propose_memory(
            req.actor_id,
            canvas_id,
            [item.model_dump() for item in req.items],
            expected_rev=req.expected_rev,
            embedder=embedder,
        )
        return proposal.model_dump(mode="json")

    @app.post("/api/canvases/{canvas_id}/proposals/{proposal_id}/review")
    def review_canvas_proposal(
        canvas_id: str, proposal_id: str, req: ReviewProposalRequest
    ) -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, req.actor_id, canvas_id, "write")
        return ws.service.review_proposal(
            req.actor_id,
            canvas_id,
            proposal_id,
            decision=req.decision,
            expected_rev=req.expected_rev,
        )

    @app.get("/api/canvases/{canvas_id}/maintenance")
    def canvas_maintenance(canvas_id: str, actor_id: str = "human") -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            _ensure_canvas_role(ws, actor_id, canvas_id, "read")
            report = ws.service.maintenance_report(actor_id, canvas_id, base_dir=directory)
            return report.model_dump(mode="json")

    @app.post("/api/canvases/{canvas_id}/trace-impact")
    def trace_impact(canvas_id: str, req: TraceImpactRequest) -> dict[str, Any]:
        """Compute intra-canvas downstream node impact plus cross-canvas capsule cascade."""
        with state.repo_workspace() as (ws, directory):
            _ensure_canvas_role(ws, req.actor_id, canvas_id, "read")
            nodes = ws.canvas.list_working_nodes(req.actor_id, canvas_id)
            edges = ws.canvas.list_working_edges(req.actor_id, canvas_id)
            affected_canvases = ws.composition.trace_impact(
                canvas_id, include_source=req.include_source_canvas,
            )
            return {
                "source_canvas_id": canvas_id,
                "source_node_id": req.node_id,
                "affected_canvas_ids": ws.scope.accessible_canvas_ids(
                    req.actor_id, affected_canvases
                ),
                **trace_bound_canvas_node_impact(directory, nodes, edges, canvas_id, req.node_id),
            }

    @app.get("/api/canvases/{canvas_id}/events")
    def list_canvas_events(canvas_id: str, since_seq: int = 0) -> list[dict[str, Any]]:
        events = state.workspace.store.list_events(canvas_id=canvas_id, since_seq=since_seq)
        return [e.model_dump(mode="json") for e in events[-100:]]

    @app.get("/api/capsules")
    def list_capsules() -> list[dict[str, Any]]:
        return [c.model_dump(mode="json") for c in state.workspace.store.list_capsules()]

    @app.post("/api/capsules/{capsule_id}/expand")
    def expand_capsule(capsule_id: str, req: ExpandCapsuleRequest) -> dict[str, Any]:
        ws = state.workspace
        res = ws.composition.expand_capsule(
            req.actor_id,
            capsule_id,
            query=req.query,
            token_budget=req.token_budget,
            max_depth=req.max_depth,
            via_canvas_id=req.via_canvas_id,
            conflict_aware=req.conflict_aware,
        )
        return res.model_dump(mode="json")

    # ------------------------------------------------------------------
    # Hosted Workspace Artifacts & Local Code Reference Previews
    # ------------------------------------------------------------------

    @app.get("/api/artifacts")
    def list_workspace_artifacts() -> list[dict[str, Any]]:
        artifacts_dir = state.workspace_dir / "artifacts"
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        items: list[dict[str, Any]] = []
        for entry in sorted(artifacts_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if not entry.is_file() or entry.name.startswith("."):
                continue
            mime, _ = mimetypes.guess_type(entry.name)
            stat = entry.stat()
            suffix = entry.suffix.lower()
            code_exts = {
                ".py",
                ".ts",
                ".tsx",
                ".js",
                ".jsx",
                ".go",
                ".rs",
                ".java",
                ".swift",
                ".dart",
                ".css",
            }
            att_type: AttachmentType = (
                "image"
                if suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
                else "html"
                if suffix in {".html", ".htm"}
                else "code_ref"
                if suffix in code_exts
                else "doc"
            )
            items.append(
                {
                    "name": entry.name,
                    "uri": f"artifacts/{entry.name}",
                    "type": att_type,
                    "mime_type": mime or "application/octet-stream",
                    "size_bytes": stat.st_size,
                    "updated_at": datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat(),
                    "preview_url": f"/api/artifacts/raw/{entry.name}",
                }
            )
        return items

    @app.post("/api/artifacts/upload")
    async def upload_workspace_artifact(file: Annotated[UploadFile, File()]) -> dict[str, Any]:
        raw = await _read_upload_limited(file, _MAX_UPLOAD_BYTES)
        artifacts_dir = state.workspace_dir / "artifacts"
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        filename = sanitize_artifact_filename(file.filename or "artifact.bin", default_ext="")
        target = artifacts_dir / filename
        if target.exists():
            filename = f"{target.stem}_{uuid.uuid4().hex[:6]}{target.suffix}"
            target = artifacts_dir / filename
        target.write_bytes(raw)
        sha256 = hashlib.sha256(raw).hexdigest()
        mime, _ = mimetypes.guess_type(filename)
        mime_type = file.content_type or mime or "application/octet-stream"
        suffix = target.suffix.lower()
        img_exts = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
        code_exts = {
            ".py",
            ".ts",
            ".tsx",
            ".js",
            ".jsx",
            ".go",
            ".rs",
            ".java",
            ".swift",
            ".dart",
            ".css",
        }
        att_type: AttachmentType = (
            "image"
            if (mime_type.startswith("image/") or suffix in img_exts)
            else "html"
            if suffix in {".html", ".htm"}
            else "code_ref"
            if suffix in code_exts
            else "doc"
        )
        return {
            "name": filename,
            "title": Path(file.filename or filename).name,
            "uri": f"artifacts/{filename}",
            "type": att_type,
            "mime_type": mime_type,
            "sha256": sha256,
            "size_bytes": len(raw),
            "preview_url": f"/api/artifacts/raw/{filename}",
        }

    @app.get("/api/artifacts/raw/{filename:path}")
    def serve_workspace_artifact(filename: str) -> FileResponse:
        artifacts_root = (state.workspace_dir / "artifacts").resolve()
        candidate = (artifacts_root / filename).resolve()
        if not candidate.is_relative_to(artifacts_root) or not candidate.is_file():
            raise HTTPException(status_code=404, detail=f"Artifact '{filename}' not found")
        mime, _ = mimetypes.guess_type(candidate.name)
        headers = {
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        }
        suffix = candidate.suffix.lower()
        if suffix in {".html", ".htm"}:
            headers["Content-Security-Policy"] = (
                "sandbox allow-scripts; default-src 'none'; "
                "style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                "img-src data:; font-src data:; connect-src 'none'"
            )
        elif suffix in {".svg", ".xhtml", ".xml"}:
            headers["Content-Security-Policy"] = (
                "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:"
            )
        return FileResponse(candidate, media_type=mime, headers=headers)

    @app.post("/api/attachments/code-preview")
    def preview_code_attachment(req: CodePreviewRequest) -> dict[str, Any]:
        try:
            preview = read_code_ref_preview(
                req.uri,
                line_start=req.line_start,
                line_end=req.line_end,
                base_dir=state.workspace_dir,
                allowed_roots=state.allowed_code_roots(),
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        if not preview["exists"]:
            drift_status = "missing"
        elif not req.expected_sha256:
            drift_status = "untracked"
        else:
            drift_status = "ok" if preview["sha256"] == req.expected_sha256 else "stale"
        return {**preview, "drift_status": drift_status}

    # ------------------------------------------------------------------
    # Local Literature Corpus (PDF / Markdown / arXiv Ingestion & Provenance)
    # ------------------------------------------------------------------

    @app.get("/api/corpus/documents")
    def list_documents() -> list[dict[str, Any]]:
        return [d.model_dump(mode="json") for d in state.workspace.store.list_documents()]

    @app.get("/api/corpus/documents/{doc_id}/file")
    def serve_document_file(doc_id: str) -> FileResponse:
        doc = state.workspace.store.get_document(doc_id)
        if not doc.file_path:
            raise HTTPException(status_code=404, detail=f"Document file for '{doc_id}' not found")
        corpus_root = (state.workspace_dir / "corpus").resolve()
        raw_path = Path(doc.file_path)
        unresolved = raw_path if raw_path.is_absolute() else (state.workspace_dir / raw_path)
        if unresolved.is_symlink():
            raise HTTPException(status_code=404, detail=f"Document file for '{doc_id}' not found")
        candidate = unresolved.resolve()
        if not candidate.is_relative_to(corpus_root) or not candidate.is_file():
            raise HTTPException(status_code=404, detail=f"Document file for '{doc_id}' not found")
        mime = (
            "application/pdf"
            if candidate.suffix.lower() == ".pdf"
            else (mimetypes.guess_type(candidate.name)[0] or "application/octet-stream")
        )
        return FileResponse(
            candidate,
            media_type=mime,
            headers={
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "private, max-age=60",
            },
        )

    @app.post("/api/corpus/upload")
    async def upload_document(file: Annotated[UploadFile, File()]) -> dict[str, Any]:
        filename = file.filename or "document.txt"
        raw = await _read_upload_limited(file, _MAX_UPLOAD_BYTES)
        corpus_dir = state.workspace_dir / "corpus"
        lower = filename.lower()
        if lower.endswith(".pdf"):
            doc, chunks = await asyncio.to_thread(
                ingest_pdf_bytes,
                state.workspace.store,
                corpus_dir,
                filename=filename,
                raw_bytes=raw,
            )
        else:
            text = raw.decode("utf-8", errors="replace")
            doc, chunks = await asyncio.to_thread(
                ingest_markdown_text,
                state.workspace.store,
                corpus_dir,
                title=Path(filename).stem,
                text=text,
                source_type="markdown" if lower.endswith(".md") else "text",
                filename=filename,
            )
        return {
            "document": doc.model_dump(mode="json"),
            "chunk_count": len(chunks),
        }

    @app.post("/api/corpus/search")
    def search_corpus(req: SearchCorpusRequest) -> dict[str, Any]:
        fts_hits = state.workspace.store.search_doc_chunks(
            req.query, doc_ids=req.doc_ids, limit=max(req.limit * 2, 20)
        )
        effective_mode = "fts"
        ranked = fts_hits

        if req.mode == "hybrid" and len(fts_hits) > 1:
            embedder = _try_get_hybrid_embedder(state)
            if embedder is not None:
                try:
                    import numpy as np

                    texts = [c.text for _, c, _ in fts_hits]
                    q_vec = embedder.embed([req.query])[0]
                    d_vecs = embedder.embed(texts)
                    sims = np.dot(d_vecs, q_vec)
                    dense_order = np.argsort(-sims).tolist()
                    dense_rank = {idx: rank + 1 for rank, idx in enumerate(dense_order)}

                    rrf_k = 60.0
                    fused: list[tuple[Any, Any, float]] = []
                    for fts_rank, (doc, chunk, _score) in enumerate(fts_hits, start=1):
                        d_rank = dense_rank.get(fts_rank - 1, len(fts_hits) + 1)
                        rrf_score = (1.0 / (rrf_k + fts_rank)) + (1.0 / (rrf_k + d_rank))
                        fused.append((doc, chunk, rrf_score))
                    fused.sort(key=lambda item: item[2], reverse=True)
                    ranked = fused
                    effective_mode = "hybrid_rrf"
                except Exception:
                    effective_mode = "fts"

        return {
            "mode": effective_mode,
            "hits": [
                {
                    "document": d.model_dump(mode="json"),
                    "chunk": c.model_dump(mode="json"),
                    "source_ref": c.source_ref,
                    "score": round(score, 4),
                }
                for d, c, score in ranked[: req.limit]
            ],
        }

    @app.get("/api/corpus/resolve")
    def resolve_source_ref(source_ref: str) -> dict[str, Any]:
        resolved = state.workspace.store.resolve_source_ref(source_ref)
        if resolved is None:
            raise HTTPException(
                status_code=404,
                detail=f"未在本地文献库中找到出处 '{source_ref}'",
            )
        doc, target, context_chunks = resolved
        return {
            "document": doc.model_dump(mode="json"),
            "target_chunk": target.model_dump(mode="json"),
            "context_chunks": [c.model_dump(mode="json") for c in context_chunks],
        }

    # ------------------------------------------------------------------
    # Provider Gateway Discovery & Live Agent Execution
    # ------------------------------------------------------------------

    @app.get("/api/providers")
    def list_providers() -> dict[str, Any]:
        default_provider = _select_default_provider(state)
        items = [state.gateway.provider_summary(name) for name in list(state.gateway.providers)]
        return {"default_provider": default_provider, "providers": items}

    @app.post("/api/providers/config")
    def configure_provider(req: ConfigureProviderRequest) -> dict[str, Any]:
        return state.configure_provider(req)

    @app.post("/api/providers/ping")
    async def ping_provider(req: PingProviderRequest) -> dict[str, Any]:
        return await asyncio.to_thread(
            state.gateway.probe_provider, req.provider,
            model=req.model, test_tool_call=req.test_tool_call,
        )

    @app.get("/api/models")
    def list_models(provider: str | None = None) -> dict[str, Any]:
        selected = provider or _select_default_provider(state)
        if selected not in state.gateway.providers:
            raise HTTPException(status_code=404, detail=f"Unknown provider '{selected}'")
        discovered = state.gateway.discover_models(selected)
        return {
            "provider": selected,
            "models": [m.model_dump(mode="json") for m in discovered.values()],
        }

    @app.post("/api/canvases/{canvas_id}/agent/runs")
    async def start_async_agent_run(canvas_id: str, req: AgentRunRequest) -> dict[str, Any]:
        """Launch a non-blocking async agent run with HITL & cancellation support."""
        async with workspace_change_lock:
            run_id = state.run_manager.start_run(
                canvas_id=canvas_id,
                actor_id=req.actor_id,
                prompt=req.prompt,
                model=req.model,
                provider_name=req.provider,
                reasoning_effort=req.reasoning_effort,
                working_budget=req.working_budget,
                max_steps=req.max_steps,
                query=req.query,
                permission_mode=req.permission_mode,
                require_approval_for=req.require_approval_for,
                skill_id=req.skill_id,
                json_mode=req.json_mode,
                include_history=req.include_history,
                history_since=req.history_since,
                session_id=req.session_id,
                focused_node_id=req.focused_node_id,
                enable_vision=req.enable_vision,
            )
        return {"run_id": run_id, "status": "running"}

    @app.post("/api/canvases/{canvas_id}/agent/stream")
    async def stream_agent_run(canvas_id: str, req: AgentRunRequest) -> StreamingResponse:
        """Start an async agent run and stream AgentEvents live over Server-Sent Events (SSE)."""
        run = await start_async_agent_run(canvas_id, req)
        return _sse_run(run["run_id"])

    def _sse_run(run_id: str) -> StreamingResponse:
        async def _event_generator() -> AsyncIterator[str]:
            async for event in state.run_manager.subscribe_sse(run_id, heartbeat_seconds=15.0):
                if event is None:
                    yield ": keepalive\n\n"
                    continue
                data = json.dumps(event.model_dump(mode="json"), ensure_ascii=False)
                yield f"event: {event.event_type}\ndata: {data}\n\n"

        return StreamingResponse(
            _event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/coding-agents")
    def get_coding_agents() -> dict[str, Any]:
        preferences = state.coding_preferences()
        return {
            "agents": [
                agent.model_dump(mode="json")
                for agent in list_coding_agents(cli_overrides=preferences.cli_overrides)
            ],
            "preferred_coding_agent": preferences.preferred_coding_agent,
        }

    @app.post("/api/canvases/{canvas_id}/coding/runs")
    async def launch_coding_run(canvas_id: str, req: CodingRunRequest) -> dict[str, str]:
        async with workspace_change_lock:
            run_id = state.run_manager.start_coding_run(canvas_id=canvas_id, **req.model_dump())
        return {"run_id": run_id, "status": "running"}

    @app.post("/api/canvases/{canvas_id}/coding/stream")
    async def stream_coding_agent(canvas_id: str, req: CodingRunRequest) -> StreamingResponse:
        async with workspace_change_lock:
            run_id = state.run_manager.start_coding_run(canvas_id=canvas_id, **req.model_dump())
        return _sse_run(run_id)

    @app.get("/api/canvases/{canvas_id}/agent/runs")
    def list_canvas_agent_runs(canvas_id: str, limit: int = 20) -> list[dict[str, Any]]:
        runs = state.workspace.runs.list_runs(canvas_id=canvas_id, limit=limit)
        payload: list[dict[str, Any]] = []
        for r in runs:
            item = r.model_dump(mode="json")
            if item.get("status") == "running" and not state.run_manager.is_run_active(r.id):
                item["status"] = "interrupted"
                item["terminated_reason"] = item.get("terminated_reason") or "interrupted"
            payload.append(item)
        return payload

    @app.get("/api/agent/runs/{run_id}")
    def get_agent_run_detail(run_id: str) -> dict[str, Any]:
        run = state.workspace.runs.get_run(run_id)
        spans = state.workspace.runs.list_spans(run_id)
        return {
            "run": run.model_dump(mode="json"),
            "spans": [s.model_dump(mode="json") for s in spans],
            "pending_approvals": state.run_manager.pending_approvals(run_id),
        }

    @app.get("/api/agent/runs/{run_id}/otlp")
    def export_agent_run_otlp(run_id: str) -> dict[str, Any]:
        """Export durable run & span tree as standard OpenTelemetry OTLP/JSON."""
        return state.workspace.runs.export_otlp_json(run_id)

    @app.post("/api/agent/runs/{run_id}/cancel")
    def cancel_agent_run(run_id: str) -> dict[str, Any]:
        cancelled = state.run_manager.cancel_run(run_id)
        return {"run_id": run_id, "cancelled": cancelled}

    @app.post("/api/agent/runs/{run_id}/approve")
    def approve_agent_tool(run_id: str, req: ApproveToolRequest) -> dict[str, Any]:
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

    @app.post("/api/agent/runs/{run_id}/answer")
    def answer_agent_question(run_id: str, req: AnswerQuestionRequest) -> dict[str, Any]:
        resolved = state.run_manager.resolve_question(
            run_id,
            req.question_id,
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

    @app.websocket("/ws/events")
    async def ws_events(
        websocket: WebSocket,
        token: str | None = None,
        since_seq: int | None = None,
    ) -> None:
        if not _is_allowed_ws_origin(
            websocket.headers.get("origin"), websocket.headers.get("host")
        ):
            await websocket.close(code=4403)
            return
        if state.auth_token and (
            token is None or not hmac.compare_digest(token, state.auth_token)
        ):
            await websocket.close(code=4401)
            return
        replay_events = (
            state.workspace.store.list_events(since_seq=since_seq, limit=500)
            if since_seq is not None
            else None
        )
        await state.hub.connect(websocket, replay_events=replay_events, since_seq=since_seq)
        try:
            while True:
                # Keepalive receive loop (client can send "ping").
                msg = await websocket.receive_text()
                if msg == "ping":
                    await websocket.send_text('{"event_type":"pong"}')
        except WebSocketDisconnect:
            state.hub.disconnect(websocket)
        except Exception:
            state.hub.disconnect(websocket)

    # ------------------------------------------------------------------
    # Optional Static Web UI Hosting (Single-Command Web / Docker Mode)
    # ------------------------------------------------------------------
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

    return app
