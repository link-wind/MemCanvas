"""Pluggable ToolRegistry & anti-RAG Epistemic Canvas Toolset for MemCanvas agents."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import networkx as nx

from memcanvas.domain.errors import InvalidReferenceError, MemCanvasError
from memcanvas.domain.models import Attachment, CompiledContext, NodeRef
from memcanvas.engine.artifacts import (
    check_code_ref_drift,
    default_allowed_code_roots,
    hydrate_code_ref_attachment,
)
from memcanvas.engine.canvas_engine import _DAG_EDGE_RELATIONS, semantic_edge_mismatch_reason
from memcanvas.engine.compaction import analyze_canvas_compaction, compact_subcanvas
from memcanvas.engine.composition import estimate_tokens
from memcanvas.engine.repo_sync import trace_bound_canvas_node_impact
from memcanvas.runtime.protocol import MemoryBackend, TaskState, ToolResult, ToolSpec
from memcanvas.workspace import MemCanvasWorkspace

_ALL_WRITABLE_NODE_KINDS = [
    "module",
    "artifact",
    "reference",
    "decision",
    "evidence",
    "claim",
    "question",
]
_ALL_EDGE_RELATIONS = [
    "depends_on",
    "implements",
    "references",
    "supports",
    "qualifies",
    "contradicts",
    "supersedes",
    "cites",
]
_ATTACHMENT_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "type": {
            "type": "string",
            "enum": ["image", "html", "code_ref", "repo", "url", "doc"],
        },
        "title": {"type": "string"},
        "uri": {"type": "string"},
        "mime_type": {"type": "string"},
        "line_start": {"type": "integer"},
        "line_end": {"type": "integer"},
        "sha256": {"type": "string"},
        "excerpt": {"type": "string"},
    },
    "required": ["type", "title", "uri"],
}

ToolCategory = Literal["memory", "epistemic", "acquisition", "interaction"]
ToolHandler = Callable[[str, dict[str, Any]], dict[str, Any]]


@dataclass(frozen=True)
class RegisteredTool:
    """Typed tool registration with mutating metadata for concurrency & HITL routing."""

    spec: ToolSpec
    handler: ToolHandler
    mutating: bool = False
    category: ToolCategory = "epistemic"


class ComposableBackend:
    """Wraps a base MemoryBackend with pluggable RegisteredTools."""

    def __init__(
        self,
        base: MemoryBackend,
        extra_tools: list[RegisteredTool] | None = None,
        *,
        base_mutating: frozenset[str] = frozenset(
            {"upsert_node", "link_nodes", "pack_canvas", "import_capsule"}
        ),
        read_only: bool = False,
        excluded_base_tools: frozenset[str] = frozenset(),
    ) -> None:
        self._base = base
        self.name = f"{base.name}+toolset"
        self._tools: dict[str, RegisteredTool] = {}
        self._excluded_base_tools = excluded_base_tools
        self._base_mutating = base_mutating - excluded_base_tools
        self._read_only = read_only
        for tool in extra_tools or []:
            self._tools[tool.spec.name] = tool

    def register(self, tool: RegisteredTool) -> None:
        self._tools[tool.spec.name] = tool

    def mutating_tool_names(self) -> frozenset[str]:
        extra_mut = {name for name, t in self._tools.items() if t.mutating}
        return self._base_mutating | frozenset(extra_mut)

    def compile_working_context(
        self,
        agent_id: str,
        task_state: TaskState,
        budget: int,
    ) -> CompiledContext:
        return self._base.compile_working_context(agent_id, task_state, budget)

    def get_tool_specs(self, agent_id: str) -> list[ToolSpec]:
        base_specs = [
            spec for spec in self._base.get_tool_specs(agent_id)
            if spec.name not in self._excluded_base_tools
        ]
        seen = {s.name for s in base_specs}
        merged = list(base_specs)
        for name, tool in self._tools.items():
            if name not in seen:
                merged.append(tool.spec)
                seen.add(name)
        if self._read_only:
            mutating = self.mutating_tool_names()
            merged = [s for s in merged if s.name not in mutating]
        return merged

    def execute_tool(
        self,
        agent_id: str,
        tool_name: str,
        args: dict[str, Any],
    ) -> ToolResult:
        if self._read_only and tool_name in self.mutating_tool_names():
            err = {
                "code": "READ_ONLY_MODE",
                "message": f"Tool '{tool_name}' is blocked in read-only safety mode.",
                "details": {},
            }
            return ToolResult(ok=False, error=err, token_cost=estimate_tokens(json.dumps(err)))
        registered = self._tools.get(tool_name)
        if registered is None and tool_name not in self._excluded_base_tools:
            return self._base.execute_tool(agent_id, tool_name, args)

        trace_id = f"tr_{uuid.uuid4().hex[:8]}"
        try:
            if registered is None:
                raise InvalidReferenceError(f"Tool {tool_name!r} is unavailable.")
            data = registered.handler(agent_id, args)
            cost = estimate_tokens(json.dumps(data, ensure_ascii=False))
            return ToolResult(ok=True, data=data, token_cost=cost, trace_id=trace_id)
        except MemCanvasError as exc:
            err = exc.to_dict()
            return ToolResult(
                ok=False,
                error=err,
                token_cost=estimate_tokens(json.dumps(err, ensure_ascii=False)),
                trace_id=trace_id,
            )
        except Exception as exc:
            err = {"code": "TOOL_EXECUTION_ERROR", "message": str(exc), "details": {}}
            return ToolResult(
                ok=False,
                error=err,
                token_cost=estimate_tokens(json.dumps(err, ensure_ascii=False)),
                trace_id=trace_id,
            )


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


_NODE_CITATION_RE = re.compile(r"\[([a-z][a-z0-9]*_[A-Za-z0-9_-]{3,})\](?!\()")
_BULLET_LINE_RE = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S+")


def _default_base_dir(workspace: MemCanvasWorkspace) -> Path | None:
    db_path = getattr(workspace.store, "db_path", ":memory:")
    if db_path and db_path != ":memory:":
        return Path(db_path).resolve().parent
    return None


def run_epistemic_lint(
    workspace: MemCanvasWorkspace,
    actor_id: str,
    canvas_id: str,
    *,
    base_dir: Path | None = None,
) -> dict[str, Any]:
    """Zero-LLM deterministic audit checking grounding, support, caveats, and code_ref drift."""
    all_working_nodes = workspace.canvas.list_working_nodes(actor_id, canvas_id)
    nodes = [n for n in all_working_nodes if n.status != "archived"]
    archived_node_ids = {n.id for n in all_working_nodes if n.status == "archived"}
    edges = [
        e
        for e in workspace.canvas.list_working_edges(actor_id, canvas_id)
        if e.status == "active"
    ]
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

    incoming_by_dst: dict[str, list[tuple[str, str]]] = {}
    outgoing_by_src: dict[str, list[tuple[str, str]]] = {}
    connected_node_ids: set[str] = set()
    findings: list[dict[str, Any]] = []
    seen_edge_keys: set[tuple[str, str, str]] = set()
    dag = nx.DiGraph()
    check_shortcuts = len(edges) >= 12 or len(edges) > max(8, int(len(nodes) * 1.8))
    dependency_ids: dict[tuple[str, str], str] = {}

    for e in edges:
        src = NodeRef.parse(e.src_ref)
        dst = NodeRef.parse(e.dst_ref)
        edge_key = (e.src_ref, e.dst_ref, str(e.relation))
        if edge_key in seen_edge_keys:
            findings.append(
                {
                    "code": "DUPLICATE_EDGE",
                    "severity": "warning",
                    "edge_id": e.id,
                    "message": (
                        f"Duplicate {e.relation} edge from '{e.src_ref}' to '{e.dst_ref}'."
                    ),
                }
            )
            continue
        seen_edge_keys.add(edge_key)

        if src.to_uri() == dst.to_uri():
            findings.append(
                {
                    "code": "SELF_LOOP_EDGE",
                    "severity": "warning",
                    "edge_id": e.id,
                    "node_id": src.node_id,
                    "message": f"Self-loop edge '{e.relation}' on '{src.node_id}'.",
                }
            )
            continue

        if src.canvas_id == canvas_id and src.node_id in nodes_by_id:
            connected_node_ids.add(src.node_id)
        if dst.canvas_id == canvas_id and dst.node_id in nodes_by_id:
            connected_node_ids.add(dst.node_id)

        if src.canvas_id != canvas_id or dst.canvas_id != canvas_id:
            src_node = (
                nodes_by_id.get(src.node_id)
                if src.canvas_id == canvas_id
                else None
            )
            dst_node = None
            if dst.canvas_id != canvas_id:
                try:
                    dst_node = workspace.canvas.read_node(
                        actor_id, e.dst_ref, via_canvas_id=canvas_id
                    )
                except Exception:
                    dst_node = None
            if src_node is not None and dst_node is not None:
                mismatch = semantic_edge_mismatch_reason(
                    src_node.kind, dst_node.kind, str(e.relation)
                )
                if mismatch:
                    findings.append(
                        {
                            "code": "SEMANTIC_RELATION_MISMATCH",
                            "severity": "warning",
                            "edge_id": e.id,
                            "node_id": src_node.id,
                            "message": (
                                f"Edge '{e.id}' ({src_node.id} --[{e.relation}]--> "
                                f"{dst_node.id}): {mismatch}"
                            ),
                        }
                    )
            continue

        if src.node_id not in nodes_by_id or dst.node_id not in nodes_by_id:
            findings.append(
                {
                    "code": "DANGLING_EDGE",
                    "severity": "warning",
                    "edge_id": e.id,
                    "message": (
                        f"Active edge '{e.id}' ({e.relation}) references archived or missing "
                        f"endpoint ({src.node_id} -> {dst.node_id})."
                    ),
                }
            )
            continue

        mismatch = semantic_edge_mismatch_reason(
            nodes_by_id[src.node_id].kind,
            nodes_by_id[dst.node_id].kind,
            str(e.relation),
        )
        if mismatch:
            findings.append(
                {
                    "code": "SEMANTIC_RELATION_MISMATCH",
                    "severity": "warning",
                    "edge_id": e.id,
                    "node_id": src.node_id,
                    "message": (
                        f"Edge '{e.id}' ({src.node_id} --[{e.relation}]--> {dst.node_id}): "
                        f"{mismatch}"
                    ),
                }
            )

        incoming_by_dst.setdefault(dst.node_id, []).append((src.node_id, e.relation))
        outgoing_by_src.setdefault(src.node_id, []).append((dst.node_id, e.relation))
        if str(e.relation) in _DAG_EDGE_RELATIONS:
            dag.add_edge(src.node_id, dst.node_id)
        if check_shortcuts and e.relation == "depends_on":
            dependency_ids[src.node_id, dst.node_id] = e.id

    if dag.number_of_edges() > 0 and not nx.is_directed_acyclic_graph(dag):
        cycle = nx.find_cycle(dag, orientation="original")
        cycle_ids = [u for u, _, _ in cycle] + [cycle[0][0]]
        findings.append(
            {
                "code": "DEPENDENCY_CYCLE",
                "severity": "warning",
                "node_id": cycle_ids[0],
                "cycle": cycle_ids,
                "message": (
                    "Dependency cycle detected among active edges: "
                    + " -> ".join(cycle_ids)
                ),
            }
        )

    if dependency_ids:
        dependencies = nx.DiGraph()
        dependencies.add_edges_from(dependency_ids)
        # Check only plausible shortcuts, even when a malformed canvas contains cycles.
        shortcuts = []
        for src, dst in sorted(dependency_ids):
            if dependencies.out_degree(src) < 2 or dependencies.in_degree(dst) < 2:
                continue
            alternate = nx.restricted_view(dependencies, [], [(src, dst)])
            if nx.has_path(alternate, src, dst):
                shortcuts.append((src, dst))
                if len(shortcuts) == 8:
                    break
        if shortcuts:
            examples = ", ".join(f"{src} -> {dst}" for src, dst in shortcuts[:4])
            findings.append(
                {
                    "code": "REDUNDANT_TRANSITIVE_EDGE",
                    "severity": "info",
                    "node_id": None,
                    "edge_ids": [dependency_ids[pair] for pair in shortcuts],
                    "message": (
                        "Remove transitive depends_on shortcuts to keep the architecture "
                        f"graph readable (e.g. {examples})."
                    ),
                }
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
            latest_cap = (
                latest_capsule_by_canvas.get(src_cid) if isinstance(src_cid, str) else None
            )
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
            top_hint = (
                f" Top cluster '{first['suggested_title']}': "
                f"{', '.join(first['node_ids'])}."
            )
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


def build_epistemic_canvas_tools(
    workspace: MemCanvasWorkspace, *, interactive: bool = False
) -> list[RegisteredTool]:
    """Build anti-RAG epistemic authoring, topology, linting, and DAG impact tools."""

    def _get_overview(agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        accessible = set(workspace.scope.accessible_canvas_ids(agent_id))
        canvas_fields = {"id", "title"}
        if not interactive:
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
        nodes = workspace.canvas.list_working_nodes(agent_id, canvas_id)
        edges = workspace.canvas.list_working_edges(agent_id, canvas_id)
        compaction = analyze_canvas_compaction(canvas_id, nodes, edges)
        if args.get("include_lint"):
            listing["lint"] = run_epistemic_lint(workspace, agent_id, canvas_id)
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
                if n.status != "archived"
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

    def _create_canvas(agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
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

    def _mutate_graph(agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        canvas_id = str(args["canvas_id"])
        cvs = workspace.canvas.get_canvas(agent_id, canvas_id)
        expected_rev = (
            int(args["expected_rev"])
            if args.get("expected_rev") is not None
            else cvs.working_rev
        )

        raw_nodes = list(args.get("upsert_nodes") or [])
        raw_edges = list(args.get("link_edges") or [])
        archive_ids = [str(x) for x in args.get("archive_node_ids") or []]

        current_nodes = {
            n.id: n for n in workspace.canvas.list_working_nodes(agent_id, canvas_id)
        }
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
            merged_metadata: dict[str, Any] = (
                dict(existing.metadata) if existing is not None else {}
            )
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

    def _lint_canvas(agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        return run_epistemic_lint(workspace, agent_id, str(args["canvas_id"]))

    def _delete_canvas(agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        return workspace.canvas.delete_canvas(agent_id, str(args["canvas_id"]))

    def _compact_subcanvas(agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        raw_ids = args.get("node_ids") or []
        raw_caveats = args.get("caveats")
        raw_rev = args.get("expected_rev")
        return compact_subcanvas(
            workspace,
            agent_id,
            str(args["source_canvas_id"]),
            [str(nid) for nid in raw_ids],
            subcanvas_title=str(args["subcanvas_title"]) if args.get("subcanvas_title") else None,
            purpose=str(args["purpose"]) if args.get("purpose") else None,
            caveats=[str(c) for c in raw_caveats] if isinstance(raw_caveats, list) else None,
            expected_rev=int(raw_rev) if raw_rev is not None else None,
        )

    def _trace_impact(agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        canvas_id = str(args["canvas_id"])
        raw_node_id = args.get("node_id")
        node_id = str(raw_node_id) if raw_node_id else None
        nodes = workspace.canvas.list_working_nodes(agent_id, canvas_id)
        edges = workspace.canvas.list_working_edges(agent_id, canvas_id)
        affected_canvases = workspace.composition.trace_impact(canvas_id)
        return {
            "source_canvas_id": canvas_id,
            "source_node_id": node_id,
            "affected_canvas_ids": workspace.scope.accessible_canvas_ids(
                agent_id, affected_canvases
            ),
            **trace_bound_canvas_node_impact(
                _default_base_dir(workspace), nodes, edges, canvas_id, node_id
            ),
        }

    tools = [
        RegisteredTool(
            spec=ToolSpec(
                name="get_canvas_overview",
                description=(
                    "List workspace canvases and importable capsules. With canvas_id, inspect "
                    "its working revision, active nodes and semantic edges. Set include_lint "
                    "for the deterministic contract audit, or query for workspace node search."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "canvas_id": {"type": "string"},
                        "include_lint": {"type": "boolean"},
                        "query": {"type": "string"},
                    },
                },
            ),
            handler=_get_overview,
            mutating=False,
            category="epistemic",
        ),
        RegisteredTool(
            spec=ToolSpec(
                name="create_canvas",
                description=(
                    "Create a new isolated sub-canvas to decompose an app subsystem, complex "
                    "module, or research topic before packing it into a versioned Capsule (@v1). "
                    "After populating it via mutate_graph, call pack_canvas on it and "
                    "import_capsule into the parent architecture canvas."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "description": {"type": "string"},
                        "canvas_id": {"type": "string"},
                    },
                    "required": ["title"],
                },
            ),
            handler=_create_canvas,
            mutating=True,
            category="epistemic",
        ),
        RegisteredTool(
            spec=ToolSpec(
                name="mutate_graph",
                description=(
                    "Atomically upsert nodes, mount attachments, link semantic edges and archive "
                    "obsolete nodes. For new nodes provide kind and title. For updates provide "
                    "node_id and the fields to change. Attachments replace the node's list when "
                    "provided; omit them to preserve the current list. Use temp_id to connect "
                    "new nodes in the same batch. Use import_capsule to mount versioned capsules."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "canvas_id": {"type": "string"},
                        "expected_rev": {"type": "integer"},
                        "upsert_nodes": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "temp_id": {"type": "string"},
                                    "node_id": {"type": "string"},
                                    "kind": {
                                        "type": "string",
                                        "enum": (
                                            ["module", "decision", "evidence", "capsule"]
                                            if interactive else _ALL_WRITABLE_NODE_KINDS
                                        ),
                                    },
                                    "title": {"type": "string"},
                                    "content": {"type": "string"},
                                    "source_ref": {"type": "string"},
                                    "progress": {
                                        "type": "string",
                                        "enum": [
                                            "planned",
                                            "building",
                                            "verified",
                                            "blocked",
                                            "stale",
                                        ],
                                    },
                                    "zone": {
                                        "type": "string",
                                        "enum": [
                                            "entry",
                                            "core",
                                            "external",
                                            "crosscutting",
                                        ],
                                        "description": (
                                            "Optional architectural spatial zone for blueprint "
                                            "layout (entry=left, core=center, external=right, "
                                            "crosscutting=bottom)."
                                        ),
                                    },
                                    "extension_point": {
                                        "type": ["boolean", "string"],
                                        "description": (
                                            "Mark as a designed extension point (true or short "
                                            "interface/protocol label) so future milestones can "
                                            "plug into it."
                                        ),
                                    },
                                    "attachments": {
                                        "type": "array",
                                        "items": _ATTACHMENT_ITEM_SCHEMA,
                                    },
                                },
                                "anyOf": [
                                    {"required": ["node_id"]},
                                    {"required": ["kind", "title"]},
                                ],
                            },
                        },
                        "link_edges": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "src": {"type": "string"},
                                    "dst": {"type": "string"},
                                    "relation": {
                                        "type": "string",
                                        "enum": (
                                            ["depends_on", "supports", "qualifies", "contradicts"]
                                            if interactive else _ALL_EDGE_RELATIONS
                                        ),
                                    },
                                    "rationale": {"type": "string"},
                                },
                                "required": ["src", "dst", "relation"],
                            },
                        },
                        "archive_node_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                    "required": ["canvas_id"],
                },
            ),
            handler=_mutate_graph,
            mutating=True,
            category="epistemic",
        ),
        RegisteredTool(
            spec=ToolSpec(
                name="lint_canvas",
                description=(
                    "Run a deterministic zero-LLM epistemic audit on a canvas to detect "
                    "unsupported claims, ungrounded evidence, or missing caveats/counter-evidence."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {"canvas_id": {"type": "string"}},
                    "required": ["canvas_id"],
                },
            ),
            handler=_lint_canvas,
            mutating=False,
            category="epistemic",
        ),
        RegisteredTool(
            spec=ToolSpec(
                name="trace_impact",
                description=(
                    "Trace the exact downstream nodes and dependent canvases affected if a node "
                    "or claim is refuted or updated, showing what stays dormant."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "canvas_id": {"type": "string"},
                        "node_id": {"type": "string"},
                    },
                    "required": ["canvas_id"],
                },
            ),
            handler=_trace_impact,
            mutating=False,
            category="epistemic",
        ),
        RegisteredTool(
            spec=ToolSpec(
                name="compact_subcanvas",
                description=(
                    "Atomically fold a cohesive cluster of 2+ active non-capsule nodes on an "
                    "overcrowded canvas into a new sub-canvas, pack it as Capsule @v1, mount it "
                    "back onto the parent canvas, rewire cross-boundary edges cleanly (DAG-safe), "
                    "and archive the original flat nodes. Use this whenever a canvas exceeds ~8 "
                    "nodes or when [COMPACT SUGGESTED] appears."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "source_canvas_id": {"type": "string"},
                        "node_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "minItems": 2,
                        },
                        "subcanvas_title": {"type": "string"},
                        "purpose": {"type": "string"},
                        "caveats": {"type": "array", "items": {"type": "string"}},
                        "expected_rev": {"type": "integer"},
                    },
                    "required": ["source_canvas_id", "node_ids"],
                },
            ),
            handler=_compact_subcanvas,
            mutating=True,
            category="epistemic",
        ),
        RegisteredTool(
            spec=ToolSpec(
                name="delete_canvas",
                description=(
                    "Delete a redundant, duplicate, or empty canvas from the workspace. "
                    "Safely refuses if another active canvas imports one of its packed Capsules, "
                    "or if it is the last remaining canvas."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {"canvas_id": {"type": "string"}},
                    "required": ["canvas_id"],
                },
            ),
            handler=_delete_canvas,
            mutating=True,
            category="epistemic",
        ),
    ]
    if interactive:
        return [
            tool for tool in tools
            if tool.spec.name not in {"compact_subcanvas", "delete_canvas", "lint_canvas"}
        ]
    return tools
