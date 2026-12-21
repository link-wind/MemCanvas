from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import (
    APIRouter,
    HTTPException,
)
from memcanvas.compiler import CompilerConfig
from memcanvas.domain.errors import NotFoundError
from memcanvas.domain.models import CanvasSnapshot
from memcanvas.engine.compaction import compact_subcanvas

from memcanvas_server.contracts import canvas, memory
from memcanvas_server.routers.common import (
    _ensure_canvas_role,
    _try_get_hybrid_embedder,
)
from memcanvas_server.schemas import (
    CompactSubcanvasRequest,
    CompileContextRequest,
    CreateSnapshotRequest,
    ImportCapsuleRequest,
    PackCanvasRequest,
    RouteCompileRequest,
    ValidateCompositionRequest,
)
from memcanvas_server.state import ServerState


def router(state: ServerState) -> APIRouter:
    api = APIRouter()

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

    @api.post("/api/canvases/{canvas_id}/snapshots")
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

    @api.get(
        "/api/canvases/{canvas_id}/snapshots",
        response_model=None,
        responses={200: {"model": list[canvas.CanvasSnapshotSummary]}},
    )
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

    @api.get(
        "/api/canvases/{canvas_id}/snapshots/{version}",
        response_model=None,
        responses={200: {"model": canvas.CanvasSnapshotDetail}},
    )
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

    @api.post("/api/canvases/{canvas_id}/pack")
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

    @api.post("/api/canvases/{canvas_id}/compact")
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

    @api.post("/api/canvases/{canvas_id}/import")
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

    @api.post(
        "/api/canvases/{canvas_id}/validate-composition",
        response_model=None,
        responses={200: {"model": memory.ValidateCompositionResponse}},
    )
    def validate_canvas_composition(
        canvas_id: str, req: ValidateCompositionRequest
    ) -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, req.actor_id, canvas_id, "read")
        reviewer = None
        errors = []
        if req.enable_semantic_review:
            if not req.coding_agent:
                raise HTTPException(422, "Choose a local agent for semantic review")
            from memcanvas_server.orchestration.cli_draft import (
                planner_command,
                planner_scope,
                run_prompt,
            )

            scope = planner_scope(state, req.coding_agent, "")
            try:
                command = planner_command(state, {"model_processing_scope": scope})
            except RuntimeError as exc:
                raise HTTPException(422, "Local agent unavailable") from exc

            def reviewer(capsules):
                prompt = (
                    "Review the supplied capsule contracts only. Do not call tools. "
                    "Report only conflicting statements between distinct capsule IDs. "
                    'Return JSON only: {"conflicts":[{"capsule_ids":["a","b"],'
                    '"message":"...","severity":"warning","statements":["..."],'
                    '"remediation":"..."}]}. Use an empty array if compatible.\n'
                    + json.dumps(capsules, ensure_ascii=False)
                )
                try:
                    raw = asyncio.run(run_prompt(command, prompt))
                    conflicts = json.loads(raw)["conflicts"]
                    if not isinstance(conflicts, list):
                        raise ValueError
                    return conflicts
                except Exception:
                    # The core validator tolerates unavailable optional reviewers.
                    # A user-requested review must not report a false clean result.
                    errors.append("Local agent failed to return a conflict report")
                    return []

        findings = ws.service.validate_composition(
            req.actor_id,
            canvas_id,
            enable_semantic_review=req.enable_semantic_review,
            semantic_reviewer=reviewer,
        )
        if errors:
            raise HTTPException(502, errors[0])
        return {
            "canvas_id": canvas_id,
            "semantic_review_enabled": req.enable_semantic_review,
            "finding_count": len(findings),
            "findings": [f.model_dump(mode="json") for f in findings],
        }

    @api.post(
        "/api/canvases/{canvas_id}/compile",
        response_model=None,
        responses={200: {"model": memory.CompiledContextResponse}},
    )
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

    @api.post("/api/workspace/route-compile")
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

    return api
