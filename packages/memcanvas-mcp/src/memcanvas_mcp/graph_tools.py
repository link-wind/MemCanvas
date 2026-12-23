"""Graph operations exposed by the local MCP server."""
from typing import Any

from memcanvas.domain.errors import InvalidReferenceError
from memcanvas.domain.models import CapsuleContract
from memcanvas.engine.compaction import compact_subcanvas
from memcanvas.engine.graph_edits import create_canvas, mutate_graph
from memcanvas.engine.graph_queries import get_canvas_overview, trace_impact

from .project_resolver import visible_node
from .tool_definitions import _ZONES


def _scoped_item(item: dict[str, Any]) -> dict[str, Any]:
    """Accept MCP's short scope spelling alongside the native contract domain."""
    normalized = dict(item)
    if "scope" in normalized:
        normalized.setdefault("domain", normalized.pop("scope"))
    return normalized


class GraphTools:
    def _graph_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        ws = self.workspace

        if name == "memcanvas_overview":
            canvas_id = arguments.get("canvas_id")
            if not canvas_id:
                listing = get_canvas_overview(self.workspace,self.actor_id, {})
                listing["capsules"] = listing.pop("available_capsules")
                listing["hierarchy_edges"] = ws.store.list_active_hierarchy_edges()
                listing["canvas_stats"] = ws.store.list_canvas_stats()
                if self.workspace_dir is not None:
                    listing["workspace_dir"] = str(self.workspace_dir)
                return listing
            cid = str(canvas_id)
            ws.scope.require(self.actor_id, cid, "read")
            raw = get_canvas_overview(self.workspace,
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
                if visible_node(ws, inspected):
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
                    created_canvas = create_canvas(self.workspace,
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

                result = mutate_graph(self.workspace,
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
            return trace_impact(self.workspace,
                self.actor_id,
                {"canvas_id": canvas_id, "node_id": arguments.get("node_id")},
            )

        raise ValueError(f"Unknown MCP tool: {name}")
