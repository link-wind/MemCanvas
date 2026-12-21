from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from memcanvas.domain.models import NodeRef
from memcanvas.engine.artifacts import (
    check_code_ref_drift,
    default_allowed_code_roots,
)
from memcanvas.engine.compaction import analyze_canvas_compaction
from memcanvas.engine.edge_audit import audit_edges
from memcanvas.workspace import MemCanvasWorkspace

_NODE_CITATION_RE = re.compile(r"\[([a-z][a-z0-9]*_[A-Za-z0-9_-]{3,})\](?!\()")
_BULLET_LINE_RE = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S+")


def _default_base_dir(workspace: MemCanvasWorkspace) -> Path | None:
    db_path = getattr(workspace.store, "db_path", ":memory:")
    if db_path and db_path != ":memory:":
        from memcanvas.storage.project_repo import current_project, project_directory
        return project_directory(Path(db_path).resolve().parent, current_project.get())
    return None


def run_epistemic_lint(
    workspace: MemCanvasWorkspace,
    actor_id: str,
    canvas_id: str,
    *,
    base_dir: Path | None = None,
    visible_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Zero-LLM deterministic audit checking grounding, support, caveats, and code_ref drift."""
    all_working_nodes = workspace.canvas.list_working_nodes(actor_id, canvas_id)
    nodes = [n for n in all_working_nodes if n.status != "archived"]
    archived_node_ids = {n.id for n in all_working_nodes if n.status == "archived"}
    edges = [
        e for e in workspace.canvas.list_working_edges(actor_id, canvas_id) if e.status == "active"
    ]
    if visible_ids is not None:
        # Overview lint messages include node titles, excerpts and file names.
        nodes = [n for n in nodes if n.id in visible_ids]
        edges = workspace.store.context_edges(canvas_id, visible_ids)
    nodes_by_id = {n.id: n for n in nodes}
    all_workspace_active_ids: set[str] = set(nodes_by_id)
    all_workspace_archived_ids: set[str] = set(archived_node_ids)
    for other_canvas in workspace.store.list_canvases():
        if other_canvas.id == canvas_id:
            continue
        for other_node in workspace.store.list_working_nodes(other_canvas.id):
            if other_node.status == "archived":
                all_workspace_archived_ids.add(other_node.id)
            else:
                all_workspace_active_ids.add(other_node.id)
    resolved_base = base_dir if base_dir is not None else _default_base_dir(workspace)
    allowed_code_roots = default_allowed_code_roots(resolved_base)

    incoming_by_dst, outgoing_by_src, connected_node_ids, findings = audit_edges(
        workspace, actor_id, canvas_id, nodes_by_id, edges, nodes
    )
    has_hierarchy = any(n.kind == "capsule" for n in nodes) or len(nodes) >= 4
    latest_capsule_by_canvas: dict[str, Any] = {}
    for cap in workspace.store.list_capsules():
        prev = latest_capsule_by_canvas.get(cap.source_canvas_id)
        if prev is None or cap.source_version > prev.source_version:
            latest_capsule_by_canvas[cap.source_canvas_id] = cap

    stale_artifact_node_ids: list[str] = []
    for node in nodes:
        if node.kind == "capsule":
            src_cid = node.metadata.get("source_canvas_id")
            cur_ver = node.metadata.get("source_version")
            latest_cap = latest_capsule_by_canvas.get(src_cid) if isinstance(src_cid, str) else None
            if (
                latest_cap is not None
                and isinstance(cur_ver, int)
                and latest_cap.source_version > cur_ver
            ):
                findings.append(
                    {
                        "code": "STALE_CAPSULE_IMPORT",
                        "severity": "warning",
                        "node_id": node.id,
                        "capsule_id": node.metadata.get("capsule_id"),
                        "source_canvas_id": src_cid,
                        "current_version": cur_ver,
                        "latest_version": latest_cap.source_version,
                        "latest_capsule_id": latest_cap.id,
                        "message": (
                            f"Mounted capsule '{node.title}' is pinned at @v{cur_ver}, "
                            f"while '{src_cid}' has newer capsule @v{latest_cap.source_version} "
                            f"({latest_cap.id}). Upgrade in-place via import_capsule."
                        ),
                    }
                )

        if len(nodes) >= 2 and node.id not in connected_node_ids:
            findings.append(
                {
                    "code": "ISOLATED_NODE",
                    "severity": "warning",
                    "node_id": node.id,
                    "message": (
                        f"Node '{node.id}' ({node.title}) has no active edges on canvas "
                        f"'{canvas_id}'. Link it to related modules/decisions or archive it."
                    ),
                }
            )

        seen_stale_citations: set[str] = set()
        for cited_id in _NODE_CITATION_RE.findall(node.content):
            if cited_id in seen_stale_citations:
                continue
            is_archived = cited_id in all_workspace_archived_ids
            is_missing_internal = cited_id not in all_workspace_active_ids and cited_id.startswith(
                ("n_", "art_", "m_", "dec_", "ev_", "cap_", "capnode_", "arch_")
            )
            if is_archived or is_missing_internal:
                seen_stale_citations.add(cited_id)
                findings.append(
                    {
                        "code": "STALE_NODE_CITATION",
                        "severity": "warning",
                        "node_id": node.id,
                        "cited_node_id": cited_id,
                        "message": (
                            f"Node '{node.id}' ({node.title}) cites [{cited_id}] which is "
                            "archived or no longer active. Update or remove the stale citation."
                        ),
                    }
                )
        if node.source_ref and ("@HEAD:" in node.source_ref or "@v" in node.source_ref):
            try:
                src_ref = NodeRef.parse(node.source_ref)
                ref_stale = src_ref.node_id in all_workspace_archived_ids or (
                    src_ref.canvas_id == canvas_id and src_ref.node_id not in nodes_by_id
                )
                if ref_stale and src_ref.node_id not in seen_stale_citations:
                    findings.append(
                        {
                            "code": "STALE_NODE_CITATION",
                            "severity": "warning",
                            "node_id": node.id,
                            "cited_node_id": src_ref.node_id,
                            "message": (
                                f"Node '{node.id}' ({node.title}) has stale source_ref "
                                f"'{node.source_ref}' pointing to an archived or missing node."
                            ),
                        }
                    )
            except Exception:
                pass

        if has_hierarchy and node.kind == "module":
            bullet_count = len(_BULLET_LINE_RE.findall(node.content))
            non_empty_lines = [ln for ln in node.content.splitlines() if ln.strip()]
            if bullet_count >= 5 or (len(non_empty_lines) >= 6 and len(node.content) > 360):
                findings.append(
                    {
                        "code": "OVERLOADED_MODULE",
                        "severity": "info",
                        "node_id": node.id,
                        "message": (
                            f"Module '{node.id}' ({node.title}) lists "
                            f"{max(bullet_count, len(non_empty_lines))} sub-responsibilities "
                            "while this canvas already uses hierarchical layout. Consider "
                            "decomposing it into its own sub-canvas Capsule for balanced depth."
                        ),
                    }
                )

        if node.kind == "evidence" and not node.source_ref and not node.attachments:
            findings.append(
                {
                    "code": "UNGROUNDED_EVIDENCE",
                    "severity": "info",
                    "node_id": node.id,
                    "message": (
                        f"Evidence '{node.id}' ({node.title}) has no source_ref "
                        "or attachment anchor."
                    ),
                }
            )
        if node.kind in {"claim", "decision"}:
            inc = incoming_by_dst.get(node.id, [])
            out = outgoing_by_src.get(node.id, [])
            has_support = any(
                rel in {"supports", "depends_on", "implements"} for _, rel in inc
            ) or any(rel in {"depends_on", "references", "cites"} for _, rel in out)
            if not has_support:
                findings.append(
                    {
                        "code": "UNSUPPORTED_CLAIM",
                        "severity": "warning",
                        "node_id": node.id,
                        "message": (
                            f"{node.kind.title()} '{node.id}' ({node.title}) has no linked "
                            "supporting evidence, reference, or dependency edge."
                        ),
                    }
                )
        for att in node.attachments:
            if att.type != "code_ref":
                continue
            drift = check_code_ref_drift(
                att,
                base_dir=resolved_base,
                allowed_roots=allowed_code_roots,
            )
            if drift["status"] == "stale":
                if node.id not in stale_artifact_node_ids:
                    stale_artifact_node_ids.append(node.id)
                findings.append(
                    {
                        "code": "STALE_CODE_REF",
                        "severity": "warning",
                        "node_id": node.id,
                        "attachment_id": att.id,
                        "uri": att.uri,
                        "message": (
                            f"Mounted code_ref '{att.title}' ({att.uri}) on node '{node.id}' "
                            "has drifted from its recorded SHA-256 fingerprint."
                        ),
                    }
                )
            elif drift["status"] == "missing":
                if node.id not in stale_artifact_node_ids:
                    stale_artifact_node_ids.append(node.id)
                findings.append(
                    {
                        "code": "MISSING_CODE_REF",
                        "severity": "warning",
                        "node_id": node.id,
                        "attachment_id": att.id,
                        "uri": att.uri,
                        "message": (
                            f"Mounted code_ref '{att.title}' ({att.uri}) on node '{node.id}' "
                            "could not be found on disk."
                        ),
                    }
                )

    # Merge cross-capsule L1/L2 composition findings (avoid duplicating STALE_CAPSULE_IMPORT).
    for comp_finding in workspace.composition.validator.validate_canvas(canvas_id):
        if comp_finding.code == "STALE_CAPSULE_IMPORT":
            continue
        findings.append(
            {
                "code": comp_finding.code,
                "tier": comp_finding.tier,
                "severity": comp_finding.severity,
                "node_id": comp_finding.node_ids[0] if comp_finding.node_ids else None,
                "node_ids": comp_finding.node_ids,
                "capsule_ids": comp_finding.capsule_ids,
                "message": comp_finding.message,
                "details": comp_finding.details,
            }
        )

    risk_edges = [e for e in edges if e.relation in {"contradicts", "qualifies", "supersedes"}]
    if nodes and not risk_edges:
        findings.append(
            {
                "code": "NO_CAVEAT_OR_COUNTEREVIDENCE",
                "severity": "warning",
                "node_id": None,
                "message": (
                    "Canvas has no 'contradicts', 'qualifies', or 'supersedes' edges yet. "
                    "Investigate limitations, boundary conditions, or counter-evidence."
                ),
            }
        )

    compaction = analyze_canvas_compaction(canvas_id, nodes, edges)
    if compaction["needs_compact"]:
        top_hint = ""
        if compaction["suggestions"]:
            first = compaction["suggestions"][0]
            top_hint = f" Top cluster '{first['suggested_title']}': {', '.join(first['node_ids'])}."
        findings.append(
            {
                "code": "CANVAS_NEEDS_COMPACT",
                "severity": "info",
                "node_id": None,
                "suggestions": compaction["suggestions"],
                "message": (
                    f"Canvas has {compaction['non_capsule_node_count']} active non-capsule nodes "
                    f"(threshold={compaction['threshold']}). Fold a cohesive subsystem into a "
                    f"sub-canvas Capsule via compact_subcanvas.{top_hint}"
                ),
            }
        )

    return {
        "canvas_id": canvas_id,
        "active_node_count": len(nodes),
        "active_edge_count": len(edges),
        "risk_edge_count": len(risk_edges),
        "grounded_evidence_count": sum(
            1 for n in nodes if n.kind == "evidence" and (bool(n.source_ref) or bool(n.attachments))
        ),
        "stale_artifact_node_ids": stale_artifact_node_ids,
        "compact_recommended": compaction["needs_compact"],
        "compaction_suggestions": compaction["suggestions"],
        "finding_count": len(findings),
        "findings": findings,
        "ready_to_pack": all(f["severity"] != "warning" for f in findings),
        "node_ids": list(nodes_by_id.keys()),
    }
