"""FastAPI application factory exposing REST API and real-time WebSocket EventBus."""

from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import (
    FastAPI,
    File,
    HTTPException,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from memcanvas.backends import MemCanvasBackend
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
from memcanvas.domain.models import AttachmentType, NodeViewState, ScopeRole
from memcanvas.engine.artifacts import (
    hydrate_code_ref_attachment,
    read_code_ref_preview,
)
from memcanvas.runtime import AgentRuntime, TaskState, list_skills, run_epistemic_lint
from memcanvas.workspace import MemCanvasWorkspace

from memcanvas_server.demo import seed_media_app_demo, seed_scientific_demo
from memcanvas_server.ingestion import ingest_arxiv, ingest_markdown_text, ingest_pdf_bytes
from memcanvas_server.schemas import (
    AddAttachmentRequest,
    AgentRunRequest,
    ApproveToolRequest,
    CodePreviewRequest,
    CompileContextRequest,
    CreateCanvasRequest,
    ExpandCapsuleRequest,
    ImportCapsuleRequest,
    IngestArxivRequest,
    LinkEdgesRequest,
    OpenWorkspaceRequest,
    PackCanvasRequest,
    SaveViewStateRequest,
    SearchCorpusRequest,
    TraceImpactRequest,
    UpsertNodeRequest,
)
from memcanvas_server.state import ServerState
from memcanvas_server.toolsets import sanitize_artifact_filename

_HYBRID_EMBEDDER: Any | None = None


def _ensure_canvas_role(
    ws: MemCanvasWorkspace,
    actor_id: str,
    canvas_id: str,
    role: ScopeRole,
) -> None:
    """Centralized local-owner RBAC helper (validates canvas exists before granting)."""
    ws.store.get_canvas(canvas_id)
    if actor_id == "human" and not ws.scope.has_role("human", canvas_id, role):
        ws.scope.grant("human", canvas_id, "admin")


def _try_get_hybrid_embedder(workspace_dir: Path) -> Any | None:
    """Lazily initialize cached FastEmbedder for hybrid RRF search, falling back cleanly."""
    global _HYBRID_EMBEDDER
    if _HYBRID_EMBEDDER is not None:
        return _HYBRID_EMBEDDER
    try:
        from memcanvas.backends.retrieval import FastEmbedder

        cache_db = workspace_dir / "embedding_cache.sqlite3"
        _HYBRID_EMBEDDER = FastEmbedder(cache_db=cache_db)
        return _HYBRID_EMBEDDER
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
    web_dist_dir: str | Path | None = None,
) -> FastAPI:
    state = ServerState(workspace_dir, auth_token=auth_token, providers_toml=providers_toml)
    if auto_seed_demo and not state.workspace.store.list_canvases():
        seed_scientific_demo(state.workspace)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        state.hub.bind_loop(asyncio.get_running_loop())
        yield
        state.close()

    app = FastAPI(title="MemCanvas Local Server", version="0.1.0", lifespan=lifespan)
    app.state.memcanvas = state

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:1420",
            "http://127.0.0.1:1420",
            "tauri://localhost",
            "http://tauri.localhost",
            "https://tauri.localhost",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def verify_session_token(request: Request, call_next: Any) -> Any:
        is_protected = request.url.path.startswith("/api/") and request.url.path != "/api/health"
        if state.auth_token and request.method != "OPTIONS" and is_protected:
            expected = f"Bearer {state.auth_token}"
            header_ok = request.headers.get("Authorization") == expected
            query_ok = (
                request.url.path.startswith("/api/artifacts/raw/")
                and request.query_params.get("token") == state.auth_token
            )
            if not header_ok and not query_ok:
                return JSONResponse(
                    status_code=401,
                    content={"code": "UNAUTHORIZED", "message": "Invalid session bearer token"},
                )
        return await call_next(request)

    @app.exception_handler(MemCanvasError)
    async def handle_domain_error(_request: Request, exc: MemCanvasError) -> JSONResponse:
        status = _ERROR_STATUS.get(type(exc), 400)
        return JSONResponse(status_code=status, content=exc.to_dict())

    # ------------------------------------------------------------------
    # Health & Workspace Management
    # ------------------------------------------------------------------

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "version": "0.1.0", "workspace": state.workspace_info()}

    @app.get("/api/workspace")
    def get_workspace() -> dict[str, Any]:
        return state.workspace_info()

    @app.post("/api/workspace/open")
    def open_workspace(req: OpenWorkspaceRequest) -> dict[str, Any]:
        return state.switch_workspace(req.workspace_dir)

    @app.post("/api/demo/seed")
    def seed_demo(template: Literal["scientific", "media_app"] = "scientific") -> dict[str, str]:
        if template == "media_app":
            return seed_media_app_demo(state.workspace, state.workspace_dir)
        return seed_scientific_demo(state.workspace)

    @app.get("/api/skills")
    def get_skills() -> list[dict[str, Any]]:
        """List optional composable Agent workflow playbooks (built-in + workspace skills/*.md)."""
        return [s.model_dump(mode="json") for s in list_skills(state.workspace_dir)]

    # ------------------------------------------------------------------
    # Canvases, Nodes, Edges, Isolated UI View State
    # ------------------------------------------------------------------

    @app.get("/api/canvases")
    def list_canvases() -> list[dict[str, Any]]:
        return [c.model_dump(mode="json") for c in state.workspace.store.list_canvases()]

    @app.post("/api/canvases")
    def create_canvas(req: CreateCanvasRequest) -> dict[str, Any]:
        cvs = state.workspace.canvas.create_canvas(
            req.actor_id,
            req.title,
            canvas_id=req.canvas_id,
            description=req.description,
        )
        return cvs.model_dump(mode="json")

    @app.get("/api/canvases/{canvas_id}")
    def get_canvas_detail(canvas_id: str, actor_id: str = "human") -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, actor_id, canvas_id, "read")
        canvas = ws.canvas.get_canvas(actor_id, canvas_id)
        nodes = ws.canvas.list_working_nodes(actor_id, canvas_id)
        edges = ws.canvas.list_working_edges(actor_id, canvas_id)
        imports = ws.store.list_canvas_imports(canvas_id)
        views = ws.store.list_view_states(canvas_id)
        capsules_by_id = {
            imp.capsule_id: ws.store.get_capsule(imp.capsule_id).model_dump(mode="json")
            for imp in imports
        }
        return {
            "canvas": canvas.model_dump(mode="json"),
            "nodes": [n.model_dump(mode="json") for n in nodes],
            "edges": [e.model_dump(mode="json") for e in edges],
            "imports": [i.model_dump(mode="json") for i in imports],
            "imported_capsules": capsules_by_id,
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
            hydrated_atts = [
                hydrate_code_ref_attachment(a, base_dir=state.workspace_dir)
                for a in req.attachments
            ]
        elif existing is not None:
            hydrated_atts = existing.attachments
        else:
            hydrated_atts = []
        progress = (
            req.progress
            if req.progress is not None
            else (existing.progress if existing else None)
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
            metadata=req.metadata,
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
        hydrated = hydrate_code_ref_attachment(req.attachment, base_dir=state.workspace_dir)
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
        ws = state.workspace
        _ensure_canvas_role(ws, actor_id, canvas_id, "read")
        return run_epistemic_lint(ws, actor_id, canvas_id, base_dir=state.workspace_dir)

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

    @app.put("/api/canvases/{canvas_id}/view-state")
    def save_view_state(canvas_id: str, req: SaveViewStateRequest) -> dict[str, Any]:
        """Persist pure UI node coordinates/pinning without incrementing semantic working_rev."""
        ws = state.workspace
        saved: list[dict[str, Any]] = []
        for item in req.items:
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
                    color=item.color,
                )
            )
            saved.append(vs.model_dump(mode="json"))
        return {"saved": len(saved), "view_states": saved}

    # ------------------------------------------------------------------
    # Composition (Pack / Import / Expand) & Context Compiler
    # ------------------------------------------------------------------

    @app.post("/api/canvases/{canvas_id}/pack")
    def pack_canvas(canvas_id: str, req: PackCanvasRequest) -> dict[str, Any]:
        ws = state.workspace
        if req.actor_id == "human" and not ws.scope.has_role("human", canvas_id, "write"):
            ws.scope.grant("human", canvas_id, "admin")
        cap, new_rev = ws.composition.pack_canvas(
            req.actor_id,
            canvas_id,
            req.contract,
            expected_rev=req.expected_rev,
            commit_msg=req.commit_msg,
        )
        return {"capsule": cap.model_dump(mode="json"), "working_rev": new_rev}

    @app.post("/api/canvases/{canvas_id}/import")
    def import_capsule(canvas_id: str, req: ImportCapsuleRequest) -> dict[str, Any]:
        ws = state.workspace
        if req.actor_id == "human":
            ws.scope.grant("human", canvas_id, "admin")
            cap = ws.store.get_capsule(req.capsule_id)
            if not ws.scope.has_role("human", cap.source_canvas_id, "read"):
                ws.scope.grant("human", cap.source_canvas_id, "read")
        node, new_rev = ws.composition.import_capsule(
            req.actor_id,
            canvas_id,
            req.capsule_id,
            expected_rev=req.expected_rev,
            node_id=req.node_id,
        )
        return {"node": node.model_dump(mode="json"), "working_rev": new_rev}

    @app.post("/api/canvases/{canvas_id}/compile")
    def compile_context(canvas_id: str, req: CompileContextRequest) -> dict[str, Any]:
        ws = state.workspace
        ws.store.get_canvas(canvas_id)
        if req.actor_id == "human" and not ws.scope.has_role("human", canvas_id, "read"):
            ws.scope.grant("human", canvas_id, "admin")
        cfg = CompilerConfig(
            enable_edges=req.enable_edges,
            enable_expansion_hints=req.enable_expansion_hints,
        )
        compiled = ws.compiler.compile(
            req.actor_id,
            canvas_id,
            query=req.query,
            token_budget=req.token_budget,
            config=cfg,
        )
        return compiled.model_dump(mode="json")

    @app.post("/api/canvases/{canvas_id}/trace-impact")
    def trace_impact(canvas_id: str, req: TraceImpactRequest) -> dict[str, Any]:
        """Compute intra-canvas downstream node impact plus cross-canvas capsule cascade."""
        ws = state.workspace
        ws.store.get_canvas(canvas_id)
        if req.actor_id == "human" and not ws.scope.has_role("human", canvas_id, "read"):
            ws.scope.grant("human", canvas_id, "admin")
        nodes = ws.canvas.list_working_nodes(req.actor_id, canvas_id)
        edges = ws.canvas.list_working_edges(req.actor_id, canvas_id)
        valid_ids = {n.id for n in nodes if n.status != "archived"}

        affected_nodes: list[str] = []
        affected_edges: list[str] = []
        if req.node_id and req.node_id in valid_ids:
            visited: set[str] = {req.node_id}
            edge_seen: set[str] = set()
            queue: list[str] = [req.node_id]
            while queue:
                current = queue.pop(0)
                for edge in edges:
                    if edge.status != "active":
                        continue
                    src_parts = edge.src_ref.split(":")
                    dst_parts = edge.dst_ref.split(":")
                    src_canvas = src_parts[0].split("@")[0] if src_parts else ""
                    dst_canvas = dst_parts[0].split("@")[0] if dst_parts else ""
                    src_id = src_parts[1] if len(src_parts) > 1 else ""
                    dst_id = dst_parts[1] if len(dst_parts) > 1 else ""
                    if src_canvas != canvas_id or dst_canvas != canvas_id:
                        continue
                    if src_id == current and dst_id in valid_ids:
                        if edge.id not in edge_seen:
                            edge_seen.add(edge.id)
                            affected_edges.append(edge.id)
                        if dst_id not in visited:
                            visited.add(dst_id)
                            affected_nodes.append(dst_id)
                            queue.append(dst_id)

        affected_canvases = ws.composition.trace_impact(
            canvas_id,
            include_source=req.include_source_canvas,
        )
        total_nodes = len(valid_ids)
        source_count = 1 if (req.node_id and req.node_id in valid_ids) else 0
        dormant = max(0, total_nodes - source_count - len(affected_nodes))
        dormant_ratio = round(dormant / total_nodes, 4) if total_nodes > 0 else 0.0
        return {
            "source_canvas_id": canvas_id,
            "source_node_id": req.node_id,
            "affected_node_ids": affected_nodes,
            "affected_edge_ids": affected_edges,
            "affected_canvas_ids": affected_canvases,
            "total_nodes": total_nodes,
            "dormant_ratio": dormant_ratio,
        }

    @app.get("/api/canvases/{canvas_id}/events")
    def list_canvas_events(canvas_id: str, since_seq: int = 0) -> list[dict[str, Any]]:
        events = state.workspace.store.list_events(canvas_id=canvas_id, since_seq=since_seq)
        return [e.model_dump(mode="json") for e in events[-100:]]

    @app.get("/api/capsules")
    def list_capsules() -> list[dict[str, Any]]:
        return [c.model_dump(mode="json") for c in state.workspace.store.list_capsules()]

    @app.get("/api/capsules/{capsule_id}")
    def get_capsule(capsule_id: str) -> dict[str, Any]:
        cap = state.workspace.store.get_capsule(capsule_id)
        snap = state.workspace.store.get_snapshot(cap.source_canvas_id, cap.source_version)
        return {
            "capsule": cap.model_dump(mode="json"),
            "snapshot": snap.model_dump(mode="json"),
        }

    @app.post("/api/capsules/{capsule_id}/expand")
    def expand_capsule(capsule_id: str, req: ExpandCapsuleRequest) -> dict[str, Any]:
        ws = state.workspace
        if req.actor_id == "human":
            cap = ws.store.get_capsule(capsule_id)
            if not ws.scope.has_role("human", cap.source_canvas_id, "read"):
                ws.scope.grant("human", cap.source_canvas_id, "read")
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
        raw = await file.read()
        if len(raw) > 25 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Artifact exceeds 25MB limit")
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
        headers = {"X-Content-Type-Options": "nosniff"}
        if candidate.suffix.lower() in {".html", ".htm"}:
            headers["Content-Security-Policy"] = "sandbox allow-scripts"
        return FileResponse(candidate, media_type=mime, headers=headers)

    @app.post("/api/attachments/code-preview")
    def preview_code_attachment(req: CodePreviewRequest) -> dict[str, Any]:
        preview = read_code_ref_preview(
            req.uri,
            line_start=req.line_start,
            line_end=req.line_end,
            base_dir=state.workspace_dir,
        )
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

    @app.get("/api/corpus/documents/{doc_id}")
    def get_document_detail(doc_id: str) -> dict[str, Any]:
        doc = state.workspace.store.get_document(doc_id)
        chunks = state.workspace.store.list_doc_chunks(doc_id)
        return {
            "document": doc.model_dump(mode="json"),
            "chunks": [c.model_dump(mode="json") for c in chunks],
        }

    @app.post("/api/corpus/upload")
    async def upload_document(file: Annotated[UploadFile, File()]) -> dict[str, Any]:
        filename = file.filename or "document.txt"
        raw = await file.read()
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

    @app.post("/api/corpus/arxiv")
    async def fetch_arxiv_document(req: IngestArxivRequest) -> dict[str, Any]:
        corpus_dir = state.workspace_dir / "corpus"
        try:
            doc, chunks = await asyncio.to_thread(
                ingest_arxiv,
                state.workspace.store,
                corpus_dir,
                req.arxiv_id,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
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
            embedder = _try_get_hybrid_embedder(state.workspace_dir)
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

    @app.get("/api/models")
    def list_models(provider: str = "magpie") -> dict[str, Any]:
        if provider not in state.gateway.providers:
            raise HTTPException(status_code=404, detail=f"Unknown provider '{provider}'")
        discovered = state.gateway.discover_models(provider)
        return {
            "provider": provider,
            "models": [m.model_dump(mode="json") for m in discovered.values()],
        }

    @app.post("/api/canvases/{canvas_id}/agent/run")
    async def run_agent_on_canvas(canvas_id: str, req: AgentRunRequest) -> dict[str, Any]:
        ws = state.workspace
        ws.scope.grant(req.actor_id, canvas_id, "admin")
        for cvs in ws.store.list_canvases():
            if not ws.scope.has_role(req.actor_id, cvs.id, "read"):
                ws.scope.grant(req.actor_id, cvs.id, "read")

        def _exec() -> dict[str, Any]:
            client, profile = state.gateway.resolve(
                req.model,
                provider_name=req.provider,
                reasoning_effort=req.reasoning_effort,
            )
            backend = MemCanvasBackend(ws)
            runtime = AgentRuntime(
                backend,
                client,
                input_cost_per_1m=profile.pricing.input_per_1m,
                output_cost_per_1m=profile.pricing.output_per_1m,
                cache_read_cost_per_1m=profile.pricing.cache_read_per_1m,
            )
            run_res = runtime.run_task(
                agent_id=req.actor_id,
                task_state=TaskState(
                    task_id=f"ui_{canvas_id}",
                    canvas_id=canvas_id,
                    query=req.query or req.prompt,
                ),
                task_prompt=req.prompt,
                working_budget=req.working_budget,
                max_steps=req.max_steps,
            )
            return run_res.model_dump(mode="json")

        return await asyncio.to_thread(_exec)

    @app.post("/api/canvases/{canvas_id}/agent/runs")
    async def start_async_agent_run(canvas_id: str, req: AgentRunRequest) -> dict[str, Any]:
        """Launch a non-blocking async agent run with HITL & cancellation support."""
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
        )
        return {"run_id": run_id, "status": "running"}

    @app.post("/api/canvases/{canvas_id}/agent/stream")
    async def stream_agent_run(canvas_id: str, req: AgentRunRequest) -> StreamingResponse:
        """Start an async agent run and stream AgentEvents live over Server-Sent Events (SSE)."""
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
        )

        async def _event_generator() -> AsyncIterator[str]:
            async for event in state.run_manager.subscribe(run_id):
                data = json.dumps(event.model_dump(mode="json"), ensure_ascii=False)
                yield f"event: {event.event_type}\ndata: {data}\n\n"

        return StreamingResponse(
            _event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/canvases/{canvas_id}/agent/runs")
    def list_canvas_agent_runs(canvas_id: str, limit: int = 20) -> list[dict[str, Any]]:
        runs = state.workspace.runs.list_runs(canvas_id=canvas_id, limit=limit)
        return [r.model_dump(mode="json") for r in runs]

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
        )
        if not resolved:
            raise HTTPException(
                status_code=404,
                detail=f"No pending approval '{req.approval_id}' for run '{run_id}'",
            )
        return {"run_id": run_id, "approval_id": req.approval_id, "approved": req.approved}

    # ------------------------------------------------------------------
    # Real-Time WebSocket Event Stream
    # ------------------------------------------------------------------

    @app.websocket("/ws/events")
    async def ws_events(websocket: WebSocket, token: str | None = None) -> None:
        if state.auth_token and token != state.auth_token:
            await websocket.close(code=4401)
            return
        await state.hub.connect(websocket)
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
