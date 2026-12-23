"""FlatGraphBackend baseline: single global property graph without modular capsules or scopes."""

from __future__ import annotations

import json
import uuid
from typing import Any

from memcanvas.compiler.context_compiler import CompilerConfig
from memcanvas.domain.errors import MemCanvasError
from memcanvas.domain.models import CompiledContext
from memcanvas.engine.composition import estimate_tokens
from memcanvas_eval.runtime.protocol import TaskState, ToolResult, ToolSpec
from memcanvas.workspace import MemCanvasWorkspace


class FlatGraphBackend:
    """Stores all knowledge in a single flat global graph without capsule abstraction."""

    def __init__(
        self,
        workspace: MemCanvasWorkspace,
        *,
        global_canvas_id: str = "global_graph",
        name: str = "flat_graph",
    ) -> None:
        self.workspace = workspace
        self.global_canvas_id = global_canvas_id
        self.name = name
        self._compiler_cfg = CompilerConfig(enable_edges=True, enable_expansion_hints=False)

    def ensure_global_canvas(self, agent_id: str) -> str:
        try:
            self.workspace.store.get_canvas(self.global_canvas_id)
        except Exception:
            self.workspace.canvas.create_canvas(
                agent_id,
                "Global Flat Knowledge Graph",
                canvas_id=self.global_canvas_id,
            )
        self.workspace.scope.grant(agent_id, self.global_canvas_id, "admin")
        return self.global_canvas_id

    def compile_working_context(
        self,
        agent_id: str,
        task_state: TaskState,
        budget: int,
    ) -> CompiledContext:
        self.ensure_global_canvas(agent_id)
        return self.workspace.compiler.compile(
            agent_id,
            self.global_canvas_id,
            query=task_state.query,
            token_budget=budget,
            config=self._compiler_cfg,
            run_id=task_state.task_id,
        )

    def get_tool_specs(self, agent_id: str) -> list[ToolSpec]:
        _ = agent_id
        return [
            ToolSpec(
                name="upsert_node",
                description="Add or update a node in the global flat property graph.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "expected_rev": {"type": "integer"},
                        "node_id": {"type": "string"},
                        "kind": {
                            "type": "string",
                            "enum": ["evidence", "claim", "decision", "question"],
                        },
                        "title": {"type": "string"},
                        "content": {"type": "string"},
                        "source_ref": {"type": "string"},
                    },
                    "required": ["expected_rev", "kind", "title"],
                },
            ),
            ToolSpec(
                name="link_nodes",
                description=(
                    "Add one or multiple typed relation edges atomically in the flat graph "
                    "(pass either src_ref/dst_ref/relation OR edges=[...])."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "expected_rev": {"type": "integer"},
                        "src_ref": {"type": "string"},
                        "dst_ref": {"type": "string"},
                        "relation": {"type": "string"},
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
                    "required": ["expected_rev"],
                },
            ),
            ToolSpec(
                name="inspect",
                description="Read a node and its immediate graph neighbors.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "node_ref": {"type": "string"},
                        "depth": {"type": "integer"},
                    },
                    "required": ["node_ref"],
                },
            ),
            ToolSpec(
                name="search_memory",
                description="Full-text BM25 search across the flat global graph.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "limit": {"type": "integer"},
                    },
                    "required": ["query"],
                },
            ),
        ]

    def execute_tool(
        self,
        agent_id: str,
        tool_name: str,
        args: dict[str, Any],
    ) -> ToolResult:
        trace_id = f"tr_{uuid.uuid4().hex[:8]}"
        self.ensure_global_canvas(agent_id)
        try:
            if tool_name == "upsert_node":
                node, rev = self.workspace.canvas.upsert_node(
                    agent_id,
                    self.global_canvas_id,
                    expected_rev=int(args["expected_rev"]),
                    node_id=args.get("node_id"),
                    kind=args["kind"],
                    title=args["title"],
                    content=args.get("content", ""),
                    source_ref=args.get("source_ref"),
                )
                data: dict[str, Any] = {"node_id": node.id, "revision": rev}
            elif tool_name == "link_nodes":
                if args.get("edges"):
                    edges, rev = self.workspace.canvas.link_nodes_batch(
                        agent_id,
                        self.global_canvas_id,
                        expected_rev=int(args["expected_rev"]),
                        links=list(args["edges"]),
                    )
                    data = {"edge_ids": [e.id for e in edges], "revision": rev}
                else:
                    edge, rev = self.workspace.canvas.link_nodes(
                        agent_id,
                        self.global_canvas_id,
                        expected_rev=int(args["expected_rev"]),
                        src_ref=args["src_ref"],
                        dst_ref=args["dst_ref"],
                        relation=args["relation"],
                        rationale=args.get("rationale", ""),
                    )
                    data = {"edge_id": edge.id, "revision": rev}
            elif tool_name == "inspect":
                ref = args["node_ref"]
                node = self.workspace.canvas.read_node(agent_id, ref)
                depth = max(1, int(args.get("depth", 1)))
                neighbors, edges = self.workspace.canvas.get_neighbors(
                    agent_id, self.global_canvas_id, node.id, depth=depth
                )
                data = {
                    "node": {
                        "id": node.id,
                        "kind": node.kind,
                        "title": node.title,
                        "content": node.content,
                        "source_ref": node.source_ref,
                    },
                    "neighbors": [
                        {
                            "id": n.id,
                            "kind": n.kind,
                            "title": n.title,
                            "content": n.content,
                            "source_ref": n.source_ref,
                        }
                        for n in neighbors
                    ],
                    "edges": [
                        {"src_ref": e.src_ref, "dst_ref": e.dst_ref, "relation": e.relation}
                        for e in edges
                    ],
                }
            elif tool_name == "search_memory":
                hits = self.workspace.canvas.search(
                    agent_id,
                    args["query"],
                    canvas_ids=[self.global_canvas_id],
                    limit=int(args.get("limit", 10)),
                )
                data = {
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
            else:
                raise MemCanvasError(f"Unknown tool '{tool_name}'")

            cost = estimate_tokens(json.dumps(data, ensure_ascii=False))
            return ToolResult(ok=True, data=data, token_cost=cost, trace_id=trace_id)
        except Exception as exc:
            err = (
                exc.to_dict()
                if isinstance(exc, MemCanvasError)
                else {
                    "code": "TOOL_EXECUTION_ERROR",
                    "message": str(exc),
                    "details": {},
                }
            )
            return ToolResult(
                ok=False,
                error=err,
                token_cost=estimate_tokens(json.dumps(err, ensure_ascii=False)),
                trace_id=trace_id,
            )
