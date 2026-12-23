from __future__ import annotations

import uuid
from typing import Any

from memcanvas.domain.errors import InvalidReferenceError
from memcanvas.domain.models import Attachment, NodeRef
from memcanvas.engine.artifacts import (
    default_allowed_code_roots,
    hydrate_code_ref_attachment,
)
from memcanvas.engine.lint import _default_base_dir, run_epistemic_lint
from memcanvas.workspace import MemCanvasWorkspace


def _resolve_ref(
    raw_ref: str,
    canvas_id: str,
    temp_map: dict[str, str],
) -> str:
    """Resolve '$temp_id', bare 'node_id', 'canvas:node', or canonical '<canvas>@HEAD:<node>'."""
    cleaned = raw_ref.strip()
    if cleaned in temp_map:
        return NodeRef(canvas_id=canvas_id, node_id=temp_map[cleaned]).to_uri()
    if f"${cleaned}" in temp_map:
        return NodeRef(canvas_id=canvas_id, node_id=temp_map[f"${cleaned}"]).to_uri()
    stripped = cleaned.lstrip("$")
    if stripped and stripped in temp_map:
        return NodeRef(canvas_id=canvas_id, node_id=temp_map[stripped]).to_uri()
    if "@" in cleaned and ":" in cleaned:
        return cleaned
    if ":" in cleaned:
        cid, nid = cleaned.split(":", 1)
        return NodeRef(canvas_id=cid, node_id=nid).to_uri()
    return NodeRef(canvas_id=canvas_id, node_id=cleaned).to_uri()


def create_canvas(
    workspace: MemCanvasWorkspace, agent_id: str, args: dict[str, Any]
) -> dict[str, Any]:
    cvs = workspace.canvas.create_canvas(
        agent_id,
        title=str(args["title"]),
        canvas_id=args.get("canvas_id"),
        description=str(args.get("description", "")),
    )
    if agent_id != "human":
        workspace.scope.grant("human", cvs.id, "admin")
    return {
        "canvas_id": cvs.id,
        "title": cvs.title,
        "working_rev": cvs.working_rev,
    }


