from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Literal

from fastapi import (
    APIRouter,
    Response,
)
from fastapi.responses import JSONResponse
from memcanvas.engine.export_backup import export_canvas_markdown
from memcanvas.engine.repo_sync import (
    analyze_canvas_drift,
    init_canvas_from_repo,
    refresh_canvas_code_refs,
    trace_bound_canvas_node_impact,
)

from memcanvas_server.contracts import artifacts, memory, modules, workspace
from memcanvas_server.contracts import canvas as canvas_schema
from memcanvas_server.orchestration.memory_cycle import (
    GenerateCandidatesRequest,
    ReviewCandidateRequest,
    compare_memory_version,
    generate_memory_candidates,
    list_memory_candidates,
    module_index,
    review_memory_candidate,
    worktree_candidate_impact,
)
from memcanvas_server.routers.common import (
    _ensure_canvas_role,
    _try_get_hybrid_embedder,
)
from memcanvas_server.schemas import (
    CreateCanvasRequest,
    ExpandCapsuleRequest,
    InitFromRepoRequest,
    ProposeMemoryRequest,
    ReviewProposalRequest,
    SyncDriftRequest,
    TraceImpactRequest,
)
from memcanvas_server.state import ServerState

from . import canvas, corpus, memory_governance, memory_items, snapshots


