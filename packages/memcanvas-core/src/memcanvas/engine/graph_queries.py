from __future__ import annotations

from typing import Any

from memcanvas.domain.models import NodeRef
from memcanvas.engine.compaction import analyze_canvas_compaction
from memcanvas.engine.lint import _default_base_dir, run_epistemic_lint
from memcanvas.engine.repo_sync import trace_bound_canvas_node_impact
from memcanvas.workspace import MemCanvasWorkspace


def get_canvas_overview(
    workspace: MemCanvasWorkspace, agent_id: str, args: dict[str, Any]
) -> dict[str, Any]:
    accessible = set(workspace.scope.accessible_canvas_ids(agent_id))
    canvas_fields = {"id", "title"}
    canvas_fields.update({"description", "working_rev", "latest_version"})
    canvases = [
        canvas.model_dump(include=canvas_fields)
        for canvas in workspace.store.list_canvases()
        if canvas.id in accessible
    ]
    capsules = [
        {
            "id": cap.id,
            "source_canvas_id": cap.source_canvas_id,
            "source_version": cap.source_version,
            "purpose": cap.contract.purpose,
            "caveat_count": len(cap.system_caveat_refs),
        }
        for cap in workspace.store.list_capsules()
        if cap.source_canvas_id in accessible
    ]
    listing: dict[str, Any] = {"canvases": canvases, "available_capsules": capsules}
    if query := str(args.get("query") or "").strip():
        listing["search_hits"] = [
            {
                "node_ref": NodeRef(canvas_id=node.canvas_id, node_id=node.id).to_uri(),
                "title": node.title,
                "excerpt": node.content[:240],
            }
            for node, _score in workspace.canvas.search(agent_id, query, limit=8)
        ]
    if not args.get("canvas_id"):
        return listing

    canvas_id = str(args["canvas_id"])
    cvs = workspace.canvas.get_canvas(agent_id, canvas_id)
    nodes = workspace.store.context_nodes(canvas_id)
    nodes = [
        n
        for n in nodes
        if n.status == "active" or (args.get("include_proposed") and n.status == "proposed")
    ]
    edges = workspace.store.context_edges(canvas_id, {n.id for n in nodes})
    compaction = analyze_canvas_compaction(canvas_id, nodes, edges)
    if args.get("include_lint"):
        listing["lint"] = run_epistemic_lint(
            workspace, agent_id, canvas_id, visible_ids={n.id for n in nodes}
        )
    return {
        **listing,
        "canvas": {
            "id": cvs.id,
            "title": cvs.title,
            "description": cvs.description,
            "working_rev": cvs.working_rev,
            "latest_version": cvs.latest_version,
        },
        "compact_recommended": compaction["needs_compact"],
        "compaction_suggestions": compaction["suggestions"],
        "nodes": [
            {
                "id": n.id,
                "kind": n.kind,
                "title": n.title,
                "source_ref": n.source_ref,
                "status": n.status,
                "progress": n.progress,
                **{
                    key: n.metadata[key]
                    for key in ("zone", "extension_point")
                    if n.metadata.get(key)
                },
                "attachments": [
                    {
                        "id": a.id,
                        "type": a.type,
                        "title": a.title,
                        "uri": a.uri,
                        "line_start": a.line_start,
                        "line_end": a.line_end,
                        "sha256": a.sha256,
                    }
                    for a in n.attachments
                ],
            }
            for n in nodes
        ],
        "edges": [
            {
                "id": e.id,
                "src_ref": e.src_ref,
                "dst_ref": e.dst_ref,
                "relation": e.relation,
                "rationale": e.rationale,
            }
            for e in edges
            if e.status == "active"
        ],
    }


def trace_impact(
    workspace: MemCanvasWorkspace, agent_id: str, args: dict[str, Any]
) -> dict[str, Any]:
    canvas_id = str(args["canvas_id"])
    raw_node_id = args.get("node_id")
    node_id = str(raw_node_id) if raw_node_id else None
    nodes = workspace.canvas.list_working_nodes(agent_id, canvas_id)
    edges = workspace.canvas.list_working_edges(agent_id, canvas_id)
    affected_canvases = workspace.composition.trace_impact(canvas_id)
    return {
        "source_canvas_id": canvas_id,
        "source_node_id": node_id,
        "affected_canvas_ids": workspace.scope.accessible_canvas_ids(agent_id, affected_canvases),
        **trace_bound_canvas_node_impact(
            _default_base_dir(workspace), nodes, edges, canvas_id, node_id
        ),
    }
