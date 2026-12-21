from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter
from memcanvas.domain.errors import (
    InvalidReferenceError,
    NotFoundError,
)
from memcanvas.domain.models import (
    Capsule,
    Node,
    NodeRef,
    NodeViewState,
)
from memcanvas.engine.artifacts import hydrate_code_ref_attachment
from memcanvas.engine.lint import run_epistemic_lint
from memcanvas.workspace import MemCanvasWorkspace

from memcanvas_server.contracts import canvas, workspace
from memcanvas_server.routers.common import _ensure_canvas_role
from memcanvas_server.schemas import (
    AddAttachmentRequest,
    LinkEdgesRequest,
    SaveViewStateRequest,
    UpdateEdgeRequest,
    UpsertNodeRequest,
)
from memcanvas_server.state import ServerState


def router(state: ServerState) -> APIRouter:
    api = APIRouter()

    @api.delete("/api/canvases/{canvas_id}")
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

    @api.get(
        "/api/canvases/{canvas_id}",
        response_model=None,
        responses={200: {"model": canvas.CanvasDetailResponse}},
    )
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

    @api.post("/api/canvases/{canvas_id}/nodes")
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
                    a, base_dir=state.project_dir, allowed_roots=allowed_roots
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

    @api.post("/api/canvases/{canvas_id}/nodes/{node_id}/attachments")
    def attach_node_artifact(
        canvas_id: str,
        node_id: str,
        req: AddAttachmentRequest,
    ) -> dict[str, Any]:
        ws = state.workspace
        _ensure_canvas_role(ws, req.actor_id, canvas_id, "write")
        hydrated = hydrate_code_ref_attachment(
            req.attachment,
            base_dir=state.project_dir,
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

    @api.delete("/api/canvases/{canvas_id}/nodes/{node_id}/attachments/{attachment_id}")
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

    @api.get(
        "/api/canvases/{canvas_id}/lint",
        response_model=None,
        responses={200: {"model": workspace.CanvasLintResponse}},
    )
    def lint_canvas_live(canvas_id: str, actor_id: str = "human") -> dict[str, Any]:
        """Run zero-LLM deterministic architecture/epistemic & code_ref drift diagnostics."""
        with state.repo_workspace() as (ws, directory):
            _ensure_canvas_role(ws, actor_id, canvas_id, "read")
            return run_epistemic_lint(ws, actor_id, canvas_id, base_dir=directory)

    @api.post("/api/canvases/{canvas_id}/edges")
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

    @api.patch("/api/canvases/{canvas_id}/edges/{edge_id}")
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

    @api.delete("/api/canvases/{canvas_id}/edges/{edge_id}")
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

    @api.put("/api/canvases/{canvas_id}/view-state")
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

    return api
