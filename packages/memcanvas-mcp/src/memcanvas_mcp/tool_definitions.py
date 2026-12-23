"""MCP tool schemas for both profiles."""
from typing import Any, Literal

from pydantic import BaseModel

from .project_resolver import describe_projects
from .thread_read import ThreadRead

_ZONES = ("entry", "core", "external", "crosscutting")


def _contract_array(fields: str) -> dict[str, Any]:
    return {"type": "array", "items": {"type": "object"}, "description": fields}


_SLIM_TOOL_NAMES = {
    "memcanvas_compile", "memcanvas_mutate", "memcanvas_expand",
    "memcanvas_sync_drift", "memcanvas_overview", "memcanvas_thread_read",
}


class _MemoryArguments(BaseModel):
    action: Literal["read", "append", "replace"]
    category: str | None = None
    note: str | None = None
    content: str | None = None


class _SyncDriftArguments(BaseModel):
    canvas_id: str
    action: Literal["analyze", "refresh_fingerprints"] = "analyze"
    node_ids: list[str] | None = None
    expected_rev: int | None = None
    expected_hashes: dict[str, str] | None = None
    expected_file_hashes: dict[str, str] | None = None
    base_ref: str | None = None
    head_ref: str | None = None
    changed_files: list[str] | None = None
    mark_verified: bool = False


class _InitRepoArguments(BaseModel):
    repo_root: str | None = None
    canvas_id: str | None = None
    title: str | None = None
    mode: Literal["auto", "new", "existing"] = "auto"
    write_agent_guides: bool = False


class _ProposeArguments(BaseModel):
    canvas_id: str
    action: Literal["propose", "list", "accept", "reject", "maintenance"] = "propose"
    items: list[dict[str, Any]] | None = None
    proposal_id: str | None = None
    expected_rev: int | None = None


