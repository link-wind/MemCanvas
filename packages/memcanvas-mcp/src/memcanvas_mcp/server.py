"""Lean 6-tool MCP JSON-RPC 2.0 server for Codex & Claude Code (reuses host search/file tools)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, TextIO

from memcanvas.domain.models import CapsuleContract
from memcanvas.runtime.toolsets import build_epistemic_canvas_tools, run_epistemic_lint
from memcanvas.workspace import MemCanvasWorkspace

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "memcanvas-mcp", "version": "0.1.0"}


class MemCanvasMCPServer:
    """Minimal, high-leverage 6-tool MCP plugin exposing MemCanvas contractual memory."""

    def __init__(
        self,
        workspace: MemCanvasWorkspace,
        *,
        actor_id: str = "mcp_agent",
    ) -> None:
        self.workspace = workspace
        self.actor_id = actor_id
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
        ws = MemCanvasWorkspace(path / "memcanvas.db")
        return cls(ws, actor_id=actor_id)

    def _ensure_access(self, canvas_id: str, role: str = "admin") -> None:
        ws = self.workspace
        ws.store.get_canvas(canvas_id)
        if not ws.scope.has_role(self.actor_id, canvas_id, role):  # type: ignore[arg-type]
            ws.scope.grant(self.actor_id, canvas_id, "admin")

    def tool_definitions(self) -> list[dict[str, Any]]:
        """Expose 6 orthogonal cognitive memory primitives (zero overlap with host tools)."""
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
                    },
                    "required": ["canvas_id"],
                },
            },
            {
                "name": "memcanvas_mutate",
                "description": (
                    "Atomically create a new canvas (optional) and/or batch-upsert universal "
                    "nodes (module, artifact, reference, decision, evidence; plus legacy claim/"
                    "question) with optional progress ('planned'|'building'|'verified'|'blocked'|"
                    "'stale') and multimodal attachments (image, html, code_ref with auto SHA-256 "
                    "fingerprinting, repo, url, doc), link semantic edges (depends_on, implements, "
                    "references, supports, qualifies, contradicts, supersedes, cites) using "
                    "temp_id aliases like '$mod1', and archive obsolete nodes. Returns live lint "
                    "and code drift diagnostics."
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
        ]

    def resource_definitions(self) -> list[dict[str, Any]]:
        resources: list[dict[str, Any]] = [
            {
                "uri": "memcanvas://workspace/summary",
                "name": "Workspace Summary",
                "description": "Overview of canvases and published capsules",
                "mimeType": "application/json",
            }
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
        ws = self.workspace

        if name == "memcanvas_overview":
            canvas_id = arguments.get("canvas_id")
            if not canvas_id:
                return self._epistemic["list_canvases"].handler(self.actor_id, {})
            cid = str(canvas_id)
            self._ensure_access(cid, "read")
            overview = self._epistemic["get_canvas_overview"].handler(
                self.actor_id, {"canvas_id": cid}
            )
            overview["lint"] = run_epistemic_lint(ws, self.actor_id, cid)
            return overview

        if name == "memcanvas_compile":
            canvas_id = str(arguments["canvas_id"])
            self._ensure_access(canvas_id, "read")
            compiled = ws.compiler.compile(
                self.actor_id,
                canvas_id,
                query=str(arguments.get("query", "")),
                token_budget=int(arguments.get("token_budget", 1200)),
            )
            return compiled.model_dump(mode="json")

        if name == "memcanvas_mutate":
            canvas_id = arguments.get("canvas_id")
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
            self._ensure_access(cid, "write")
            result = self._epistemic["mutate_graph"].handler(
                self.actor_id,
                {
                    "canvas_id": cid,
                    "expected_rev": arguments.get("expected_rev"),
                    "upsert_nodes": arguments.get("upsert_nodes") or [],
                    "link_edges": arguments.get("link_edges") or [],
                    "archive_node_ids": arguments.get("archive_node_ids") or [],
                },
            )
            if created_canvas is not None:
                result["created_canvas"] = created_canvas
            return result

        if name == "memcanvas_pack":
            canvas_id = str(arguments["canvas_id"])
            self._ensure_access(canvas_id, "write")
            cvs = ws.store.get_canvas(canvas_id)
            nodes_by_id = {n.id: n for n in ws.canvas.list_working_nodes(self.actor_id, canvas_id)}
            exported_ids = [str(x) for x in arguments.get("exported_node_ids") or []]
            caveat_ids = [str(x) for x in arguments.get("caveat_node_ids") or []]
            contract = CapsuleContract.model_validate(
                {
                    "purpose": str(arguments["purpose"]),
                    "key_claims": [
                        {
                            "statement": nodes_by_id[nid].title if nid in nodes_by_id else nid,
                            "evidence_node_ids": [nid],
                        }
                        for nid in exported_ids
                    ],
                    "caveats_and_assumptions": [
                        {
                            "condition": nodes_by_id[nid].title if nid in nodes_by_id else nid,
                            "source_node_ids": [nid],
                        }
                        for nid in caveat_ids
                    ],
                    "open_questions": [str(q) for q in arguments.get("open_questions") or []],
                    "exported_node_ids": exported_ids,
                }
            )
            cap, new_rev = ws.composition.pack_canvas(
                self.actor_id,
                canvas_id,
                contract,
                expected_rev=cvs.working_rev,
            )
            return {"capsule": cap.model_dump(mode="json"), "working_rev": new_rev}

        if name == "memcanvas_expand":
            capsule_id = str(arguments["capsule_id"])
            cap = ws.store.get_capsule(capsule_id)
            self._ensure_access(cap.source_canvas_id, "read")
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
            self._ensure_access(canvas_id, "read")
            return self._epistemic["trace_impact"].handler(
                self.actor_id,
                {"canvas_id": canvas_id, "node_id": arguments.get("node_id")},
            )

        raise ValueError(f"Unknown MCP tool: {name}")

    def read_resource(self, uri: str) -> dict[str, Any]:
        if uri == "memcanvas://workspace/summary":
            summary = self.call_tool("memcanvas_overview", {})
            return {
                "uri": uri,
                "mimeType": "application/json",
                "text": json.dumps(summary, ensure_ascii=False, indent=2),
            }
        if uri.startswith("memcanvas://canvas/") and uri.endswith("/context"):
            canvas_id = uri.removeprefix("memcanvas://canvas/").removesuffix("/context")
            self._ensure_access(canvas_id, "read")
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
