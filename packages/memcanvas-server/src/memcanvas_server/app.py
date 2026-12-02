"""FastAPI application factory exposing REST API and real-time WebSocket EventBus."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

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
from fastapi.responses import JSONResponse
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
from memcanvas.domain.models import NodeViewState
from memcanvas.runtime import AgentRuntime, TaskState

from memcanvas_server.demo import seed_scientific_demo
from memcanvas_server.ingestion import ingest_arxiv, ingest_markdown_text, ingest_pdf_bytes
from memcanvas_server.schemas import (
    AgentRunRequest,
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
    UpsertNodeRequest,
)
from memcanvas_server.state import ServerState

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
        if state.auth_token and request.method != "OPTIONS" and request.url.path != "/api/health":
            expected = f"Bearer {state.auth_token}"
            if request.headers.get("Authorization") != expected:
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
    def seed_demo() -> dict[str, str]:
        return seed_scientific_demo(state.workspace)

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
        # Ensure human owner always has read access on locally opened workspaces.
        if actor_id == "human" and not ws.scope.has_role("human", canvas_id, "read"):
            ws.scope.grant("human", canvas_id, "admin")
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
        if req.actor_id == "human" and not ws.scope.has_role("human", canvas_id, "write"):
            ws.scope.grant("human", canvas_id, "admin")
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
            metadata=req.metadata,
        )
        return {"node": node.model_dump(mode="json"), "working_rev": new_rev}

    @app.post("/api/canvases/{canvas_id}/edges")
    def link_edges(canvas_id: str, req: LinkEdgesRequest) -> dict[str, Any]:
        ws = state.workspace
        if req.actor_id == "human" and not ws.scope.has_role("human", canvas_id, "write"):
            ws.scope.grant("human", canvas_id, "admin")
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
        hits = state.workspace.store.search_doc_chunks(
            req.query, doc_ids=req.doc_ids, limit=req.limit
        )
        return {
            "hits": [
                {
                    "document": d.model_dump(mode="json"),
                    "chunk": c.model_dump(mode="json"),
                    "source_ref": c.source_ref,
                    "score": round(score, 4),
                }
                for d, c, score in hits
            ]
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

    return app