class ToolDefinitions:
    def tool_definitions(self) -> list[dict[str, Any]]:
        """Expose compact canvas, memory, proposal, and code drift sync schemas."""
        tools: list[dict[str, Any]] = [
            {
                "name": "memcanvas_thread_read",
                "description": "Read a history item. Continue at next_text_offset until null.",
                "inputSchema": ThreadRead.model_json_schema(),
            },
            {
                "name": "memcanvas_overview",
                "description": "List graphs or inspect nodes, revision and lint.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"canvas_id": {"type": "string"}},
                },
            },
            {
                "name": "memcanvas_compile",
                "description": "Compile context. No IDs: auto-route.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "canvas_id": {"type": "string"},
                        "query": {"type": "string"},
                        "token_budget": {"type": "integer"},
                        "max_canvases": {"type": "integer"},
                        "focused_node_ids": {"type": "array", "items": {"type": "string"}},
                        "pinned_node_ids": {"type": "array", "items": {"type": "string"}},
                        "include_proposed": {"type": "boolean"},
                        "include_report": {"type": "boolean"},
                        "inspect_node_ref": {"type": "string"},
                    },
                },
            },
            {
                "name": "memcanvas_mutate",
                "description": (
                    "Atomically edit a graph ($temp_id links), import a capsule, compact nodes "
                    "or create/delete a canvas."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "canvas_id": {"type": "string"},
                        "create_canvas_title": {"type": "string"},
                        "create_canvas_description": {"type": "string"},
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
                                        "enum": [
                                            "planned",
                                            "building",
                                            "verified",
                                            "blocked",
                                            "stale",
                                        ],
                                    },
                                    "zone": {"type": "string", "enum": list(_ZONES)},
                                    "extension_point": {"type": ["boolean", "string"]},
                                    "metadata": {"type": "object"},
                                    "attachments": {
                                        "type": "array",
                                        "items": {
                                            "type": "object",
                                            "properties": {
                                                "type": {
                                                    "type": "string",
                                                    "enum": [
                                                        "code_ref", "html", "image",
                                                        "repo", "url", "doc",
                                                    ]
                                                },
                                                "title": {"type": "string"},
                                                "uri": {"type": "string"},
                                                "line_start": {"type": "integer"},
                                                "line_end": {"type": "integer"},
                                            },
                                            "required": ["type", "title", "uri"],
                                        },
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
                                },
                                "required": ["src", "dst", "relation"],
                            },
                        },
                        "archive_node_ids": {"type": "array", "items": {"type": "string"}},
                        "import_capsule_id": {"type": "string"},
                        "import_node_id": {"type": "string"},
                        "import_zone": {"type": "string", "enum": list(_ZONES)},
                        "import_extension_point": {"type": ["boolean", "string"]},
                        "compact_node_ids": {"type": "array", "items": {"type": "string"}},
                        "compact_subcanvas_title": {"type": "string"},
                        "compact_purpose": {"type": "string"},
                        "compact_caveats": {"type": "array", "items": {"type": "string"}},
                        "delete_canvas": {"type": "boolean"},
                    },
                },
            },
            {
                "name": "memcanvas_pack",
                "description": "Freeze and lint a capsule.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "canvas_id": {"type": "string"},
                        "purpose": {"type": "string"},
                        "expected_rev": {"type": "integer"},
                        "commit_msg": {"type": "string"},
                        "exported_node_ids": {"type": "array", "items": {"type": "string"}},
                        "caveat_node_ids": {"type": "array", "items": {"type": "string"}},
                        "key_claims": _contract_array("{statement, evidence_node_ids}"),
                        "caveats_and_assumptions": _contract_array("{condition, source_node_ids}"),
                        "assumptions": _contract_array("{statement, scope, source_node_ids}"),
                        "constraints": _contract_array(
                            "{key, value, scope, severity, source_node_ids}"
                        ),
                        "dependencies": _contract_array("{capsule_id, version, reason}"),
                        "open_questions": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["canvas_id", "purpose"],
                },
            },
            {
                "name": "memcanvas_expand",
                "description": "Expand capsule evidence.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "capsule_id": {"type": "string"},
                        "query": {"type": "string"},
                        "token_budget": {"type": "integer"},
                        "max_depth": {"type": "integer"},
                        "via_canvas_id": {"type": "string"},
                    },
                    "required": ["capsule_id"],
                },
            },
            {
                "name": "memcanvas_trace_impact",
                "description": (
                    "Trace downstream impact."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "canvas_id": {"type": "string"},
                        "node_id": {"type": "string"},
                    },
                    "required": ["canvas_id"],
                },
            },
            {
                "name": "memcanvas_memory",
                "description": "Read or update MEMORY.md.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["read", "append", "replace"]},
                        "category": {"type": "string"},
                        "note": {"type": "string"},
                        "content": {"type": "string"},
                    },
                    "required": ["action"],
                },
            },
            {
                "name": "memcanvas_sync_drift",
                "description": "Check drift or refresh hashes.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "canvas_id": {"type": "string"},
                        "action": {
                            "type": "string",
                            "enum": ["analyze", "refresh_fingerprints"],
                        },
                        "node_ids": {"type": "array", "items": {"type": "string"}},
                        "expected_rev": {"type": "integer"},
                        "expected_hashes": {"type": "object"},
                        "expected_file_hashes": {"type": "object"},
                        "base_ref": {"type": "string"},
                        "head_ref": {"type": "string"},
                        "changed_files": {"type": "array", "items": {"type": "string"}},
                        "mark_verified": {"type": "boolean"},
                    },
                    "required": ["canvas_id"],
                },
            },
            {
                "name": "memcanvas_init_repo",
                "description": (
                    "Bind and index a repo."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "repo_root": {"type": "string"},
                        "canvas_id": {"type": "string"},
                        "title": {"type": "string"},
                        "mode": {"type": "string", "enum": ["auto", "new", "existing"]},
                        "write_agent_guides": {"type": "boolean"},
                    },
                },
            },
            {
                "name": "memcanvas_propose",
                "description": "Propose, review or maintain memory.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "canvas_id": {"type": "string"},
                        "action": {
                            "type": "string",
                            "enum": ["propose", "list", "accept", "reject", "maintenance"],
                        },
                        "items": {"type": "array", "items": {"type": "object"}},
                        "proposal_id": {"type": "string"},
                        "expected_rev": {"type": "integer"},
                    },
                    "required": ["canvas_id"],
                },
            },
        ]
        describe_projects(tools)
        if self.profile == "slim":
            return [t for t in tools if t["name"] in _SLIM_TOOL_NAMES]
        return tools

