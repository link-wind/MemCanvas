"""Pluggable ToolRegistry & anti-RAG Epistemic Canvas Toolset for MemCanvas agents."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from memcanvas.domain.errors import MemCanvasError
from memcanvas.domain.models import Attachment, CompiledContext, NodeRef
from memcanvas.engine.artifacts import check_code_ref_drift, hydrate_code_ref_attachment
from memcanvas.engine.composition import estimate_tokens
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

ToolCategory = Literal["memory", "epistemic", "acquisition"]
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
    ) -> None:
        self._base = base
        self.name = f"{base.name}+toolset"
        self._tools: dict[str, RegisteredTool] = {}
        self._base_mutating = base_mutating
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
        base_specs = self._base.get_tool_specs(agent_id)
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
        if registered is None:
            return self._base.execute_tool(agent_id, tool_name, args)

        trace_id = f"tr_{uuid.uuid4().hex[:8]}"
        try:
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
    if "@" in cleaned and ":" in cleaned:
        return cleaned
    if ":" in cleaned:
        cid, nid = cleaned.split(":", 1)
        return NodeRef(canvas_id=cid, node_id=nid).to_uri()
    return NodeRef(canvas_id=canvas_id, node_id=cleaned).to_uri()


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
    nodes = [
        n
        for n in workspace.canvas.list_working_nodes(actor_id, canvas_id)
        if n.status != "archived"
    ]
    edges = [
        e
        for e in workspace.canvas.list_working_edges(actor_id, canvas_id)
        if e.status == "active"
    ]
    nodes_by_id = {n.id: n for n in nodes}
    resolved_base = base_dir if base_dir is not None else _default_base_dir(workspace)

    incoming_by_dst: dict[str, list[tuple[str, str]]] = {}
    outgoing_by_src: dict[str, list[tuple[str, str]]] = {}
    for e in edges:
        src = NodeRef.parse(e.src_ref)
        dst = NodeRef.parse(e.dst_ref)
        if src.canvas_id != canvas_id or dst.canvas_id != canvas_id:
            continue
        incoming_by_dst.setdefault(dst.node_id, []).append((src.node_id, e.relation))
        outgoing_by_src.setdefault(src.node_id, []).append((dst.node_id, e.relation))

    findings: list[dict[str, Any]] = []
    stale_artifact_node_ids: list[str] = []
    for node in nodes:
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
            drift = check_code_ref_drift(att, base_dir=resolved_base)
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

    return {
        "canvas_id": canvas_id,
        "active_node_count": len(nodes),
        "active_edge_count": len(edges),
        "risk_edge_count": len(risk_edges),
        "grounded_evidence_count": sum(
            1 for n in nodes if n.kind == "evidence" and (bool(n.source_ref) or bool(n.attachments))
        ),
        "stale_artifact_node_ids": stale_artifact_node_ids,
        "finding_count": len(findings),
        "findings": findings,
        "ready_to_pack": all(f["severity"] != "warning" for f in findings),
        "node_ids": list(nodes_by_id.keys()),
    }


def build_epistemic_canvas_tools(workspace: MemCanvasWorkspace) -> list[RegisteredTool]:
    """Build anti-RAG epistemic authoring, topology, linting, and DAG impact tools."""

    def _get_overview(agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        canvas_id = str(args["canvas_id"])
        cvs = workspace.canvas.get_canvas(agent_id, canvas_id)
        nodes = workspace.canvas.list_working_nodes(agent_id, canvas_id)
        edges = workspace.canvas.list_working_edges(agent_id, canvas_id)
        capsules = workspace.store.list_capsules()
        return {
            "canvas": {
                "id": cvs.id,
                "title": cvs.title,
                "description": cvs.description,
                "working_rev": cvs.working_rev,
                "latest_version": cvs.latest_version,
            },
            "nodes": [
                {
                    "id": n.id,
                    "kind": n.kind,
                    "title": n.title,
                    "source_ref": n.source_ref,
                    "status": n.status,
                    "progress": n.progress,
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
            "available_capsules": [
                {
                    "id": cap.id,
                    "source_canvas_id": cap.source_canvas_id,
                    "source_version": cap.source_version,
                    "purpose": cap.contract.purpose,
                    "caveat_count": len(cap.system_caveat_refs),
                }
                for cap in capsules
            ],
        }

    def _list_canvases(agent_id: str, _args: dict[str, Any]) -> dict[str, Any]:
        _ = agent_id
        return {
            "canvases": [
                {
                    "id": c.id,
                    "title": c.title,
                    "description": c.description,
                    "working_rev": c.working_rev,
                    "latest_version": c.latest_version,
                }
                for c in workspace.store.list_canvases()
            ],
            "capsules": [
                {
                    "id": cap.id,
                    "source_canvas_id": cap.source_canvas_id,
                    "source_version": cap.source_version,
                    "purpose": cap.contract.purpose,
                }
                for cap in workspace.store.list_capsules()
            ],
        }

    def _create_canvas(agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        cvs = workspace.canvas.create_canvas(
            agent_id,
            title=str(args["title"]),
            canvas_id=args.get("canvas_id"),
            description=str(args.get("description", "")),
        )
        workspace.scope.grant(agent_id, cvs.id, "admin")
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
        base_dir = _default_base_dir(workspace)

        temp_id_map: dict[str, str] = {}
        batch_nodes: list[dict[str, Any]] = []
        for item in raw_nodes:
            temp_id = item.get("temp_id")
            explicit_id = item.get("node_id")
            node_id = str(explicit_id) if explicit_id else f"n_{uuid.uuid4().hex[:8]}"
            if isinstance(temp_id, str) and temp_id.strip():
                temp_id_map[temp_id.strip()] = node_id
            existing = current_nodes.get(node_id)
            if "attachments" in item and item["attachments"] is not None:
                hydrated_atts = [
                    hydrate_code_ref_attachment(
                        a if isinstance(a, Attachment) else Attachment.model_validate(a),
                        base_dir=base_dir,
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
            batch_nodes.append(
                {
                    "node_id": node_id,
                    "kind": item["kind"],
                    "title": str(item["title"]),
                    "content": str(item.get("content", "")),
                    "source_ref": item.get("source_ref"),
                    "status": item.get("status", "active"),
                    "progress": progress,
                    "attachments": hydrated_atts,
                    "metadata": item.get("metadata")
                    if "metadata" in item
                    else (existing.metadata if existing is not None else {}),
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

        cur_rev = expected_rev
        created_ids: list[str] = []
        if batch_nodes:
            saved_nodes, cur_rev = workspace.canvas.upsert_nodes_batch(
                agent_id,
                canvas_id,
                expected_rev=cur_rev,
                nodes=batch_nodes,
            )
            created_ids = [n.id for n in saved_nodes if n.id not in archived_ids_done]

        edge_ids: list[str] = []
        if raw_edges:
            resolved_links = [
                {
                    "src_ref": _resolve_ref(str(e["src"]), canvas_id, temp_id_map),
                    "dst_ref": _resolve_ref(str(e["dst"]), canvas_id, temp_id_map),
                    "relation": str(e["relation"]),
                    "rationale": str(e.get("rationale", "")),
                }
                for e in raw_edges
            ]
            saved_edges, cur_rev = workspace.canvas.link_nodes_batch(
                agent_id,
                canvas_id,
                expected_rev=cur_rev,
                links=resolved_links,
            )
            edge_ids = [e.id for e in saved_edges]

        lint_summary = run_epistemic_lint(workspace, agent_id, canvas_id)
        return {
            "canvas_id": canvas_id,
            "working_rev": cur_rev,
            "node_ids": created_ids,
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

    def _trace_impact(agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        canvas_id = str(args["canvas_id"])
        node_id = args.get("node_id")
        nodes = workspace.canvas.list_working_nodes(agent_id, canvas_id)
        edges = workspace.canvas.list_working_edges(agent_id, canvas_id)
        valid_ids = {n.id for n in nodes if n.status != "archived"}

        affected_nodes: list[str] = []
        affected_edges: list[str] = []
        if node_id and str(node_id) in valid_ids:
            visited = {str(node_id)}
            edge_seen: set[str] = set()
            queue = [str(node_id)]
            while queue:
                cur = queue.pop(0)
                for edge in edges:
                    if edge.status != "active":
                        continue
                    src = NodeRef.parse(edge.src_ref)
                    dst = NodeRef.parse(edge.dst_ref)
                    if src.canvas_id != canvas_id or dst.canvas_id != canvas_id:
                        continue
                    if src.node_id == cur and dst.node_id in valid_ids:
                        if edge.id not in edge_seen:
                            edge_seen.add(edge.id)
                            affected_edges.append(edge.id)
                        if dst.node_id not in visited:
                            visited.add(dst.node_id)
                            affected_nodes.append(dst.node_id)
                            queue.append(dst.node_id)

        affected_canvases = workspace.composition.trace_impact(canvas_id)
        total = len(valid_ids)
        src_count = 1 if (node_id and str(node_id) in valid_ids) else 0
        dormant = max(0, total - src_count - len(affected_nodes))
        return {
            "source_canvas_id": canvas_id,
            "source_node_id": node_id,
            "affected_node_ids": affected_nodes,
            "affected_edge_ids": affected_edges,
            "affected_canvas_ids": affected_canvases,
            "total_nodes": total,
            "dormant_ratio": round(dormant / total, 4) if total > 0 else 0.0,
        }

    return [
        RegisteredTool(
            spec=ToolSpec(
                name="get_canvas_overview",
                description=(
                    "Get a low-token topology overview of a canvas (current working_rev, "
                    "active nodes, semantic edges, and importable capsules). Call this first "
                    "before mutating an unfamiliar or empty canvas."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {"canvas_id": {"type": "string"}},
                    "required": ["canvas_id"],
                },
            ),
            handler=_get_overview,
            mutating=False,
            category="epistemic",
        ),
        RegisteredTool(
            spec=ToolSpec(
                name="list_canvases",
                description=(
                    "List all canvases and published capsules across the MemCanvas workspace."
                ),
                parameters_schema={"type": "object", "properties": {}},
            ),
            handler=_list_canvases,
            mutating=False,
            category="epistemic",
        ),
        RegisteredTool(
            spec=ToolSpec(
                name="create_canvas",
                description=(
                    "Create a new isolated sub-canvas for decomposing a complex research topic "
                    "before packing it into a versioned Capsule."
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
                    "Atomically create/update universal nodes (module, artifact, reference, "
                    "decision, evidence; plus legacy claim/question) with optional progress and "
                    "multimodal attachments (image, html, code_ref, repo, url, doc), link typed "
                    "edges (depends_on, implements, references, supports, qualifies, contradicts, "
                    "supersedes, cites), and/or archive obsolete nodes in one transaction. Use "
                    "temp_id (e.g. '$mod1', '$art1') inside upsert_nodes and reference them in "
                    "link_edges."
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
                                        "enum": _ALL_WRITABLE_NODE_KINDS,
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
                                    "attachments": {
                                        "type": "array",
                                        "items": _ATTACHMENT_ITEM_SCHEMA,
                                    },
                                },
                                "required": ["kind", "title"],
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
                                        "enum": _ALL_EDGE_RELATIONS,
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
    ]
