from __future__ import annotations

from memcanvas_eval.runtime.protocol import ToolSpec


class CanvasToolSpecs:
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
