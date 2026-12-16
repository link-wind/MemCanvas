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
SERVER_INFO = {"name": "memcanvas-mcp", "version": "0.3.0"}
_MEMORY_URI = "memcanvas://workspace/memory"
_ZONES = ("entry", "core", "external", "crosscutting")


def _contract_array(fields: str) -> dict[str, Any]:
    return {"type": "array", "items": {"type": "object"}, "description": fields}


def _scoped_item(item: dict[str, Any]) -> dict[str, Any]:
    """Accept MCP's short scope spelling alongside the native contract domain."""
    normalized = dict(item)
    if "scope" in normalized:
        normalized.setdefault("domain", normalized.pop("scope"))
    return normalized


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


_SLIM_TOOL_NAMES = frozenset(
    {
        "memcanvas_compile",
        "memcanvas_mutate",
        "memcanvas_expand",
        "memcanvas_sync_drift",
        "memcanvas_overview",
    }
)


class MemCanvasMCPServer:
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
        self._epistemic = {t.spec.name: t for t in build_epistemic_canvas_tools(workspace)}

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
        return self.workspace_dir

    def tool_definitions(self) -> list[dict[str, Any]]:
        """Expose compact canvas, memory, proposal, and code drift sync schemas."""
        tools: list[dict[str, Any]] = [
            {
                "name": "memcanvas_overview",
                "description": "List canvases/capsules or inspect one graph, working_rev and lint.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"canvas_id": {"type": "string"}},
                },
            },
            {
                "name": "memcanvas_compile",
                "description": "Compile in one call. Omit canvas_id to auto-route by query.",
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
                "description": "Freeze a versioned capsule and lint its contract.",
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
                "description": "Expand capsule evidence and caveats within a token budget.",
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
                    "Trace downstream nodes and dependent canvases affected by a node change."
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
                "description": "Read, append to, or replace workspace MEMORY.md rules.",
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
                "description": "Analyze code_ref drift and Git impact or refresh reviewed hashes.",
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
                    "Bind a local repo and seed an architecture canvas with code_ref fingerprints "
                    "and MEMORY.md."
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
                "description": "Stage and deduplicate memory, review proposals or run maintenance.",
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
        if self.profile == "slim":
            return [t for t in tools if t["name"] in _SLIM_TOOL_NAMES]
        return tools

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
                if self.workspace_dir is not None:
                    listing["workspace_dir"] = str(self.workspace_dir)
                return listing
            cid = str(canvas_id)
            ws.scope.require(self.actor_id, cid, "read")
            raw = self._epistemic["get_canvas_overview"].handler(
                self.actor_id, {"canvas_id": cid, "include_lint": True}
            )
            # Keep single-canvas overview lean: compact canvas index, drop redundant global capsules
            if isinstance(raw.get("canvases"), list):
                raw["canvases"] = [
                    {"id": c["id"], "title": c["title"]}
                    for c in raw["canvases"]
                    if isinstance(c, dict) and "id" in c
                ]
            raw.pop("available_capsules", None)
            if isinstance(raw.get("lint"), dict):
                lint = raw["lint"]
                raw["lint"] = {
                    "finding_count": lint.get("finding_count", 0),
                    "findings": [
                        {
                            "code": f.get("code"),
                            "severity": f.get("severity"),
                            "node_id": f.get("node_id"),
                            "message": f.get("message"),
                            **({"tier": f["tier"]} if "tier" in f else {}),
                        }
                        for f in (lint.get("findings") or [])
                    ],
                }
            return raw

        if name == "memcanvas_compile":
            raw_cid = arguments.get("canvas_id")
            canvas_id = str(raw_cid) if raw_cid else None
            if canvas_id is not None:
                ws.scope.require(self.actor_id, canvas_id, "read")
            query = str(arguments.get("query", ""))
            include_report = bool(arguments.get("include_report", False))
            compiled = ws.service.compile_context(
                self.actor_id,
                canvas_id=canvas_id,
                query=query,
                token_budget=int(arguments.get("token_budget", 1200)),
                max_canvases=int(arguments.get("max_canvases", 2)),
                focused_node_ids=[str(x) for x in arguments.get("focused_node_ids") or []],
                pinned_node_ids=[str(x) for x in arguments.get("pinned_node_ids") or []],
                include_proposed=bool(arguments.get("include_proposed", False)),
            )
            payload = compiled.model_dump(mode="json")
            # Strip bulky UI-only per-node decision arrays by default to keep MCP context slim.
            if not include_report and isinstance(payload.get("report"), dict):
                rep = payload["report"]
                payload["report"] = {
                    "routed_canvases": rep.get("routed_canvases", []),
                    "cache_hit": rep.get("cache_hit", False),
                    "composition_findings": rep.get("composition_findings", []),
                }
            target_cid = canvas_id or (compiled.canvas_id or None)
            if query.strip() and target_cid:
                hits = ws.canvas.search(self.actor_id, query, canvas_ids=[target_cid], limit=8)
                if hits:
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
                    self.actor_id, str(inspect_ref), via_canvas_id=target_cid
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
                    cap_node, next_rev, comp_findings = ws.service.import_capsule(
                        self.actor_id,
                        cid,
                        cap_id,
                        expected_rev=rev_before,
                        node_id=arguments.get("import_node_id"),
                    )
                    placement = {
                        field: arguments[f"import_{field}"]
                        for field in ("zone", "extension_point")
                        if f"import_{field}" in arguments
                    }
                    if placement:
                        if "zone" in placement and placement["zone"] not in _ZONES:
                            raise InvalidReferenceError("Invalid import_zone.")
                        if not isinstance(placement.get("extension_point", False), (bool, str)):
                            raise InvalidReferenceError("Invalid import_extension_point.")
                        cap_node, next_rev = ws.canvas.upsert_node(
                            self.actor_id,
                            cid,
                            expected_rev=next_rev,
                            node_id=cap_node.id,
                            kind=cap_node.kind,
                            title=cap_node.title,
                            content=cap_node.content,
                            source_ref=cap_node.source_ref,
                            status=cap_node.status,
                            progress=cap_node.progress,
                            attachments=cap_node.attachments,
                            metadata={**cap_node.metadata, **placement},
                        )
                    imported_info = {
                        "node_id": cap_node.id,
                        "capsule_id": cap.id,
                        "source_canvas_id": cap.source_canvas_id,
                        "source_version": cap.source_version,
                        "working_rev": next_rev,
                        "composition_findings": [
                            f.model_dump(mode="json") for f in comp_findings
                        ],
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
            constraints = [_scoped_item(c) for c in arguments.get("constraints") or []]
            for constraint in constraints:
                if constraint.get("key") and constraint.get("value") is not None:
                    constraint.setdefault("statement", f"{constraint['key']}={constraint['value']}")
            dependencies = [dict(d) for d in arguments.get("dependencies") or []]
            for dep in dependencies:
                if "version" in dep:
                    upstream = ws.store.get_capsule(dep["capsule_id"])
                    ws.scope.require(self.actor_id, upstream.source_canvas_id, "read")
                    if str(dep.pop("version")) != str(upstream.source_version):
                        raise InvalidReferenceError("Dependency version does not match capsule.")
                    dep["source_canvas_id"] = upstream.source_canvas_id
                    dep["source_version"] = upstream.source_version
            contract = CapsuleContract.model_validate(
                {
                    "purpose": str(arguments["purpose"]),
                    "key_claims": key_claims,
                    "caveats_and_assumptions": caveats_and_assumptions,
                    "assumptions": [_scoped_item(a) for a in arguments.get("assumptions") or []],
                    "constraints": constraints,
                    "dependencies": dependencies,
                    "open_questions": [str(q) for q in arguments.get("open_questions") or []],
                    "exported_node_ids": exported_ids,
                }
            )
            expected_rev = (
                int(arguments["expected_rev"])
                if arguments.get("expected_rev") is not None
                else cvs.working_rev
            )
            cap, new_rev = ws.service.pack_capsule(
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
                    self.actor_id, args.canvas_id, base_dir=self.workspace_dir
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