def router(state: ServerState, workspace_change_lock: asyncio.Lock) -> APIRouter:
    api = APIRouter()
    api.include_router(memory_governance.router(state))
    api.include_router(memory_items.router(state))
    api.include_router(canvas.router(state))
    api.include_router(snapshots.router(state))
    api.include_router(corpus.router(state))

    @api.get(
        "/api/canvases",
        response_model=None,
        responses={200: {"model": list[workspace.CanvasModel]}},
    )
    def list_canvases() -> list[dict[str, Any]]:
        return [c.model_dump(mode="json") for c in state.workspace.store.list_canvases()]

    @api.get(
        "/api/canvases/{canvas_id}/export",
        response_model=None,
        responses={200: {"model": artifacts.CanvasMarkdownExport}},
    )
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
            exported["markdown"],
            media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @api.post(
        "/api/canvases", response_model=None, responses={200: {"model": workspace.CanvasModel}}
    )
    def create_canvas(req: CreateCanvasRequest) -> dict[str, Any]:
        cvs = state.workspace.canvas.create_canvas(
            req.actor_id,
            req.title,
            canvas_id=req.canvas_id,
            description=req.description,
        )
        return cvs.model_dump(mode="json")

    @api.post(
        "/api/canvases/init-from-repo",
        response_model=None,
        responses={200: {"model": workspace.InitFromRepoResponse}},
    )
    def init_from_repo(req: InitFromRepoRequest) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            if req.canvas_id is not None:
                _ensure_canvas_role(ws, req.actor_id, req.canvas_id, "admin")
            return init_canvas_from_repo(ws, directory, **req.model_dump())

    @api.post(
        "/api/canvases/{canvas_id}/sync-drift",
        response_model=None,
        responses={200: {"model": workspace.DriftReport | workspace.RefreshFingerprintsResponse}},
    )
    def sync_drift(canvas_id: str, req: SyncDriftRequest) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            if req.action == "analyze":
                _ensure_canvas_role(ws, req.actor_id, canvas_id, "read")
                return analyze_canvas_drift(
                    ws,
                    directory,
                    req.actor_id,
                    canvas_id,
                    base_ref=req.base_ref,
                    head_ref=req.head_ref,
                    changed_files=req.changed_files,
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

    @api.get(
        "/api/canvases/{canvas_id}/modules",
        response_model=None,
        responses={200: {"model": modules.ModuleIndexResponse}},
    )
    def get_canvas_modules(canvas_id: str) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            return module_index(ws, directory, canvas_id, refresh_static=False)

    @api.post(
        "/api/canvases/{canvas_id}/modules/refresh",
        response_model=None,
        responses={200: {"model": modules.ModuleIndexResponse}},
    )
    def refresh_canvas_modules(canvas_id: str) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            return module_index(ws, directory, canvas_id, refresh_static=True)

    @api.get(
        "/api/canvases/{canvas_id}/memory-version-compare",
        response_model=None,
        responses={200: {"model": modules.MemoryVersionCompareResponse}},
    )
    def get_memory_version_compare(
        canvas_id: str,
        node_id: str,
        snapshot_version: int | None = None,
        attempt_id: str | None = None,
    ) -> dict[str, Any]:
        return compare_memory_version(
            state.workspace,
            canvas_id,
            node_id=node_id,
            snapshot_version=snapshot_version,
            attempt_id=attempt_id,
        )

    @api.get("/api/canvases/{canvas_id}/worktree-impact")
    def get_worktree_candidate_impact(canvas_id: str, checkout_id: str) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            return worktree_candidate_impact(ws, directory, canvas_id, checkout_id)

    @api.post(
        "/api/tasks/{task_id}/memory-candidates/generate",
        response_model=None,
        responses={200: {"model": list[modules.MemoryCandidateRecord]}},
    )
    async def api_generate_memory_candidates(
        task_id: str, req: GenerateCandidatesRequest | None = None
    ) -> list[dict[str, Any]]:
        async with workspace_change_lock:
            created = generate_memory_candidates(
                state.workspace, state.project_dir, task_id, req or GenerateCandidatesRequest()
            )

            if created:
                state.hub.publish_raw(
                    {
                        "event_type": "bot.updated",
                        "canvas_id": created[0]["canvas_id"],
                        "payload": {},
                    }
                )
            return created

    @api.get(
        "/api/canvases/{canvas_id}/memory-candidates",
        response_model=None,
        responses={200: {"model": list[modules.MemoryCandidateRecord]}},
    )
    def api_list_memory_candidates(
        canvas_id: str, task_id: str | None = None
    ) -> list[dict[str, Any]]:
        return list_memory_candidates(state.workspace, canvas_id, task_id=task_id)

    @api.post("/api/canvases/{canvas_id}/memory-candidates/{candidate_id}/review")
    async def api_review_memory_candidate(
        canvas_id: str, candidate_id: str, req: ReviewCandidateRequest
    ) -> dict[str, Any]:
        async with workspace_change_lock:
            result = review_memory_candidate(
                state.workspace, state.project_dir, canvas_id, candidate_id, req
            )
            state.hub.publish_raw(
                {
                    "event_type": "memory.candidate_reviewed",
                    "canvas_id": canvas_id,
                    "payload": {"candidate_id": candidate_id},
                }
            )
            return result

    @api.get(
        "/api/canvases/{canvas_id}/proposals",
        response_model=None,
        responses={200: {"model": memory.ProposalList}},
    )
    def list_canvas_proposals(canvas_id: str, actor_id: str = "human") -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, actor_id, canvas_id, "read")
        proposals = ws.service.list_proposals(actor_id, canvas_id)
        return {
            "canvas_id": canvas_id,
            "proposals": [p.model_dump(mode="json") for p in proposals],
        }

    @api.post("/api/canvases/{canvas_id}/proposals")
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

    @api.post("/api/canvases/{canvas_id}/proposals/{proposal_id}/review")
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

    @api.get(
        "/api/canvases/{canvas_id}/maintenance",
        response_model=None,
        responses={200: {"model": memory.MemoryMaintenanceReport}},
    )
    def canvas_maintenance(canvas_id: str, actor_id: str = "human") -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            _ensure_canvas_role(ws, actor_id, canvas_id, "read")
            report = ws.service.maintenance_report(actor_id, canvas_id, base_dir=directory)
            return report.model_dump(mode="json")

    @api.post(
        "/api/canvases/{canvas_id}/trace-impact",
        response_model=None,
        responses={200: {"model": artifacts.TraceImpactResult}},
    )
    def trace_impact(canvas_id: str, req: TraceImpactRequest) -> dict[str, Any]:
        """Compute intra-canvas downstream node impact plus cross-canvas capsule cascade."""
        with state.repo_workspace() as (ws, directory):
            _ensure_canvas_role(ws, req.actor_id, canvas_id, "read")
            nodes = ws.canvas.list_working_nodes(req.actor_id, canvas_id)
            edges = ws.canvas.list_working_edges(req.actor_id, canvas_id)
            affected_canvases = ws.composition.trace_impact(
                canvas_id,
                include_source=req.include_source_canvas,
            )
            impact = trace_bound_canvas_node_impact(directory, nodes, edges, canvas_id, req.node_id)
            titles = {n.id: n.title for n in nodes if n.status == "active"}
            code = {i["node_id"]: i for i in impact["code_impact"]}
            return {
                "source_canvas_id": canvas_id,
                "source_node_id": req.node_id,
                "affected_canvas_ids": ws.scope.accessible_canvas_ids(
                    req.actor_id, affected_canvases
                ),
                **impact,
                "targets": [
                    {
                        "node_id": key,
                        "title": titles[key],
                        "reason": "code_import" if key in code else "graph",
                        "code": code.get(key),
                    }
                    for key in impact["affected_node_ids"]
                    if key in titles
                ],
            }

    @api.get("/api/canvases/{canvas_id}/events")
    def list_canvas_events(canvas_id: str, since_seq: int = 0) -> list[dict[str, Any]]:
        events = state.workspace.store.list_events(canvas_id=canvas_id, since_seq=since_seq)
        return [e.model_dump(mode="json") for e in events[-100:]]

    @api.get(
        "/api/capsules",
        response_model=None,
        responses={200: {"model": list[canvas_schema.CapsuleModel]}},
    )
    def list_capsules() -> list[dict[str, Any]]:
        return [c.model_dump(mode="json") for c in state.workspace.store.list_capsules()]

    @api.post(
        "/api/capsules/{capsule_id}/expand",
        response_model=None,
        responses={200: {"model": canvas_schema.ExpandResult}},
    )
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

    return api
