"""Lean MCP JSON-RPC 2.0 server for Codex and Claude Code."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Literal, TextIO

from memcanvas.domain.errors import InvalidReferenceError, MemCanvasError
from memcanvas.domain.models import CapsuleContract
from memcanvas.engine.compaction import compact_subcanvas
from memcanvas.engine.memory import (
    append_workspace_memory,
    read_workspace_memory,
    write_workspace_memory,
)
from memcanvas.engine.repo_sync import (
    analyze_canvas_drift,
    bind_workspace_repo,
    ensure_project_workspace_gitignore,
    init_canvas_from_repo,
    refresh_canvas_code_refs,
    write_workspace_meta,
)
from memcanvas.runtime.toolsets import build_epistemic_canvas_tools
from memcanvas.workspace import MemCanvasWorkspace
from pydantic import BaseModel

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "memcanvas-mcp", "version": "0.1.0"}
_MEMORY_URI = "memcanvas://workspace/memory"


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


class MemCanvasMCPServer:
    """MCP plugin exposing MemCanvas contractual memory and coding sync."""

    def __init__(
        self,
        workspace: MemCanvasWorkspace,
        *,
        actor_id: str = "mcp_agent",
        workspace_dir: Path | None = None,
    ) -> None:
        self.workspace = workspace
        self.actor_id = actor_id
        if workspace_dir is None and workspace.store.db_path != ":memory:":
            workspace_dir = Path(workspace.store.db_path).expanduser().resolve().parent
        self.workspace_dir: Path | None = (
            workspace_dir.expanduser().resolve() if workspace_dir is not None else None
        )
        self._epistemic = {t.spec.name: t for t in build_epistemic_canvas_tools(workspace)}

    @classmethod
    def from_workspace_dir(
        cls,
        workspace_dir: str | Path,
        *,
        actor_id: str = "mcp_agent",
    ) -> MemCanvasMCPServer:
        path = Path(workspace_dir).expanduser().resolve()
        path.mkdir(parents=True, exist_ok=True)
        (path / "corpus").mkdir(exist_ok=True)
        (path / "artifacts").mkdir(exist_ok=True)
        meta_file = path / "workspace.json"
        if not meta_file.exists():
            meta = {"name": path.name, "schema_version": 1, "default_actor": "human"}
            write_workspace_meta(path, meta)
        ws = MemCanvasWorkspace(path / "memcanvas.db")
        return cls(ws, actor_id=actor_id, workspace_dir=path)

    def _require_workspace_dir(self) -> Path:
        if self.workspace_dir is None:
            raise InvalidReferenceError("This operation requires a disk-backed workspace.")
        return self.workspace_dir

    def tool_definitions(self) -> list[dict[str, Any]]:
        """Expose canvas operations, workspace memory, and code drift sync."""
        return [
            {
                "name": "memcanvas_overview",
                "description": (
                    "Inspect the workspace or a specific canvas. Omit canvas_id to list all "
                    "canvases and capsules; pass canvas_id to get topology, working_rev, "
                    "nodes/edges, and zero-LLM epistemic lint diagnostics."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {"canvas_id": {"type": "string"}},
                },
            },
            {
                "name": "memcanvas_compile",
                "description": (
                    "Compile token-budgeted working memory for a canvas and query (plus optional "
                    "full-text hits and capsule expansion_hints for hidden caveats)."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "canvas_id": {"type": "string"},
                        "query": {"type": "string", "default": ""},
                        "token_budget": {"type": "integer", "default": 1200},
                        "focused_node_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "default": [],
                        },
                        "pinned_node_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "default": [],
                        },
                        "inspect_node_ref": {"type": "string"},
                    },
                    "required": ["canvas_id"],
                },
            },
            {
                "name": "memcanvas_mutate",
                "description": (
                    "Atomically create a new canvas (optional), batch-upsert universal nodes "
                    "(module, artifact, reference, decision, evidence; plus legacy claim/question) "
                    "with progress & multimodal attachments, link semantic edges using $temp_id "
                    "aliases, archive nodes, import/upgrade a Capsule onto the canvas "
                    "(import_capsule_id), fold a dense cluster into a sub-canvas Capsule "
                    "(compact_node_ids), or delete an unreferenced canvas (delete_canvas=true). "
                    "Returns live lint and code drift diagnostics."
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
                                    "attachments": {
                                        "type": "array",
                                        "items": {
                                            "type": "object",
                                            "properties": {
                                                "id": {"type": "string"},
                                                "type": {
                                                    "type": "string",
                                                    "enum": [
                                                        "image",
                                                        "html",
                                                        "code_ref",
                                                        "repo",
                                                        "url",
                                                        "doc",
                                                    ],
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
                                        },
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
                        "archive_node_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "import_capsule_id": {
                            "type": "string",
                            "description": (
                                "Mount an immutable Capsule onto canvas_id (pass import_node_id "
                                "to upgrade an existing mounted capsule node in-place)."
                            ),
                        },
                        "import_node_id": {"type": "string"},
                        "compact_node_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": (
                                "Atomically fold >=2 nodes into a new sub-canvas Capsule "
                                "with automatic edge rewiring."
                            ),
                        },
                        "compact_subcanvas_title": {"type": "string"},
                        "compact_purpose": {"type": "string"},
                        "compact_caveats": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "delete_canvas": {
                            "type": "boolean",
                            "default": False,
                            "description": (
                                "Delete canvas_id when unreferenced by active/frozen capsules."
                            ),
                        },
                    },
                },
            },
            {
                "name": "memcanvas_pack",
                "description": (
                    "Freeze a canvas into an immutable versioned Capsule and run the deterministic "
                    "Contract Linter to flag undisclosed contradictions or caveats."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "canvas_id": {"type": "string"},
                        "purpose": {"type": "string"},
                        "expected_rev": {"type": "integer"},
                        "commit_msg": {"type": "string", "default": "pack_canvas"},
                        "exported_node_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "default": [],
                        },
                        "caveat_node_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "default": [],
                        },
                        "key_claims": {
                            "type": "array",
                            "items": {"type": "object"},
                        },
                        "caveats_and_assumptions": {
                            "type": "array",
                            "items": {"type": "object"},
                        },
                        "open_questions": {
                            "type": "array",
                            "items": {"type": "string"},
                            "default": [],
                        },
                    },
                    "required": ["canvas_id", "purpose"],
                },
            },
            {
                "name": "memcanvas_expand",
                "description": (
                    "Expand an imported Capsule's underlying snapshot evidence and caveat edges "
                    "on demand within a token budget."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "capsule_id": {"type": "string"},
                        "query": {"type": "string", "default": ""},
                        "token_budget": {"type": "integer", "default": 1200},
                        "max_depth": {"type": "integer", "default": 2},
                        "via_canvas_id": {"type": "string"},
                    },
                    "required": ["capsule_id"],
                },
            },
            {
                "name": "memcanvas_trace_impact",
                "description": (
                    "Trace exact downstream nodes and dependent canvases affected if a node "
                    "or claim is refuted or updated, leaving unrelated subgraphs dormant."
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
                "description": (
                    "Read workspace MEMORY.md, append a durable engineering note, "
                    "or replace its Markdown content."
                ),
                "inputSchema": _MemoryArguments.model_json_schema(),
            },
            {
                "name": "memcanvas_sync_drift",
                "description": (
                    "Analyze mounted code drift, Git changes and downstream impact, or "
                    "refresh fingerprints for changes already reviewed."
                ),
                "inputSchema": _SyncDriftArguments.model_json_schema(),
            },
            {
                "name": "memcanvas_init_repo",
                "description": (
                    "Bind a local repository (optional if already bound) and initialize a "
                    "starter or existing-codebase architecture canvas with static import edges, "
                    "code_ref SHA-256 fingerprints, MEMORY.md draft, and onboarding prompt."
                ),
                "inputSchema": _InitRepoArguments.model_json_schema(),
            },
        ]

    def resource_definitions(self) -> list[dict[str, Any]]:
        resources: list[dict[str, Any]] = [
            {
                "uri": "memcanvas://workspace/summary",
                "name": "Workspace Summary",
                "description": "Overview of canvases and published capsules",
                "mimeType": "application/json",
            },
            {
                "uri": _MEMORY_URI,
                "name": "Workspace Memory",
                "description": "Persistent workspace engineering rules and preferences",
                "mimeType": "text/markdown",
            },
        ]
        for cvs in self.workspace.store.list_canvases():
            resources.append(
                {
                    "uri": f"memcanvas://canvas/{cvs.id}/context",
                    "name": f"Compiled Context: {cvs.title}",
                    "description": f"Working memory snapshot for canvas {cvs.id}",
                    "mimeType": "text/markdown",
                }
            )
        return resources

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        with self.workspace.scope.as_local_owner(self.actor_id):
            return self._call_tool(name, arguments)

    def _call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        ws = self.workspace

        if name == "memcanvas_overview":
            canvas_id = arguments.get("canvas_id")
            if not canvas_id:
                listing = self._epistemic["get_canvas_overview"].handler(self.actor_id, {})
                listing["capsules"] = listing.pop("available_capsules")
                listing["hierarchy_edges"] = ws.store.list_active_hierarchy_edges()
                listing["canvas_stats"] = ws.store.list_canvas_stats()
                return listing
            cid = str(canvas_id)
            ws.scope.require(self.actor_id, cid, "read")
            return self._epistemic["get_canvas_overview"].handler(
                self.actor_id, {"canvas_id": cid, "include_lint": True}
            )

        if name == "memcanvas_compile":
            canvas_id = str(arguments["canvas_id"])
            ws.scope.require(self.actor_id, canvas_id, "read")
            query = str(arguments.get("query", ""))
            compiled = ws.compiler.compile(
                self.actor_id,
                canvas_id,
                query=query,
                token_budget=int(arguments.get("token_budget", 1200)),
                focused_node_ids=[str(x) for x in arguments.get("focused_node_ids") or []],
                pinned_node_ids=[str(x) for x in arguments.get("pinned_node_ids") or []],
            )
            payload = compiled.model_dump(mode="json")
            if query.strip():
                hits = ws.canvas.search(self.actor_id, query, canvas_ids=[canvas_id], limit=8)
                payload["search_hits"] = [
                    {
                        "node_id": n.id,
                        "kind": n.kind,
                        "title": n.title,
                        "score": round(score, 4),
                    }
                    for n, score in hits
                ]
            inspect_ref = arguments.get("inspect_node_ref")
            if inspect_ref:
                inspected = ws.canvas.read_node(
                    self.actor_id, str(inspect_ref), via_canvas_id=canvas_id
                )
                payload["inspected_node"] = inspected.model_dump(mode="json")
            return payload

        if name == "memcanvas_mutate":
            canvas_id = arguments.get("canvas_id")
            if arguments.get("delete_canvas"):
                if not canvas_id:
                    raise ValueError("canvas_id is required when delete_canvas=true")
                cid = str(canvas_id)
                ws.scope.require(self.actor_id, cid, "admin")
                return ws.canvas.delete_canvas(self.actor_id, cid)

            with ws.store.transaction():
                created_canvas: dict[str, Any] | None = None
                if arguments.get("create_canvas_title"):
                    created_canvas = self._epistemic["create_canvas"].handler(
                        self.actor_id,
                        {
                            "title": str(arguments["create_canvas_title"]),
                            "description": str(arguments.get("create_canvas_description", "")),
                            "canvas_id": str(canvas_id) if canvas_id else None,
                        },
                    )
                    canvas_id = created_canvas["canvas_id"]
                if not canvas_id:
                    raise ValueError("Provide either canvas_id or create_canvas_title")
                cid = str(canvas_id)
                ws.scope.require(self.actor_id, cid, "write")

                compact_ids = [str(x) for x in arguments.get("compact_node_ids") or []]
                if compact_ids:
                    return compact_subcanvas(
                        ws,
                        self.actor_id,
                        cid,
                        compact_ids,
                        subcanvas_title=arguments.get("compact_subcanvas_title"),
                        purpose=arguments.get("compact_purpose"),
                        caveats=arguments.get("compact_caveats"),
                        expected_rev=arguments.get("expected_rev"),
                    )

                imported_info: dict[str, Any] | None = None
                if arguments.get("import_capsule_id"):
                    cap_id = str(arguments["import_capsule_id"])
                    cap = ws.store.get_capsule(cap_id)
                    ws.scope.require(self.actor_id, cap.source_canvas_id, "read")
                    rev_before = (
                        int(arguments["expected_rev"])
                        if arguments.get("expected_rev") is not None
                        else ws.store.get_canvas(cid).working_rev
                    )
                    cap_node, next_rev = ws.composition.import_capsule(
                        self.actor_id,
                        cid,
                        cap_id,
                        expected_rev=rev_before,
                        node_id=arguments.get("import_node_id"),
                    )
                    imported_info = {
                        "node_id": cap_node.id,
                        "capsule_id": cap.id,
                        "source_canvas_id": cap.source_canvas_id,
                        "source_version": cap.source_version,
                        "working_rev": next_rev,
                    }
                    if (
                        not arguments.get("upsert_nodes")
                        and not arguments.get("link_edges")
                        and not arguments.get("archive_node_ids")
                    ):
                        out: dict[str, Any] = {
                            "canvas_id": cid,
                            "working_rev": next_rev,
                            "imported_capsule": imported_info,
                        }
                        if created_canvas is not None:
                            out["created_canvas"] = created_canvas
                        return out

                result = self._epistemic["mutate_graph"].handler(
                    self.actor_id,
                    {
                        "canvas_id": cid,
                        "expected_rev": (
                            imported_info["working_rev"]
                            if imported_info is not None
                            else arguments.get("expected_rev")
                        ),
                        "upsert_nodes": arguments.get("upsert_nodes") or [],
                        "link_edges": arguments.get("link_edges") or [],
                        "archive_node_ids": arguments.get("archive_node_ids") or [],
                    },
                )
                if created_canvas is not None:
                    result["created_canvas"] = created_canvas
                if imported_info is not None:
                    result["imported_capsule"] = imported_info
                return result

        if name == "memcanvas_pack":
            canvas_id = str(arguments["canvas_id"])
            ws.scope.require(self.actor_id, canvas_id, "write")
            cvs = ws.store.get_canvas(canvas_id)
            nodes_by_id = {n.id: n for n in ws.canvas.list_working_nodes(self.actor_id, canvas_id)}
            exported_ids = [str(x) for x in arguments.get("exported_node_ids") or []]
            caveat_ids = [str(x) for x in arguments.get("caveat_node_ids") or []]
            raw_claims = arguments.get("key_claims")
            raw_caveats = arguments.get("caveats_and_assumptions")
            key_claims = (
                raw_claims
                if isinstance(raw_claims, list)
                else [
                    {
                        "statement": nodes_by_id[nid].title if nid in nodes_by_id else nid,
                        "evidence_node_ids": [nid],
                    }
                    for nid in exported_ids
                ]
            )
            caveats_and_assumptions = (
                raw_caveats
                if isinstance(raw_caveats, list)
                else [
                    {
                        "condition": nodes_by_id[nid].title if nid in nodes_by_id else nid,
                        "source_node_ids": [nid],
                    }
                    for nid in caveat_ids
                ]
            )
            contract = CapsuleContract.model_validate(
                {
                    "purpose": str(arguments["purpose"]),
                    "key_claims": key_claims,
                    "caveats_and_assumptions": caveats_and_assumptions,
                    "open_questions": [str(q) for q in arguments.get("open_questions") or []],
                    "exported_node_ids": exported_ids,
                }
            )
            expected_rev = (
                int(arguments["expected_rev"])
                if arguments.get("expected_rev") is not None
                else cvs.working_rev
            )
            cap, new_rev = ws.composition.pack_canvas(
                self.actor_id,
                canvas_id,
                contract,
                expected_rev=expected_rev,
                commit_msg=str(arguments.get("commit_msg") or "pack_canvas"),
            )
            return {"capsule": cap.model_dump(mode="json"), "working_rev": new_rev}

        if name == "memcanvas_expand":
            capsule_id = str(arguments["capsule_id"])
            cap = ws.store.get_capsule(capsule_id)
            ws.scope.require(self.actor_id, cap.source_canvas_id, "read")
            res = ws.composition.expand_capsule(
                self.actor_id,
                capsule_id,
                query=str(arguments.get("query", "")),
                token_budget=int(arguments.get("token_budget", 1200)),
                max_depth=int(arguments.get("max_depth", 2)),
                via_canvas_id=arguments.get("via_canvas_id"),
            )
            return res.model_dump(mode="json")

        if name == "memcanvas_trace_impact":
            canvas_id = str(arguments["canvas_id"])
            ws.scope.require(self.actor_id, canvas_id, "read")
            return self._epistemic["trace_impact"].handler(
                self.actor_id,
                {"canvas_id": canvas_id, "node_id": arguments.get("node_id")},
            )

        if name == "memcanvas_memory":
            args = _MemoryArguments.model_validate(arguments)
            directory = self._require_workspace_dir()
            if args.action == "read":
                return {"content": read_workspace_memory(directory)}
            if args.action == "append":
                if not args.note or not args.note.strip():
                    raise InvalidReferenceError("Appending memory requires a non-empty note.")
                added, path = append_workspace_memory(
                    directory, category=args.category or "Preference", note=args.note
                )
                return {"saved": added, "path": str(path)}
            if args.content is None:
                raise InvalidReferenceError("Replacing memory requires content.")
            path = write_workspace_memory(directory, args.content)
            return {"saved": True, "path": str(path)}

        if name == "memcanvas_sync_drift":
            args = _SyncDriftArguments.model_validate(arguments)
            directory = self._require_workspace_dir()
            if args.action == "analyze":
                ws.scope.require(self.actor_id, args.canvas_id, "read")
                return analyze_canvas_drift(
                    ws,
                    directory,
                    self.actor_id,
                    args.canvas_id,
                    base_ref=args.base_ref,
                    head_ref=args.head_ref,
                    changed_files=args.changed_files,
                )
            ws.scope.require(self.actor_id, args.canvas_id, "write")
            return refresh_canvas_code_refs(
                ws,
                directory,
                self.actor_id,
                args.canvas_id,
                node_ids=args.node_ids,
                expected_rev=args.expected_rev,
                expected_hashes=args.expected_hashes,
                expected_file_hashes=args.expected_file_hashes,
                mark_verified=args.mark_verified,
            )

        if name == "memcanvas_init_repo":
            args = _InitRepoArguments.model_validate(arguments)
            directory = self._require_workspace_dir()
            if args.repo_root is not None:
                binding = bind_workspace_repo(directory, args.repo_root, allow_any_repo=True)
                if binding.get("repo_root"):
                    ensure_project_workspace_gitignore(directory, Path(binding["repo_root"]))
            if args.canvas_id is not None:
                ws.scope.require(self.actor_id, args.canvas_id, "admin")
            return init_canvas_from_repo(
                ws,
                directory,
                self.actor_id,
                canvas_id=args.canvas_id,
                title=args.title,
                mode=args.mode,
                write_agent_guides=args.write_agent_guides,
            )

        raise ValueError(f"Unknown MCP tool: {name}")

    def read_resource(self, uri: str) -> dict[str, Any]:
        if uri == _MEMORY_URI:
            return {
                "uri": uri,
                "mimeType": "text/markdown",
                "text": read_workspace_memory(self._require_workspace_dir()),
            }
        if uri == "memcanvas://workspace/summary":
            summary = self.call_tool("memcanvas_overview", {})
            return {
                "uri": uri,
                "mimeType": "application/json",
                "text": json.dumps(summary, ensure_ascii=False, indent=2),
            }
        if uri.startswith("memcanvas://canvas/") and uri.endswith("/context"):
            canvas_id = uri.removeprefix("memcanvas://canvas/").removesuffix("/context")
            with self.workspace.scope.as_local_owner(self.actor_id):
                compiled = self.workspace.compiler.compile(
                    self.actor_id, canvas_id, query="", token_budget=1600
                )
            return {
                "uri": uri,
                "mimeType": "text/markdown",
                "text": compiled.text,
            }
        raise ValueError(f"Unknown MCP resource URI: {uri}")

    def handle_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Process a single JSON-RPC 2.0 request or notification."""
        method = message.get("method")
        req_id = message.get("id")
        params = message.get("params") or {}

        if req_id is None:
            return None

        try:
            if method == "initialize":
                result: Any = {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {}, "resources": {}},
                    "serverInfo": SERVER_INFO,
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self.tool_definitions()}
            elif method == "tools/call":
                tool_name = str(params["name"])
                tool_args = dict(params.get("arguments") or {})
                try:
                    data = self.call_tool(tool_name, tool_args)
                    result = {
                        "content": [
                            {"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}
                        ],
                        "isError": False,
                    }
                except MemCanvasError as exc:
                    result = {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(exc.to_dict(), ensure_ascii=False),
                            }
                        ],
                        "isError": True,
                    }
                except Exception as exc:
                    result = {
                        "content": [{"type": "text", "text": f"Error: {exc}"}],
                        "isError": True,
                    }
            elif method == "resources/list":
                result = {"resources": self.resource_definitions()}
            elif method == "resources/read":
                uri = str(params["uri"])
                result = {"contents": [self.read_resource(uri)]}
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }

            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32603, "message": str(exc)},
            }

    def run_stdio(
        self,
        stdin: TextIO = sys.stdin,
        stdout: TextIO = sys.stdout,
    ) -> None:
        """Serve newline-delimited JSON-RPC 2.0 frames over stdio."""
        for raw_line in stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError as exc:
                err = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
                stdout.write(json.dumps(err, ensure_ascii=False) + "\n")
                stdout.flush()
                continue

            resp = self.handle_message(msg)
            if resp is not None:
                stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                stdout.flush()
