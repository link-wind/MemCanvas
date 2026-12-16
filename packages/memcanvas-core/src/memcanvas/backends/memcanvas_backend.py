"""MemCanvasBackend (full + configurable ablations) and ModularGraphBackend baseline."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

from memcanvas.compiler.context_compiler import CompilerConfig
from memcanvas.domain.errors import MemCanvasError
from memcanvas.domain.models import CapsuleContract, CompiledContext
from memcanvas.engine.composition import estimate_tokens
from memcanvas.runtime.protocol import TaskState, ToolResult, ToolSpec
from memcanvas.workspace import MemCanvasWorkspace


@dataclass(frozen=True)
class AblationPolicy:
    """Feature flags enabling strict controlled ablations on the same underlying engine."""

    enable_edges: bool = True
    enable_contracts: bool = True
    enable_lint: bool = True
    enable_detail_index: bool = True
    enable_expansion_hints: bool = True
    conflict_aware_expand: bool = True
    enable_lazy_expand: bool = True
    enable_session_aware_hint_suppression: bool = True


MemCanvasPolicy = AblationPolicy


class MemCanvasBackend:
    """Full MemCanvas MemoryBackend exposing 6 core composable canvas tools."""

    def __init__(
        self,
        workspace: MemCanvasWorkspace,
        *,
        name: str = "memcanvas",
        policy: AblationPolicy | None = None,
        enable_contracts: bool | None = None,
    ) -> None:
        self.workspace = workspace
        self.name = name
        base_policy = policy or AblationPolicy()
        if enable_contracts is not None:
            base_policy = AblationPolicy(
                enable_edges=base_policy.enable_edges,
                enable_contracts=enable_contracts,
                enable_lint=base_policy.enable_lint and enable_contracts,
                enable_detail_index=base_policy.enable_detail_index,
                enable_expansion_hints=base_policy.enable_expansion_hints and enable_contracts,
                conflict_aware_expand=base_policy.conflict_aware_expand and enable_contracts,
                enable_lazy_expand=base_policy.enable_lazy_expand,
                enable_session_aware_hint_suppression=(
                    base_policy.enable_session_aware_hint_suppression
                ),
            )
        self.policy = base_policy
        self._compiler_cfg = CompilerConfig(
            enable_edges=self.policy.enable_edges,
            enable_expansion_hints=self.policy.enable_expansion_hints,
            enable_composition_conflicts=self.policy.enable_contracts,
        )

    def compile_working_context(
        self,
        agent_id: str,
        task_state: TaskState,
        budget: int,
    ) -> CompiledContext:
        return self.workspace.compiler.compile(
            agent_id,
            task_state.canvas_id,
            query=task_state.query,
            token_budget=budget,
            config=self._compiler_cfg,
            run_id=task_state.task_id,
            exclude_capsule_ids=(
                set(task_state.expanded_capsule_ids)
                if self.policy.enable_session_aware_hint_suppression
                else None
            ),
            frontier_capsule_ids=(
                task_state.unexpanded_nested_capsule_ids
                if self.policy.enable_session_aware_hint_suppression
                else ()
            ),
            focused_node_ids=(
                [task_state.focused_node_id] if task_state.focused_node_id else ()
            ),
        )

    def get_tool_specs(self, agent_id: str) -> list[ToolSpec]:
        _ = agent_id
        tools = [
            ToolSpec(
                name="upsert_node",
                description=(
                    "Create or update one or multiple nodes in a canvas in a single atomic "
                    "revision bump (pass either kind/title OR nodes=[...] for batch writes)."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "canvas_id": {"type": "string"},
                        "expected_rev": {"type": "integer"},
                        "node_id": {"type": "string"},
                        "kind": {
                            "type": "string",
                            "enum": [
                                "module",
                                "artifact",
                                "reference",
                                "decision",
                                "evidence",
                                "claim",
                                "question",
                            ],
                        },
                        "title": {"type": "string"},
                        "content": {"type": "string"},
                        "source_ref": {"type": "string"},
                        "progress": {
                            "type": "string",
                            "enum": ["planned", "building", "verified", "blocked", "stale"],
                        },
                        "attachments": {"type": "array", "items": {"type": "object"}},
                        "nodes": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "node_id": {"type": "string"},
                                    "kind": {
                                        "type": "string",
                                        "enum": [
                                            "module",
                                            "artifact",
                                            "reference",
                                            "decision",
                                            "evidence",
                                            "claim",
                                            "question",
                                        ],
                                    },
                                    "title": {"type": "string"},
                                    "content": {"type": "string"},
                                    "source_ref": {"type": "string"},
                                    "progress": {"type": "string"},
                                    "attachments": {"type": "array", "items": {"type": "object"}},
                                },
                                "required": ["kind", "title"],
                            },
                        },
                    },
                    "required": ["canvas_id", "expected_rev"],
                },
            ),
            ToolSpec(
                name="link_nodes",
                description=(
                    "Link one or multiple NodeRef pairs with typed semantic relations in one "
                    "atomic revision bump (pass either src_ref/dst_ref/relation OR edges=[...])."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "canvas_id": {"type": "string"},
                        "expected_rev": {"type": "integer"},
                        "src_ref": {"type": "string"},
                        "dst_ref": {"type": "string"},
                        "relation": {
                            "type": "string",
                            "enum": [
                                "depends_on",
                                "implements",
                                "references",
                                "supports",
                                "qualifies",
                                "contradicts",
                                "supersedes",
                                "cites",
                            ],
                        },
                        "rationale": {"type": "string"},
                        "edges": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "src_ref": {"type": "string"},
                                    "dst_ref": {"type": "string"},
                                    "relation": {"type": "string"},
                                    "rationale": {"type": "string"},
                                },
                                "required": ["src_ref", "dst_ref", "relation"],
                            },
                        },
                    },
                    "required": ["canvas_id", "expected_rev"],
                },
            ),
            ToolSpec(
                name="inspect",
                description=(
                    "Inspect a NodeRef, resolve a document provenance source_ref "
                    "(e.g. 'arxiv_2603_03296#p1_c1'), OR expand an imported Capsule "
                    "recursively under a token budget. Use depth for the maximum levels "
                    "of nested capsules to read (default two)."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "node_ref": {"type": "string"},
                        "capsule_id": {"type": "string"},
                        "via_canvas_id": {"type": "string"},
                        "query": {"type": "string"},
                        "depth": {"type": "integer"},
                        "budget": {"type": "integer"},
                    },
                },
            ),
            ToolSpec(
                name="search_memory",
                description="Full-text BM25 search across authorized canvases.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "canvas_ids": {"type": "array", "items": {"type": "string"}},
                        "limit": {"type": "integer"},
                    },
                    "required": ["query"],
                },
            ),
            ToolSpec(
                name="pack_canvas",
                description=(
                    "Freeze an immutable snapshot of canvas_id and publish a versioned Capsule "
                    "with an interface contract (purpose, exported_node_ids, key_claims, "
                    "caveats_and_assumptions). Omit expected_rev to use current canvas rev; then "
                    "call import_capsule to mount the Capsule onto a parent architecture canvas."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "canvas_id": {"type": "string"},
                        "expected_rev": {"type": "integer"},
                        "commit_msg": {"type": "string"},
                        "contract": {
                            "type": "object",
                            "properties": {
                                "purpose": {"type": "string"},
                                "exported_node_ids": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                },
                                "key_claims": {
                                    "type": "array",
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "statement": {"type": "string"},
                                            "evidence_node_ids": {
                                                "type": "array",
                                                "items": {"type": "string"},
                                            },
                                        },
                                        "required": ["statement"],
                                    },
                                },
                                "caveats_and_assumptions": {
                                    "type": "array",
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "condition": {"type": "string"},
                                            "source_node_ids": {
                                                "type": "array",
                                                "items": {"type": "string"},
                                            },
                                        },
                                        "required": ["condition"],
                                    },
                                },
                                "open_questions": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                },
                            },
                            "required": ["purpose"],
                        },
                    },
                    "required": ["canvas_id"],
                },
            ),
            ToolSpec(
                name="import_capsule",
                description=(
                    "Import an immutable Capsule into target_canvas_id as a capsule node. "
                    "Omit expected_rev to use current target_canvas_id rev, then connect the "
                    "returned node_id to sibling modules via mutate_graph."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "target_canvas_id": {"type": "string"},
                        "capsule_id": {"type": "string"},
                        "expected_rev": {"type": "integer"},
                        "node_id": {"type": "string"},
                    },
                    "required": ["target_canvas_id", "capsule_id"],
                },
            ),
        ]
        if not self.policy.enable_edges:
            tools = [t for t in tools if t.name != "link_nodes"]
        return tools

    def execute_tool(
        self,
        agent_id: str,
        tool_name: str,
        args: dict[str, Any],
    ) -> ToolResult:
        trace_id = f"tr_{uuid.uuid4().hex[:8]}"
        try:
            data = self._dispatch(agent_id, tool_name, args)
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

    def _dispatch(self, agent_id: str, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "upsert_node":
            if args.get("nodes"):
                saved_nodes, new_rev = self.workspace.canvas.upsert_nodes_batch(
                    agent_id,
                    args["canvas_id"],
                    expected_rev=int(args["expected_rev"]),
                    nodes=list(args["nodes"]),
                )
                return {"node_ids": [n.id for n in saved_nodes], "revision": new_rev}
            node, new_rev = self.workspace.canvas.upsert_node(
                agent_id,
                args["canvas_id"],
                expected_rev=int(args["expected_rev"]),
                node_id=args.get("node_id"),
                kind=args["kind"],
                title=args["title"],
                content=args.get("content", ""),
                source_ref=args.get("source_ref"),
                progress=args.get("progress"),
                attachments=args.get("attachments"),
            )
            return {"node_id": node.id, "revision": new_rev}

        if tool_name == "link_nodes":
            if not self.policy.enable_edges:
                raise MemCanvasError("Edges are disabled in current ablation policy")
            if args.get("edges"):
                edges, new_rev = self.workspace.canvas.link_nodes_batch(
                    agent_id,
                    args["canvas_id"],
                    expected_rev=int(args["expected_rev"]),
                    links=list(args["edges"]),
                )
                return {"edge_ids": [e.id for e in edges], "revision": new_rev}
            edge, new_rev = self.workspace.canvas.link_nodes(
                agent_id,
                args["canvas_id"],
                expected_rev=int(args["expected_rev"]),
                src_ref=args["src_ref"],
                dst_ref=args["dst_ref"],
                relation=args["relation"],
                rationale=args.get("rationale", ""),
            )
            return {"edge_id": edge.id, "revision": new_rev}

        if tool_name == "inspect":
            if args.get("capsule_id"):
                if not self.policy.enable_lazy_expand:
                    cap = self.workspace.store.get_capsule(args["capsule_id"])
                    return {
                        "capsule_id": cap.id,
                        "note": "Lazy expansion disabled in ablation; returning contract only",
                        "contract": cap.contract.model_dump(),
                    }
                exp = self.workspace.composition.expand_capsule(
                    agent_id,
                    args["capsule_id"],
                    query=args.get("query", ""),
                    token_budget=int(args.get("budget", 1200)),
                    max_depth=int(args.get("depth", 2)),
                    via_canvas_id=args.get("via_canvas_id"),
                    conflict_aware=self.policy.enable_edges and self.policy.conflict_aware_expand,
                )
                return {
                    "expanded_capsule_id": exp.capsule_id,
                    "source_canvas_id": exp.source_canvas_id,
                    "source_version": exp.source_version,
                    "depth_reached": exp.depth_reached,
                    "estimated_tokens": exp.estimated_tokens,
                    "visited_capsules": exp.visited_capsules,
                    "unexpanded_nested_capsule_ids": exp.unexpanded_nested_capsule_ids,
                    "nodes": [
                        {
                            "id": n.id,
                            "canvas_id": n.canvas_id,
                            "kind": n.kind,
                            "title": n.title,
                            "content": n.content,
                            "source_ref": n.source_ref,
                            **(
                                {"capsule_id": n.metadata["capsule_id"]}
                                if n.kind == "capsule"
                                and isinstance(n.metadata.get("capsule_id"), str)
                                else {}
                            ),
                        }
                        for n in exp.nodes
                    ],
                    "edges": [
                        {
                            "src_ref": e.src_ref,
                            "dst_ref": e.dst_ref,
                            "relation": e.relation,
                            "rationale": e.rationale,
                        }
                        for e in exp.edges
                    ]
                    if self.policy.enable_edges
                    else [],
                    "omitted_node_ids": exp.omitted_node_ids,
                    "warnings": exp.warnings,
                }

            node_ref = args.get("node_ref")
            if not node_ref:
                raise MemCanvasError("inspect requires either 'capsule_id' or 'node_ref'")
            # Support 3rd-tier provenance drill-down directly into indexed PDF/Markdown chunks!
            if "#" in str(node_ref) and "@" not in str(node_ref):
                resolved = self.workspace.store.resolve_source_ref(str(node_ref))
                if resolved is not None:
                    doc, chunk, window = resolved
                    return {
                        "source_ref": chunk.source_ref,
                        "document_id": doc.id,
                        "document_title": doc.title,
                        "page_no": chunk.page_no,
                        "section": chunk.section,
                        "text": chunk.text,
                        "surrounding_refs": [c.source_ref for c in window],
                    }
            node = self.workspace.canvas.read_node(
                agent_id, node_ref, via_canvas_id=args.get("via_canvas_id")
            )
            payload: dict[str, Any] = {
                "node": {
                    "node_ref": f"{node.canvas_id}@HEAD:{node.id}",
                    "id": node.id,
                    "canvas_id": node.canvas_id,
                    "kind": node.kind,
                    "title": node.title,
                    "content": node.content,
                    "source_ref": node.source_ref,
                    "metadata": node.metadata,
                }
            }
            if node.kind == "capsule" and isinstance(node.metadata.get("capsule_id"), str):
                hint_via = args.get("via_canvas_id") or node.canvas_id
                payload["capsule_id"] = node.metadata["capsule_id"]
                payload["hint"] = (
                    f"Call inspect(capsule_id='{node.metadata['capsule_id']}', "
                    f"via_canvas_id='{hint_via}', query=...) to expand internal nodes."
                )
            depth = int(args.get("depth", 0))
            if depth > 0 and self.policy.enable_edges and "@HEAD:" in node_ref:
                neighbors, edges = self.workspace.canvas.get_neighbors(
                    agent_id, node.canvas_id, node.id, depth=depth
                )
                payload["neighbors"] = [
                    {"id": n.id, "kind": n.kind, "title": n.title, "source_ref": n.source_ref}
                    for n in neighbors
                ]
                payload["edges"] = [
                    {"src_ref": e.src_ref, "dst_ref": e.dst_ref, "relation": e.relation}
                    for e in edges
                ]
            return payload

        if tool_name == "search_memory":
            hits = self.workspace.canvas.search(
                agent_id,
                args["query"],
                canvas_ids=args.get("canvas_ids"),
                limit=int(args.get("limit", 10)),
            )
            return {
                "hits": [
                    {
                        "node_ref": f"{n.canvas_id}@HEAD:{n.id}",
                        "canvas_id": n.canvas_id,
                        "node_id": n.id,
                        "kind": n.kind,
                        "title": n.title,
                        "source_ref": n.source_ref,
                        "score": round(score, 4),
                    }
                    for n, score in hits
                ]
            }

        if tool_name == "pack_canvas":
            cvs = self.workspace.canvas.get_canvas(agent_id, args["canvas_id"])
            expected_rev = (
                int(args["expected_rev"])
                if args.get("expected_rev") is not None
                else cvs.working_rev
            )
            raw_contract = args.get("contract")
            contract_dict: dict[str, Any] = (
                dict(raw_contract) if isinstance(raw_contract, dict) else {}
            )
            if not str(contract_dict.get("purpose") or "").strip():
                contract_dict["purpose"] = (
                    str(args.get("commit_msg") or "").strip() or cvs.title or args["canvas_id"]
                )
            if isinstance(contract_dict.get("key_claims"), list):
                norm_claims = []
                for item in contract_dict["key_claims"]:
                    if isinstance(item, str) and item.strip():
                        norm_claims.append({"statement": item.strip(), "evidence_node_ids": []})
                    elif isinstance(item, dict):
                        norm_claims.append(item)
                contract_dict["key_claims"] = norm_claims
            if isinstance(contract_dict.get("caveats_and_assumptions"), list):
                norm_caveats = []
                for item in contract_dict["caveats_and_assumptions"]:
                    if isinstance(item, str) and item.strip():
                        norm_caveats.append({"condition": item.strip(), "source_node_ids": []})
                    elif isinstance(item, dict):
                        norm_caveats.append(item)
                contract_dict["caveats_and_assumptions"] = norm_caveats
            if not contract_dict.get("exported_node_ids"):
                active_nodes = [
                    n.id
                    for n in self.workspace.canvas.list_working_nodes(agent_id, cvs.id)
                    if n.status != "archived"
                ]
                contract_dict["exported_node_ids"] = active_nodes[:6]

            if not self.policy.enable_contracts:
                contract_dict["caveats_and_assumptions"] = []
                contract_dict["assumptions"] = []
                contract_dict["constraints"] = []
            contract = CapsuleContract.model_validate(contract_dict)
            cap, new_rev = self.workspace.composition.pack_canvas(
                agent_id,
                cvs.id,
                contract,
                expected_rev=expected_rev,
                commit_msg=args.get("commit_msg", "pack_canvas"),
                enable_lint=self.policy.enable_lint and self.policy.enable_contracts,
                enable_detail_index=self.policy.enable_detail_index,
            )
            return {
                "canvas_id": cvs.id,
                "capsule_id": cap.id,
                "source_version": cap.source_version,
                "revision": new_rev,
                "lint_warnings": [w.model_dump() for w in cap.lint_warnings],
                "system_caveat_refs": cap.system_caveat_refs,
            }

        if tool_name == "import_capsule":
            target_cvs = self.workspace.canvas.get_canvas(agent_id, args["target_canvas_id"])
            expected_rev = (
                int(args["expected_rev"])
                if args.get("expected_rev") is not None
                else target_cvs.working_rev
            )
            (
                node,
                new_rev,
                comp_findings,
            ) = self.workspace.composition.import_capsule_with_diagnostics(
                agent_id,
                target_cvs.id,
                args["capsule_id"],
                expected_rev=expected_rev,
                node_id=args.get("node_id"),
            )
            res: dict[str, Any] = {
                "target_canvas_id": target_cvs.id,
                "capsule_id": args["capsule_id"],
                "node_id": node.id,
                "revision": new_rev,
            }
            if self.policy.enable_contracts:
                res["composition_findings"] = [f.model_dump(mode="json") for f in comp_findings]
            return res

        raise MemCanvasError(f"Unknown tool '{tool_name}'")


class ModularGraphBackend(MemCanvasBackend):
    """Controlled strong baseline: subgraph snapshots & summaries without contracts/lint/hints."""

    def __init__(self, workspace: MemCanvasWorkspace) -> None:
        super().__init__(
            workspace,
            name="modular_graph",
            policy=MemCanvasPolicy(
                enable_edges=True,
                enable_contracts=False,
                enable_lint=False,
                enable_detail_index=False,
                enable_expansion_hints=False,
                conflict_aware_expand=False,
                enable_lazy_expand=True,
            ),
        )