def mutate_graph(
    workspace: MemCanvasWorkspace, agent_id: str, args: dict[str, Any]
) -> dict[str, Any]:
    canvas_id = str(args["canvas_id"])
    cvs = workspace.canvas.get_canvas(agent_id, canvas_id)
    expected_rev = (
        int(args["expected_rev"]) if args.get("expected_rev") is not None else cvs.working_rev
    )

    raw_nodes = list(args.get("upsert_nodes") or [])
    raw_edges = list(args.get("link_edges") or [])
    archive_ids = [str(x) for x in args.get("archive_node_ids") or []]

    current_nodes = {n.id: n for n in workspace.canvas.list_working_nodes(agent_id, canvas_id)}
    active_by_kind_title = {
        (n.kind, n.title.strip().lower()): n
        for n in current_nodes.values()
        if n.status != "archived"
    }
    base_dir = _default_base_dir(workspace)

    temp_id_map: dict[str, str] = {}
    batch_nodes: list[dict[str, Any]] = []
    created_node_ids: list[str] = []
    updated_node_ids: list[str] = []
    for item in raw_nodes:
        temp_id = item.get("temp_id")
        explicit_id = item.get("node_id")
        existing = current_nodes.get(str(explicit_id)) if explicit_id else None
        title = item.get("title") or (existing.title if existing else None)
        item_kind = item.get("kind") or (existing.kind if existing else None)
        if not title or not item_kind:
            raise InvalidReferenceError("New nodes require both kind and title.")
        item_title = str(title)
        if explicit_id:
            node_id = str(explicit_id)
        else:
            dup = active_by_kind_title.get((item_kind, item_title.strip().lower()))
            node_id = dup.id if dup is not None else f"n_{uuid.uuid4().hex[:8]}"
        if isinstance(temp_id, str) and temp_id.strip():
            tkey = temp_id.strip()
            temp_id_map[tkey] = node_id
            if tkey.startswith("$"):
                temp_id_map.setdefault(tkey[1:], node_id)
        existing = current_nodes.get(node_id)
        if existing is not None and existing.status != "archived":
            updated_node_ids.append(node_id)
        else:
            created_node_ids.append(node_id)
        if "attachments" in item and item["attachments"] is not None:
            allowed_roots = default_allowed_code_roots(base_dir)
            hydrated_atts = [
                hydrate_code_ref_attachment(
                    a if isinstance(a, Attachment) else Attachment.model_validate(a),
                    base_dir=base_dir,
                    allowed_roots=allowed_roots,
                )
                for a in item["attachments"]
            ]
        elif existing is not None:
            hydrated_atts = existing.attachments
        else:
            hydrated_atts = []
        progress = (
            item["progress"]
            if "progress" in item
            else (existing.progress if existing is not None else None)
        )
        content = (
            str(item["content"])
            if "content" in item and item["content"] is not None
            else (existing.content if existing is not None else "")
        )
        source_ref = (
            item["source_ref"]
            if "source_ref" in item
            else (existing.source_ref if existing is not None else None)
        )
        merged_metadata: dict[str, Any] = dict(existing.metadata) if existing is not None else {}
        if "metadata" in item and isinstance(item["metadata"], dict):
            merged_metadata.update(item["metadata"])
        if "zone" in item:
            raw_zone = item["zone"]
            if raw_zone in {"entry", "core", "external", "crosscutting"}:
                merged_metadata["zone"] = raw_zone
            else:
                merged_metadata.pop("zone", None)
        if "extension_point" in item:
            raw_ext = item["extension_point"]
            if raw_ext:
                merged_metadata["extension_point"] = raw_ext
            else:
                merged_metadata.pop("extension_point", None)
        batch_nodes.append(
            {
                "node_id": node_id,
                "kind": item_kind,
                "title": item_title,
                "content": content,
                "source_ref": source_ref,
                "status": item.get("status", existing.status if existing else "active"),
                "progress": progress,
                "attachments": hydrated_atts,
                "metadata": merged_metadata,
            }
        )

    archived_ids_done: list[str] = []
    for aid in archive_ids:
        if aid in current_nodes:
            existing = current_nodes[aid]
            batch_nodes.append(
                {
                    "node_id": existing.id,
                    "kind": existing.kind,
                    "title": existing.title,
                    "content": existing.content,
                    "source_ref": existing.source_ref,
                    "status": "archived",
                    "progress": existing.progress,
                    "attachments": existing.attachments,
                    "metadata": existing.metadata,
                }
            )
            archived_ids_done.append(existing.id)

    resolved_links = [
        {
            "src_ref": _resolve_ref(str(e["src"]), canvas_id, temp_id_map),
            "dst_ref": _resolve_ref(str(e["dst"]), canvas_id, temp_id_map),
            "relation": str(e["relation"]),
            "rationale": str(e.get("rationale", "")),
        }
        for e in raw_edges
    ]

    saved_nodes, saved_edges, cur_rev = workspace.canvas.mutate_graph_batch(
        agent_id,
        canvas_id,
        expected_rev=expected_rev,
        nodes=batch_nodes,
        links=resolved_links,
    )
    created_ids = [n.id for n in saved_nodes if n.id not in archived_ids_done]
    edge_ids = [e.id for e in saved_edges]

    lint_summary = run_epistemic_lint(workspace, agent_id, canvas_id)
    return {
        "canvas_id": canvas_id,
        "working_rev": cur_rev,
        "node_ids": created_ids,
        "created_node_ids": created_node_ids,
        "updated_node_ids": updated_node_ids,
        "temp_id_map": temp_id_map,
        "edge_ids": edge_ids,
        "archived_node_ids": archived_ids_done,
        "epistemic_warning_count": sum(
            1 for f in lint_summary["findings"] if f["severity"] == "warning"
        ),
        "epistemic_hints": [f["message"] for f in lint_summary["findings"][:4]],
    }
