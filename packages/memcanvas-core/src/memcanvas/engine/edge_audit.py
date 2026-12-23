from __future__ import annotations

from typing import Any

import networkx as nx

from memcanvas.domain.models import NodeRef
from memcanvas.engine.canvas_engine import _DAG_EDGE_RELATIONS, semantic_edge_mismatch_reason


def audit_edges(workspace, actor_id, canvas_id, nodes_by_id, edges, nodes):
    incoming_by_dst: dict[str, list[tuple[str, str]]] = {}
    outgoing_by_src: dict[str, list[tuple[str, str]]] = {}
    connected_node_ids: set[str] = set()
    findings: list[dict[str, Any]] = []
    seen_edge_keys: set[tuple[str, str, str]] = set()
    dag = nx.DiGraph()
    check_shortcuts = len(edges) >= 12 or len(edges) > max(8, int(len(nodes) * 1.8))
    dependency_ids: dict[tuple[str, str], str] = {}

    for e in edges:
        src = NodeRef.parse(e.src_ref)
        dst = NodeRef.parse(e.dst_ref)
        edge_key = (e.src_ref, e.dst_ref, str(e.relation))
        if edge_key in seen_edge_keys:
            findings.append(
                {
                    "code": "DUPLICATE_EDGE",
                    "severity": "warning",
                    "edge_id": e.id,
                    "message": (
                        f"Duplicate {e.relation} edge from '{e.src_ref}' to '{e.dst_ref}'."
                    ),
                }
            )
            continue
        seen_edge_keys.add(edge_key)

        if src.to_uri() == dst.to_uri():
            findings.append(
                {
                    "code": "SELF_LOOP_EDGE",
                    "severity": "warning",
                    "edge_id": e.id,
                    "node_id": src.node_id,
                    "message": f"Self-loop edge '{e.relation}' on '{src.node_id}'.",
                }
            )
            continue

        if src.canvas_id == canvas_id and src.node_id in nodes_by_id:
            connected_node_ids.add(src.node_id)
        if dst.canvas_id == canvas_id and dst.node_id in nodes_by_id:
            connected_node_ids.add(dst.node_id)

        if src.canvas_id != canvas_id or dst.canvas_id != canvas_id:
            src_node = nodes_by_id.get(src.node_id) if src.canvas_id == canvas_id else None
            dst_node = None
            if dst.canvas_id != canvas_id:
                try:
                    dst_node = workspace.canvas.read_node(
                        actor_id, e.dst_ref, via_canvas_id=canvas_id
                    )
                except Exception:
                    dst_node = None
            if src_node is not None and dst_node is not None:
                mismatch = semantic_edge_mismatch_reason(
                    src_node.kind, dst_node.kind, str(e.relation)
                )
                if mismatch:
                    findings.append(
                        {
                            "code": "SEMANTIC_RELATION_MISMATCH",
                            "severity": "warning",
                            "edge_id": e.id,
                            "node_id": src_node.id,
                            "message": (
                                f"Edge '{e.id}' ({src_node.id} --[{e.relation}]--> "
                                f"{dst_node.id}): {mismatch}"
                            ),
                        }
                    )
            continue

        if src.node_id not in nodes_by_id or dst.node_id not in nodes_by_id:
            findings.append(
                {
                    "code": "DANGLING_EDGE",
                    "severity": "warning",
                    "edge_id": e.id,
                    "message": (
                        f"Active edge '{e.id}' ({e.relation}) references archived or missing "
                        f"endpoint ({src.node_id} -> {dst.node_id})."
                    ),
                }
            )
            continue

        mismatch = semantic_edge_mismatch_reason(
            nodes_by_id[src.node_id].kind,
            nodes_by_id[dst.node_id].kind,
            str(e.relation),
        )
        if mismatch:
            findings.append(
                {
                    "code": "SEMANTIC_RELATION_MISMATCH",
                    "severity": "warning",
                    "edge_id": e.id,
                    "node_id": src.node_id,
                    "message": (
                        f"Edge '{e.id}' ({src.node_id} --[{e.relation}]--> {dst.node_id}): "
                        f"{mismatch}"
                    ),
                }
            )

        incoming_by_dst.setdefault(dst.node_id, []).append((src.node_id, e.relation))
        outgoing_by_src.setdefault(src.node_id, []).append((dst.node_id, e.relation))
        if str(e.relation) in _DAG_EDGE_RELATIONS:
            dag.add_edge(src.node_id, dst.node_id)
        if check_shortcuts and e.relation == "depends_on":
            dependency_ids[src.node_id, dst.node_id] = e.id

    if dag.number_of_edges() > 0 and not nx.is_directed_acyclic_graph(dag):
        cycle = nx.find_cycle(dag, orientation="original")
        cycle_ids = [u for u, _, _ in cycle] + [cycle[0][0]]
        findings.append(
            {
                "code": "DEPENDENCY_CYCLE",
                "severity": "warning",
                "node_id": cycle_ids[0],
                "cycle": cycle_ids,
                "message": (
                    "Dependency cycle detected among active edges: " + " -> ".join(cycle_ids)
                ),
            }
        )

    if dependency_ids:
        dependencies = nx.DiGraph()
        dependencies.add_edges_from(dependency_ids)
        # Check only plausible shortcuts, even when a malformed canvas contains cycles.
        shortcuts = []
        for src, dst in sorted(dependency_ids):
            if dependencies.out_degree(src) < 2 or dependencies.in_degree(dst) < 2:
                continue
            alternate = nx.restricted_view(dependencies, [], [(src, dst)])
            if nx.has_path(alternate, src, dst):
                shortcuts.append((src, dst))
                if len(shortcuts) == 8:
                    break
        if shortcuts:
            examples = ", ".join(f"{src} -> {dst}" for src, dst in shortcuts[:4])
            findings.append(
                {
                    "code": "REDUNDANT_TRANSITIVE_EDGE",
                    "severity": "info",
                    "node_id": None,
                    "edge_ids": [dependency_ids[pair] for pair in shortcuts],
                    "message": (
                        "Remove transitive depends_on shortcuts to keep the architecture "
                        f"graph readable (e.g. {examples})."
                    ),
                }
            )

    return incoming_by_dst, outgoing_by_src, connected_node_ids, findings
