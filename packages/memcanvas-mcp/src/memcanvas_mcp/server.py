"""Lean MCP JSON-RPC 2.0 server for Codex and Claude Code."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Literal, TextIO

from memcanvas.domain.errors import InvalidReferenceError, MemCanvasError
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
from memcanvas.storage.project_repo import current_project, project_directory
from memcanvas.workspace import MemCanvasWorkspace

from .graph_tools import GraphTools
from .project_resolver import resolve_project
from .thread_read import thread_read
from .tool_definitions import _SLIM_TOOL_NAMES as _SLIM_TOOL_NAMES
from .tool_definitions import (
    ToolDefinitions,
    _InitRepoArguments,
    _MemoryArguments,
    _ProposeArguments,
    _SyncDriftArguments,
)

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "memcanvas-mcp", "version": "0.3.0"}
_MEMORY_URI = "memcanvas://workspace/memory"


class MemCanvasMCPServer(ToolDefinitions, GraphTools):
    """MCP plugin exposing MemCanvas contractual memory and coding sync."""

    def __init__(
        self,
        workspace: MemCanvasWorkspace,
        *,
        actor_id: str = "mcp_agent",
        workspace_dir: Path | None = None,
        profile: Literal["full", "slim"] = "full",
    ) -> None:
        self.workspace = workspace
        self.actor_id = actor_id
        self.profile: Literal["full", "slim"] = profile
        if workspace_dir is None and workspace.store.db_path != ":memory:":
            workspace_dir = Path(workspace.store.db_path).expanduser().resolve().parent
        self.workspace_dir: Path | None = (
            workspace_dir.expanduser().resolve() if workspace_dir is not None else None
        )

    @classmethod
    def from_workspace_dir(
        cls,
        workspace_dir: str | Path,
        *,
        actor_id: str = "mcp_agent",
        profile: Literal["full", "slim"] = "full",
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
        return cls(ws, actor_id=actor_id, workspace_dir=path, profile=profile)

    def _require_workspace_dir(self) -> Path:
        if self.workspace_dir is None:
            raise InvalidReferenceError("This operation requires a disk-backed workspace.")
        return project_directory(self.workspace_dir, current_project.get())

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
            with resolve_project(self.workspace, name, arguments) as args:
                return self._call_tool(name, args)

    def _call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        ws = self.workspace

        if name == "memcanvas_thread_read":
            return thread_read(ws, self.actor_id, arguments)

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
                surface="mcp",
            )

        if name == "memcanvas_propose":
            args = _ProposeArguments.model_validate(arguments)
            if args.action == "list":
                proposals = ws.service.list_proposals(self.actor_id, args.canvas_id)
                return {
                    "canvas_id": args.canvas_id,
                    "proposals": [p.model_dump(mode="json") for p in proposals],
                }
            if args.action == "maintenance":
                report = ws.service.maintenance_report(
                    self.actor_id, args.canvas_id,
                    base_dir=self._require_workspace_dir() if self.workspace_dir else None
                )
                return report.model_dump(mode="json")
            if args.action == "propose":
                if not args.items:
                    raise InvalidReferenceError("action='propose' requires non-empty items list.")
                proposal = ws.service.propose_memory(
                    self.actor_id,
                    args.canvas_id,
                    args.items,
                    expected_rev=args.expected_rev,
                )
                return proposal.model_dump(mode="json")
            if not args.proposal_id:
                raise InvalidReferenceError(
                    f"action='{args.action}' requires proposal_id."
                )
            rev = (
                args.expected_rev
                if args.expected_rev is not None
                else ws.store.get_canvas(args.canvas_id).working_rev
            )
            return ws.service.review_proposal(
                self.actor_id,
                args.canvas_id,
                args.proposal_id,
                decision=args.action,
                expected_rev=rev,
            )

        return self._graph_tool(name, arguments)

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
                            {
                                "type": "text",
                                "text": json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                            }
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
