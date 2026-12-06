"""Canvas hierarchical compaction: density detection, clustering, and sub-canvas extraction."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import TYPE_CHECKING, Any

import networkx as nx

from memcanvas.domain.errors import InvalidReferenceError, RevisionConflictError
from memcanvas.domain.models import (
    CapsuleContract,
    ContractCaveat,
    ContractClaim,
    Edge,
    EventRecord,
    Node,
    NodeRef,
    NodeViewState,
)
from memcanvas.engine.canvas_engine import semantic_edge_mismatch_reason

if TYPE_CHECKING:
    from memcanvas.workspace import MemCanvasWorkspace

_DAG_EDGE_RELATIONS = frozenset({"depends_on", "implements", "supersedes"})
_DEFAULT_COMPACT_NODE_THRESHOLD = 9


def _check_dag_collapsible(
    cluster_ids: set[str],
    canvas_id: str,
    active_edges: list[Edge],
) -> tuple[bool, list[str]]:
    """Return (is_dag_safe, bridging_external_node_ids) if cluster collapses to one Capsule."""
    dag = nx.DiGraph()
    virtual_id = "__COMPACT_CAPSULE__"
    for edge in active_edges:
        if edge.status != "active" or str(edge.relation) not in _DAG_EDGE_RELATIONS:
            continue
        src = NodeRef.parse(edge.src_ref)
        dst = NodeRef.parse(edge.dst_ref)
        if src.canvas_id != canvas_id or dst.canvas_id != canvas_id:
            continue
        u = virtual_id if src.node_id in cluster_ids else src.node_id
        v = virtual_id if dst.node_id in cluster_ids else dst.node_id
        if u == v:
            continue
        dag.add_edge(u, v)

    if dag.number_of_edges() == 0 or nx.is_directed_acyclic_graph(dag):
        return True, []

    cycle = nx.find_cycle(dag, orientation="original")
    external = [
        node
        for node, _, _ in cycle
        if node != virtual_id and node not in cluster_ids
    ]
    return False, list(dict.fromkeys(external))


def _edge_internal_external(
    cluster_ids: set[str],
    canvas_id: str,
    active_edges: list[Edge],
) -> tuple[int, int]:
    internal = 0
    boundary = 0
    for edge in active_edges:
        if edge.status != "active":
            continue
        src = NodeRef.parse(edge.src_ref)
        dst = NodeRef.parse(edge.dst_ref)
        if src.canvas_id != canvas_id or dst.canvas_id != canvas_id:
            continue
        in_src = src.node_id in cluster_ids
        in_dst = dst.node_id in cluster_ids
        if in_src and in_dst:
            internal += 1
        elif in_src != in_dst:
            boundary += 1
    return internal, boundary


def analyze_canvas_compaction(
    canvas_id: str,
    nodes: list[Node],
    edges: list[Edge],
    *,
    omitted_count: int = 0,
    node_threshold: int = _DEFAULT_COMPACT_NODE_THRESHOLD,
    max_clusters: int = 2,
) -> dict[str, Any]:
    """Detect overcrowded flat canvases and propose DAG-safe sub-canvas clusters to pack."""
    active_nodes = [n for n in nodes if n.status != "archived"]
    non_capsule_nodes = [n for n in active_nodes if n.kind != "capsule"]
    non_capsule_by_id = {n.id: n for n in non_capsule_nodes}
    capsule_count = len(active_nodes) - len(non_capsule_nodes)
    non_capsule_count = len(non_capsule_nodes)

    needs_compact = non_capsule_count >= node_threshold or (
        omitted_count > 0 and non_capsule_count >= 5
    )

    if non_capsule_count < 5:
        return {
            "needs_compact": needs_compact,
            "active_node_count": len(active_nodes),
            "non_capsule_node_count": non_capsule_count,
            "capsule_node_count": capsule_count,
            "threshold": node_threshold,
            "suggestions": [],
        }

    undirected = nx.Graph()
    for node in non_capsule_nodes:
        undirected.add_node(node.id)

    intra_edges: list[Edge] = []
    for edge in edges:
        if edge.status != "active":
            continue
        src = NodeRef.parse(edge.src_ref)
        dst = NodeRef.parse(edge.dst_ref)
        if src.canvas_id != canvas_id or dst.canvas_id != canvas_id:
            continue
        if src.node_id in non_capsule_by_id and dst.node_id in non_capsule_by_id:
            intra_edges.append(edge)
            if src.node_id != dst.node_id:
                undirected.add_edge(src.node_id, dst.node_id)

    all_active_edges = [e for e in edges if e.status == "active"]
    suggestions: list[dict[str, Any]] = []
    claimed_ids: set[str] = set()
    max_cluster_size = max(3, min(6, non_capsule_count - 2))

    def _try_accept_cluster(raw_ids: set[str], anchor: Node) -> bool:
        cluster = set(raw_ids)
        # Try absorbing up to 2 bridging nodes if collapsing would create a DAG cycle.
        for _ in range(2):
            ok, bridging = _check_dag_collapsible(cluster, canvas_id, all_active_edges)
            if ok:
                break
            added = False
            for ext_id in bridging:
                if ext_id in non_capsule_by_id and len(cluster) + 1 <= non_capsule_count - 2:
                    cluster.add(ext_id)
                    added = True
                    break
            if not added:
                return False

        ok, _ = _check_dag_collapsible(cluster, canvas_id, all_active_edges)
        if not ok or len(cluster) < 3 or len(cluster) > non_capsule_count - 2:
            return False
        if len(cluster & claimed_ids) > len(cluster) * 0.4:
            return False

        ordered_ids = [n.id for n in non_capsule_nodes if n.id in cluster]
        internal_cnt, boundary_cnt = _edge_internal_external(cluster, canvas_id, all_active_edges)
        clean_title = anchor.title.strip()
        suffixes = ("子系统", "模块", "Subsystem", "Gateway")
        suggested_title = (
            clean_title if clean_title.endswith(suffixes) else f"{clean_title} 子系统"
        )
        suggestions.append(
            {
                "suggested_title": suggested_title,
                "anchor_node_id": anchor.id,
                "node_ids": ordered_ids,
                "node_titles": [non_capsule_by_id[nid].title for nid in ordered_ids],
                "internal_edge_count": internal_cnt,
                "boundary_edge_count": boundary_cnt,
                "reason": (
                    f"{len(ordered_ids)} cohesive nodes ({internal_cnt} internal, "
                    f"{boundary_cnt} boundary edges)"
                ),
            }
        )
        claimed_ids.update(cluster)
        return True

    # 1. Check natural disconnected components sized [3, max_cluster_size]
    components = sorted(
        nx.connected_components(undirected),
        key=lambda comp: (-len(comp), min(comp)),
    )
    for comp in components:
        if len(suggestions) >= max_clusters:
            break
        if 3 <= len(comp) <= max_cluster_size:
            anchor = max(
                (non_capsule_by_id[nid] for nid in comp),
                key=lambda n: (
                    1 if n.kind in ("module", "artifact") else 0,
                    undirected.degree(n.id),
                    -len(n.title),
                ),
            )
            _try_accept_cluster(set(comp), anchor)

    # 2. Greedily grow high-cohesion neighborhoods around hub modules/artifacts
    if len(suggestions) < max_clusters:
        anchors = sorted(
            non_capsule_nodes,
            key=lambda n: (
                0 if n.kind in ("module", "artifact") else 1,
                -undirected.degree(n.id),
                n.id,
            ),
        )
        adj_counts: dict[str, Counter[str]] = defaultdict(Counter)
        for edge in intra_edges:
            s = NodeRef.parse(edge.src_ref).node_id
            d = NodeRef.parse(edge.dst_ref).node_id
            if s != d:
                adj_counts[s][d] += 1
                adj_counts[d][s] += 1

        for anchor in anchors:
            if len(suggestions) >= max_clusters:
                break
            if anchor.id in claimed_ids or undirected.degree(anchor.id) == 0:
                continue

            cluster = {anchor.id}
            while len(cluster) < max_cluster_size:
                frontier: set[str] = set()
                for nid in cluster:
                    frontier.update(undirected.neighbors(nid))
                frontier -= cluster
                frontier -= claimed_ids
                if not frontier:
                    break

                best_cand: str | None = None
                best_gain = -999.0
                for cand in sorted(frontier):
                    if len(cluster) + 1 > non_capsule_count - 2:
                        continue
                    links_in = sum(adj_counts[cand][m] for m in cluster)
                    links_out = sum(
                        cnt for nbr, cnt in adj_counts[cand].items() if nbr not in cluster
                    )
                    leaf_kinds = ("reference", "evidence", "artifact")
                    leaf_bonus = 0.6 if non_capsule_by_id[cand].kind in leaf_kinds else 0.0
                    gain = links_in * 2.0 - links_out * 0.75 + leaf_bonus
                    if gain > best_gain:
                        best_gain = gain
                        best_cand = cand
                if best_cand is None or (len(cluster) >= 3 and best_gain <= 0):
                    break
                cluster.add(best_cand)

            if len(cluster) >= 3:
                _try_accept_cluster(cluster, anchor)

    return {
        "needs_compact": needs_compact,
        "active_node_count": len(active_nodes),
        "non_capsule_node_count": non_capsule_count,
        "capsule_node_count": capsule_count,
        "threshold": node_threshold,
        "suggestions": suggestions,
    }


def compact_subcanvas(
    workspace: MemCanvasWorkspace,
    actor_id: str,
    source_canvas_id: str,
    node_ids: list[str],
    *,
    subcanvas_title: str | None = None,
    purpose: str | None = None,
    caveats: list[str] | None = None,
    expected_rev: int | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Atomically fold nodes into a sub-canvas, pack Capsule @v1, and rewire parent edges."""
    workspace.scope.require(actor_id, source_canvas_id, "write")
    source_canvas = workspace.canvas.get_canvas(actor_id, source_canvas_id)
    rev_check = source_canvas.working_rev if expected_rev is None else expected_rev
    if rev_check != source_canvas.working_rev:
        raise RevisionConflictError(source_canvas_id, rev_check, source_canvas.working_rev)

    ordered_unique_ids = list(
        dict.fromkeys(str(nid).strip() for nid in node_ids if str(nid).strip())
    )
    if len(ordered_unique_ids) < 2:
        raise InvalidReferenceError(
            "compact_subcanvas requires at least 2 distinct active node IDs.",
            details={"canvas_id": source_canvas_id, "node_ids": ordered_unique_ids},
        )

    all_nodes = workspace.canvas.list_working_nodes(actor_id, source_canvas_id)
    active_by_id = {n.id: n for n in all_nodes if n.status != "archived"}

    selected_nodes: list[Node] = []
    for nid in ordered_unique_ids:
        node = active_by_id.get(nid)
        if node is None:
            raise InvalidReferenceError(
                f"Cannot compact missing or archived node '{nid}' on '{source_canvas_id}'.",
                details={"canvas_id": source_canvas_id, "node_id": nid},
            )
        if node.kind == "capsule":
            raise InvalidReferenceError(
                f"Cannot compact Capsule node '{nid}' into another sub-canvas cluster.",
                details={"canvas_id": source_canvas_id, "node_id": nid},
            )
        selected_nodes.append(node)

    selected_set = {n.id for n in selected_nodes}
    active_edges = [
        e
        for e in workspace.canvas.list_working_edges(actor_id, source_canvas_id)
        if e.status == "active"
    ]

    dag_ok, bridging = _check_dag_collapsible(selected_set, source_canvas_id, active_edges)
    if not dag_ok:
        raise InvalidReferenceError(
            "Collapsing selected nodes into one Capsule would create a dependency cycle via "
            f"external node(s): {', '.join(bridging)}. Include them or adjust node_ids.",
            details={
                "canvas_id": source_canvas_id,
                "node_ids": ordered_unique_ids,
                "bridging_node_ids": bridging,
            },
        )

    primary = max(
        selected_nodes,
        key=lambda n: (1 if n.kind in ("module", "artifact") else 0, len(n.attachments), n.id),
    )
    resolved_title = (subcanvas_title or "").strip() or f"{primary.title} 子系统"
    resolved_purpose = (purpose or "").strip() or (
        f"封装「{resolved_title}」共 {len(selected_nodes)} 个核心节点："
        + "、".join(n.title for n in selected_nodes[:4])
    )

    internal_edges: list[Edge] = []
    cross_edges: list[tuple[str, str, str, str]] = []
    cross_canvas_edges: list[tuple[str, str, str, str]] = []
    derived_caveats: list[ContractCaveat] = [
        ContractCaveat(condition=c.strip(), source_node_ids=[])
        for c in (caveats or [])
        if str(c).strip()
    ]

    for edge in active_edges:
        src = NodeRef.parse(edge.src_ref)
        dst = NodeRef.parse(edge.dst_ref)
        if src.canvas_id != source_canvas_id or dst.canvas_id != source_canvas_id:
            if src.canvas_id == source_canvas_id and src.node_id in selected_set:
                cross_canvas_edges.append(
                    ("__MOUNT__", edge.dst_ref, str(edge.relation), edge.rationale)
                )
            elif dst.canvas_id == source_canvas_id and dst.node_id in selected_set:
                cross_canvas_edges.append(
                    (edge.src_ref, "__MOUNT__", str(edge.relation), edge.rationale)
                )
            continue
        in_src = src.node_id in selected_set
        in_dst = dst.node_id in selected_set
        if in_src and in_dst:
            internal_edges.append(edge)
            if edge.relation in ("contradicts", "qualifies") and not caveats:
                s_title = active_by_id[src.node_id].title
                d_title = active_by_id[dst.node_id].title
                derived_caveats.append(
                    ContractCaveat(
                        condition=f"{s_title} {edge.relation} {d_title}",
                        source_node_ids=[src.node_id, dst.node_id],
                    )
                )
        elif in_src and not in_dst and dst.node_id in active_by_id:
            rel = str(edge.relation)
            if semantic_edge_mismatch_reason("capsule", active_by_id[dst.node_id].kind, rel):
                rel = "references"
            cross_edges.append(("__MOUNT__", dst.node_id, rel, edge.rationale))
        elif not in_src and in_dst and src.node_id in active_by_id:
            cross_edges.append((src.node_id, "__MOUNT__", str(edge.relation), edge.rationale))

    if not derived_caveats:
        for node in selected_nodes:
            if node.progress in ("blocked", "stale"):
                derived_caveats.append(
                    ContractCaveat(
                        condition=f"{node.title} ({node.progress})",
                        source_node_ids=[node.id],
                    )
                )

    with workspace.store.transaction():
        # 1. Create isolated sub-canvas and populate copied nodes + internal edges
        sub_canvas = workspace.canvas.create_canvas(
            actor_id,
            resolved_title,
            description=resolved_purpose,
            run_id=run_id,
        )
        if actor_id != "human":
            workspace.scope.grant("human", sub_canvas.id, "admin")

        sub_nodes_payload = [
            {
                "node_id": n.id,
                "kind": n.kind,
                "title": n.title,
                "content": n.content,
                "source_ref": n.source_ref,
                "status": "active",
                "progress": n.progress,
                "attachments": [a.model_dump(mode="json") for a in n.attachments],
                "metadata": {**n.metadata, "compacted_from": source_canvas_id},
            }
            for n in selected_nodes
        ]
        sub_links_payload = [
            {
                "src_ref": NodeRef(
                    canvas_id=sub_canvas.id, node_id=NodeRef.parse(e.src_ref).node_id
                ).to_uri(),
                "dst_ref": NodeRef(
                    canvas_id=sub_canvas.id, node_id=NodeRef.parse(e.dst_ref).node_id
                ).to_uri(),
                "relation": str(e.relation),
                "rationale": e.rationale,
            }
            for e in internal_edges
        ]
        _, _, sub_rev = workspace.canvas.mutate_graph_batch(
            actor_id,
            sub_canvas.id,
            expected_rev=0,
            nodes=sub_nodes_payload,
            links=sub_links_payload,
            run_id=run_id,
        )

        # Preserve relative visual coordinates in the sub-canvas
        existing_views = {
            v.node_id: v
            for v in workspace.store.list_view_states(source_canvas_id)
            if v.node_id in selected_set
        }
        if existing_views:
            min_x = min(v.x for v in existing_views.values())
            min_y = min(v.y for v in existing_views.values())
            for nid, view in existing_views.items():
                workspace.canvas.upsert_view_state(
                    actor_id,
                    NodeViewState(
                        canvas_id=sub_canvas.id,
                        node_id=nid,
                        x=round(view.x - min_x + 60, 1),
                        y=round(view.y - min_y + 60, 1),
                        pinned_by_user=False,
                    ),
                )

        # 2. Pack sub-canvas into immutable Capsule @v1
        boundary_linked_ids = {
            NodeRef.parse(e.src_ref).node_id
            for e in active_edges
            if NodeRef.parse(e.src_ref).node_id in selected_set
            and NodeRef.parse(e.dst_ref).node_id not in selected_set
        } | {
            NodeRef.parse(e.dst_ref).node_id
            for e in active_edges
            if NodeRef.parse(e.dst_ref).node_id in selected_set
            and NodeRef.parse(e.src_ref).node_id not in selected_set
        }
        exported_ids = [
            n.id for n in selected_nodes if len(selected_nodes) <= 6 or n.id in boundary_linked_ids
        ] or [primary.id]

        deduped_caveats: list[ContractCaveat] = []
        seen_conds: set[str] = set()
        for cav in derived_caveats:
            if cav.condition not in seen_conds:
                seen_conds.add(cav.condition)
                deduped_caveats.append(cav)

        contract = CapsuleContract(
            purpose=resolved_purpose,
            exported_node_ids=exported_ids,
            key_claims=[
                ContractClaim(statement=n.title, evidence_node_ids=[n.id])
                for n in selected_nodes
                if n.kind in ("decision", "claim", "module")
            ][:4],
            caveats_and_assumptions=deduped_caveats[:6],
        )
        capsule, _ = workspace.composition.pack_canvas(
            actor_id,
            sub_canvas.id,
            contract=contract,
            expected_rev=sub_rev,
            commit_msg=f"Compacted sub-canvas from {source_canvas_id}",
            run_id=run_id,
        )

        # 3. Import Capsule back onto source canvas
        mount_node, rev_after_import = workspace.composition.import_capsule(
            actor_id,
            source_canvas_id,
            capsule.id,
            expected_rev=rev_check,
            run_id=run_id,
        )

        # Position the new Capsule mount node near the centroid of the compacted cluster
        if existing_views:
            cx = sum(v.x for v in existing_views.values()) / len(existing_views)
            cy = sum(v.y for v in existing_views.values()) / len(existing_views)
            workspace.canvas.upsert_view_state(
                actor_id,
                NodeViewState(
                    canvas_id=source_canvas_id,
                    node_id=mount_node.id,
                    x=round(cx, 1),
                    y=round(cy, 1),
                    pinned_by_user=False,
                ),
            )

        # 4. Atomically archive original nodes & rewire cross-boundary edges onto mount_node
        archive_payload = [
            {
                "node_id": n.id,
                "kind": n.kind,
                "title": n.title,
                "content": n.content,
                "source_ref": n.source_ref,
                "status": "archived",
                "progress": n.progress,
                "attachments": [a.model_dump(mode="json") for a in n.attachments],
                "metadata": {**n.metadata, "compacted_into_capsule": capsule.id},
            }
            for n in selected_nodes
        ]
        mount_uri = NodeRef(canvas_id=source_canvas_id, node_id=mount_node.id).to_uri()
        rewired_links_payload: list[dict[str, str]] = []
        seen_rewired: set[tuple[str, str, str]] = set()
        for src_id, dst_id, rel, rationale in cross_edges:
            actual_src = mount_node.id if src_id == "__MOUNT__" else src_id
            actual_dst = mount_node.id if dst_id == "__MOUNT__" else dst_id
            if actual_src == actual_dst:
                continue
            src_uri = NodeRef(canvas_id=source_canvas_id, node_id=actual_src).to_uri()
            dst_uri = NodeRef(canvas_id=source_canvas_id, node_id=actual_dst).to_uri()
            key = (src_uri, dst_uri, rel)
            if key in seen_rewired:
                continue
            seen_rewired.add(key)
            rewired_links_payload.append(
                {
                    "src_ref": src_uri,
                    "dst_ref": dst_uri,
                    "relation": rel,
                    "rationale": rationale,
                }
            )
        for src_uri_raw, dst_uri_raw, rel, rationale in cross_canvas_edges:
            src_uri = mount_uri if src_uri_raw == "__MOUNT__" else src_uri_raw
            dst_uri = mount_uri if dst_uri_raw == "__MOUNT__" else dst_uri_raw
            if src_uri == dst_uri:
                continue
            if src_uri == mount_uri:
                try:
                    ext_node = workspace.canvas.read_node(
                        actor_id, dst_uri, via_canvas_id=source_canvas_id
                    )
                    if semantic_edge_mismatch_reason("capsule", ext_node.kind, rel):
                        rel = "references"
                except Exception:
                    pass
            key = (src_uri, dst_uri, rel)
            if key in seen_rewired:
                continue
            seen_rewired.add(key)
            rewired_links_payload.append(
                {
                    "src_ref": src_uri,
                    "dst_ref": dst_uri,
                    "relation": rel,
                    "rationale": rationale,
                }
            )

        _, saved_rewired, final_rev = workspace.canvas.mutate_graph_batch(
            actor_id,
            source_canvas_id,
            expected_rev=rev_after_import,
            nodes=archive_payload,
            links=rewired_links_payload,
            run_id=run_id,
        )

    workspace.store.append_event(
        EventRecord(
            run_id=run_id,
            event_type="canvas.subcanvas_compacted",
            actor_id=actor_id,
            canvas_id=source_canvas_id,
            payload={
                "sub_canvas_id": sub_canvas.id,
                "sub_canvas_title": resolved_title,
                "capsule_id": capsule.id,
                "mount_node_id": mount_node.id,
                "archived_node_ids": ordered_unique_ids,
                "rewired_edge_count": len(saved_rewired),
                "rev": final_rev,
            },
        )
    )

    return {
        "source_canvas_id": source_canvas_id,
        "working_rev": final_rev,
        "sub_canvas_id": sub_canvas.id,
        "sub_canvas_title": resolved_title,
        "capsule_id": capsule.id,
        "mount_node_id": mount_node.id,
        "mount_node_title": mount_node.title,
        "archived_node_ids": ordered_unique_ids,
        "internal_edge_count": len(internal_edges),
        "rewired_edge_count": len(saved_rewired),
    }
