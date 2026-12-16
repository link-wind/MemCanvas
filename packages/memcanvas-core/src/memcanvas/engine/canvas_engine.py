"""Canvas Engine: CRUD, typed graph traversal, optimistic concurrency, and snapshots."""

from __future__ import annotations

import uuid
from typing import Any

import networkx as nx

from memcanvas.domain.errors import InvalidReferenceError
from memcanvas.domain.models import (
    Attachment,
    Canvas,
    CanvasSnapshot,
    Edge,
    EdgeRelation,
    EdgeStatus,
    EventRecord,
    Node,
    NodeKind,
    NodeProgress,
    NodeRef,
    NodeStatus,
    NodeViewState,
)
from memcanvas.engine.scope import ScopeManager
from memcanvas.storage.sqlite_store import SQLiteStore


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


_DAG_EDGE_RELATIONS = frozenset({"depends_on", "implements", "supersedes"})
_ENGINEERING_NODE_KINDS = frozenset({"module", "capsule", "artifact"})
_SUPPORTING_EVIDENCE_KINDS = frozenset({"reference", "evidence"})


def semantic_edge_mismatch_reason(
    src_kind: str, dst_kind: str, relation: str
) -> str | None:
    """Reject depends_on/implements from engineering nodes to evidence/reference."""
    if src_kind not in _ENGINEERING_NODE_KINDS or dst_kind not in _SUPPORTING_EVIDENCE_KINDS:
        return None
    if relation not in {"depends_on", "implements"}:
        return None
    if dst_kind == "reference":
        return (
            f"'{src_kind}' node should not use '{relation}' toward a 'reference' node; "
            "use 'references' or 'cites' instead."
        )
    return (
        f"'{src_kind}' node should not use '{relation}' toward an 'evidence' node; "
        "link evidence to the target via 'supports' or 'qualifies' instead."
    )


class CanvasEngine:
    """Manages editable canvases, typed edges, FTS search, and versioned snapshots."""

    def __init__(self, store: SQLiteStore, scope: ScopeManager) -> None:
        self._store = store
        self._scope = scope

    def create_canvas(
        self,
        actor_id: str,
        title: str,
        *,
        canvas_id: str | None = None,
        description: str = "",
        owner_scope: str | None = None,
        run_id: str | None = None,
    ) -> Canvas:
        cid = canvas_id or _new_id("cvs")
        canvas = Canvas(
            id=cid,
            title=title,
            description=description,
            owner_scope=owner_scope or actor_id,
        )
        with self._store.transaction():
            self._store.create_canvas(canvas)
            self._scope.grant(actor_id, cid, "admin")
            self._store.append_event(
                EventRecord(
                    run_id=run_id,
                    event_type="canvas.created",
                    actor_id=actor_id,
                    canvas_id=cid,
                    payload={"title": title},
                )
            )
        return canvas

    def get_canvas(self, actor_id: str, canvas_id: str) -> Canvas:
        self._scope.require(actor_id, canvas_id, "read")
        return self._store.get_canvas(canvas_id)

    def delete_canvas(
        self,
        actor_id: str,
        canvas_id: str,
        *,
        run_id: str | None = None,
    ) -> dict[str, str]:
        self._scope.require(actor_id, canvas_id, "write")
        with self._store.transaction():
            deleted = self._store.delete_canvas(canvas_id)
            self._store.append_event(
                EventRecord(
                    run_id=run_id,
                    event_type="canvas.deleted",
                    actor_id=actor_id,
                    canvas_id=canvas_id,
                    payload={"canvas_id": canvas_id, "title": deleted["title"]},
                )
            )
        return deleted

    def list_working_nodes(self, actor_id: str, canvas_id: str) -> list[Node]:
        self._scope.require(actor_id, canvas_id, "read")
        return self._store.list_working_nodes(canvas_id)

    def list_working_edges(self, actor_id: str, canvas_id: str) -> list[Edge]:
        self._scope.require(actor_id, canvas_id, "read")
        return self._store.list_working_edges(canvas_id)

    def upsert_node(
        self,
        actor_id: str,
        canvas_id: str,
        *,
        expected_rev: int,
        kind: NodeKind,
        title: str,
        content: str = "",
        node_id: str | None = None,
        source_ref: str | None = None,
        status: NodeStatus = "active",
        progress: NodeProgress | None = None,
        attachments: list[Attachment] | list[dict[str, Any]] | None = None,
        metadata: dict[str, Any] | None = None,
        run_id: str | None = None,
    ) -> tuple[Node, int]:
        self._scope.require(actor_id, canvas_id, "write")
        nid = node_id or _new_id("n")
        parsed_attachments = [
            a if isinstance(a, Attachment) else Attachment.model_validate(a)
            for a in (attachments or [])
        ]
        node = Node(
            id=nid,
            canvas_id=canvas_id,
            kind=kind,
            title=title,
            content=content,
            source_ref=source_ref,
            status=status,
            progress=progress,
            attachments=parsed_attachments,
            metadata=metadata or {},
        )
        with self._store.transaction():
            if status == "archived":
                node_uri = NodeRef(canvas_id=canvas_id, node_id=nid).to_uri()
                incident_edges = [
                    e.model_copy(update={"status": "archived"})
                    for e in self._store.list_working_edges(canvas_id)
                    if e.status == "active"
                    and (e.src_ref == node_uri or e.dst_ref == node_uri)
                ]
                saved_nodes, _, new_rev = self._store.mutate_working_graph_batch(
                    canvas_id, [node], incident_edges, expected_rev
                )
                saved = saved_nodes[0]
            else:
                saved, new_rev = self._store.upsert_working_node(node, expected_rev)
            self._store.append_event(
                EventRecord(
                    run_id=run_id,
                    event_type="canvas.node_upserted",
                    actor_id=actor_id,
                    canvas_id=canvas_id,
                    payload={"node_id": saved.id, "kind": saved.kind, "rev": new_rev},
                )
            )
        return saved, new_rev

    def update_edge(
        self,
        actor_id: str,
        canvas_id: str,
        edge_id: str,
        *,
        expected_rev: int,
        relation: EdgeRelation | None = None,
        rationale: str | None = None,
        status: EdgeStatus | None = None,
        run_id: str | None = None,
    ) -> tuple[Edge, int]:
        """Update an existing working edge's relation/rationale or archive it cleanly."""
        self._scope.require(actor_id, canvas_id, "write")
        existing = next(
            (e for e in self._store.list_working_edges(canvas_id) if e.id == edge_id),
            None,
        )
        if existing is None:
            raise InvalidReferenceError(
                f"Edge '{edge_id}' not found in canvas '{canvas_id}'",
                details={"canvas_id": canvas_id, "edge_id": edge_id},
            )
        next_status: EdgeStatus = status if status is not None else existing.status
        next_relation: EdgeRelation = relation if relation is not None else existing.relation
        next_rationale = rationale if rationale is not None else existing.rationale
        if next_status == "active":
            prepared = self._prepare_validated_edges(
                actor_id,
                canvas_id,
                [
                    {
                        "edge_id": existing.id,
                        "src_ref": existing.src_ref,
                        "dst_ref": existing.dst_ref,
                        "relation": next_relation,
                        "rationale": next_rationale,
                        "status": "active",
                    }
                ],
            )
            edge_to_save = prepared[0]
        else:
            edge_to_save = existing.model_copy(
                update={
                    "relation": next_relation,
                    "rationale": next_rationale,
                    "status": next_status,
                }
            )
        with self._store.transaction():
            saved, new_rev = self._store.upsert_working_edge(edge_to_save, expected_rev)
            self._store.append_event(
                EventRecord(
                    run_id=run_id,
                    event_type="canvas.edge_upserted",
                    actor_id=actor_id,
                    canvas_id=canvas_id,
                    payload={
                        "edge_id": saved.id,
                        "relation": str(saved.relation),
                        "status": saved.status,
                        "rev": new_rev,
                    },
                )
            )
        return saved, new_rev

    def add_node_attachment(
        self,
        actor_id: str,
        canvas_id: str,
        node_id: str,
        attachment: Attachment | dict[str, Any],
        *,
        expected_rev: int,
        run_id: str | None = None,
    ) -> tuple[Node, int]:
        """Append or replace (by id) a multimodal attachment on an existing working node."""
        self._scope.require(actor_id, canvas_id, "write")
        existing = self._store.get_working_node(canvas_id, node_id)
        parsed = (
            attachment
            if isinstance(attachment, Attachment)
            else Attachment.model_validate(attachment)
        )
        next_attachments = [a for a in existing.attachments if a.id != parsed.id]
        next_attachments.append(parsed)
        return self.upsert_node(
            actor_id,
            canvas_id,
            expected_rev=expected_rev,
            node_id=existing.id,
            kind=existing.kind,
            title=existing.title,
            content=existing.content,
            source_ref=existing.source_ref,
            status=existing.status,
            progress=existing.progress,
            attachments=next_attachments,
            metadata=existing.metadata,
            run_id=run_id,
        )

    def remove_node_attachment(
        self,
        actor_id: str,
        canvas_id: str,
        node_id: str,
        attachment_id: str,
        *,
        expected_rev: int,
        run_id: str | None = None,
    ) -> tuple[Node, int]:
        """Remove a multimodal attachment by id from an existing working node."""
        self._scope.require(actor_id, canvas_id, "write")
        existing = self._store.get_working_node(canvas_id, node_id)
        next_attachments = [a for a in existing.attachments if a.id != attachment_id]
        return self.upsert_node(
            actor_id,
            canvas_id,
            expected_rev=expected_rev,
            node_id=existing.id,
            kind=existing.kind,
            title=existing.title,
            content=existing.content,
            source_ref=existing.source_ref,
            status=existing.status,
            progress=existing.progress,
            attachments=next_attachments,
            metadata=existing.metadata,
            run_id=run_id,
        )

    def upsert_nodes_batch(
        self,
        actor_id: str,
        canvas_id: str,
        *,
        expected_rev: int,
        nodes: list[dict[str, Any]],
        run_id: str | None = None,
    ) -> tuple[list[Node], int]:
        """Atomically create or update multiple nodes in a single optimistic revision bump."""
        self._scope.require(actor_id, canvas_id, "write")
        to_save: list[Node] = []
        for item in nodes:
            raw_atts = item.get("attachments") or []
            parsed_atts = [
                a if isinstance(a, Attachment) else Attachment.model_validate(a) for a in raw_atts
            ]
            to_save.append(
                Node(
                    id=item.get("node_id") or _new_id("n"),
                    canvas_id=canvas_id,
                    kind=item["kind"],
                    title=item["title"],
                    content=item.get("content", ""),
                    source_ref=item.get("source_ref"),
                    status=item.get("status", "active"),
                    progress=item.get("progress"),
                    attachments=parsed_atts,
                    metadata=item.get("metadata") or {},
                )
            )
        with self._store.transaction():
            saved_list, new_rev = self._store.upsert_working_nodes_batch(
                canvas_id, to_save, expected_rev
            )
            for saved in saved_list:
                self._store.append_event(
                    EventRecord(
                        run_id=run_id,
                        event_type="canvas.node_upserted",
                        actor_id=actor_id,
                        canvas_id=canvas_id,
                        payload={"node_id": saved.id, "kind": saved.kind, "rev": new_rev},
                    )
                )
        return saved_list, new_rev

    def link_nodes(
        self,
        actor_id: str,
        canvas_id: str,
        *,
        expected_rev: int,
        src_ref: str,
        dst_ref: str,
        relation: EdgeRelation,
        rationale: str = "",
        edge_id: str | None = None,
        status: EdgeStatus = "active",
        run_id: str | None = None,
    ) -> tuple[Edge, int]:
        self._scope.require(actor_id, canvas_id, "write")
        prepared = self._prepare_validated_edges(
            actor_id,
            canvas_id,
            [
                {
                    "edge_id": edge_id,
                    "src_ref": src_ref,
                    "dst_ref": dst_ref,
                    "relation": relation,
                    "status": status,
                    "rationale": rationale,
                }
            ],
        )
        with self._store.transaction():
            saved, new_rev = self._store.upsert_working_edge(prepared[0], expected_rev)
            self._store.append_event(
                EventRecord(
                    run_id=run_id,
                    event_type="canvas.edge_linked",
                    actor_id=actor_id,
                    canvas_id=canvas_id,
                    payload={
                        "edge_id": saved.id,
                        "src_ref": saved.src_ref,
                        "dst_ref": saved.dst_ref,
                        "relation": saved.relation,
                        "rev": new_rev,
                    },
                )
            )
        return saved, new_rev

    def link_nodes_batch(
        self,
        actor_id: str,
        canvas_id: str,
        *,
        expected_rev: int,
        links: list[dict[str, Any]],
        run_id: str | None = None,
    ) -> tuple[list[Edge], int]:
        """Atomically link multiple typed edges in a single optimistic revision bump."""
        self._scope.require(actor_id, canvas_id, "write")
        edges_to_save = self._prepare_validated_edges(actor_id, canvas_id, links)
        with self._store.transaction():
            saved, new_rev = self._store.upsert_working_edges_batch(
                canvas_id, edges_to_save, expected_rev
            )
            for edge in saved:
                self._store.append_event(
                    EventRecord(
                        run_id=run_id,
                        event_type="canvas.edge_linked",
                        actor_id=actor_id,
                        canvas_id=canvas_id,
                        payload={
                            "edge_id": edge.id,
                            "src_ref": edge.src_ref,
                            "dst_ref": edge.dst_ref,
                            "relation": edge.relation,
                            "rev": new_rev,
                        },
                    )
                )
        return saved, new_rev

    def mutate_graph_batch(
        self,
        actor_id: str,
        canvas_id: str,
        *,
        expected_rev: int,
        nodes: list[dict[str, Any]],
        links: list[dict[str, Any]],
        run_id: str | None = None,
    ) -> tuple[list[Node], list[Edge], int]:
        """Pre-validate and atomically commit node upserts/archives + edge links in one tx."""
        self._scope.require(actor_id, canvas_id, "write")
        nodes_to_save: list[Node] = []
        pending_nodes: dict[str, Node] = {}
        archived_node_ids: set[str] = set()
        for item in nodes:
            raw_atts = item.get("attachments") or []
            parsed_atts = [
                a if isinstance(a, Attachment) else Attachment.model_validate(a) for a in raw_atts
            ]
            node = Node(
                id=item.get("node_id") or _new_id("n"),
                canvas_id=canvas_id,
                kind=item["kind"],
                title=item["title"],
                content=item.get("content", ""),
                source_ref=item.get("source_ref"),
                status=item.get("status", "active"),
                progress=item.get("progress"),
                attachments=parsed_atts,
                metadata=item.get("metadata") or {},
            )
            nodes_to_save.append(node)
            pending_nodes[node.id] = node
            if node.status == "archived":
                archived_node_ids.add(node.id)

        edges_to_save = self._prepare_validated_edges(
            actor_id,
            canvas_id,
            links,
            pending_nodes=pending_nodes,
            archived_node_ids=archived_node_ids,
        )
        if archived_node_ids:
            archived_uris = {
                NodeRef(canvas_id=canvas_id, node_id=nid).to_uri()
                for nid in archived_node_ids
            }
            seen_edge_ids = {e.id for e in edges_to_save}
            for existing_edge in self._store.list_working_edges(canvas_id):
                if (
                    existing_edge.status == "active"
                    and existing_edge.id not in seen_edge_ids
                    and (
                        existing_edge.src_ref in archived_uris
                        or existing_edge.dst_ref in archived_uris
                    )
                ):
                    edges_to_save.append(existing_edge.model_copy(update={"status": "archived"}))

        with self._store.transaction():
            saved_nodes, saved_edges, new_rev = self._store.mutate_working_graph_batch(
                canvas_id, nodes_to_save, edges_to_save, expected_rev
            )
            for saved in saved_nodes:
                self._store.append_event(
                    EventRecord(
                        run_id=run_id,
                        event_type="canvas.node_upserted",
                        actor_id=actor_id,
                        canvas_id=canvas_id,
                        payload={"node_id": saved.id, "kind": saved.kind, "rev": new_rev},
                    )
                )
            for edge in saved_edges:
                self._store.append_event(
                    EventRecord(
                        run_id=run_id,
                        event_type="canvas.edge_linked",
                        actor_id=actor_id,
                        canvas_id=canvas_id,
                        payload={
                            "edge_id": edge.id,
                            "src_ref": edge.src_ref,
                            "dst_ref": edge.dst_ref,
                            "relation": edge.relation,
                            "rev": new_rev,
                        },
                    )
                )
        return saved_nodes, saved_edges, new_rev

    def read_node(
        self,
        actor_id: str,
        ref_uri: str,
        *,
        via_canvas_id: str | None = None,
    ) -> Node:
        ref = NodeRef.parse(ref_uri)
        if not self._scope.has_role(actor_id, ref.canvas_id, "read"):
            if ref.version is None or via_canvas_id is None:
                self._scope.require(actor_id, ref.canvas_id, "read")
            # Check if accessible via an imported capsule pointing to this immutable snapshot.
            caps = [
                c
                for c in self._store.list_capsules(ref.canvas_id)
                if c.source_version == ref.version
            ]
            authorized = False
            for cap in caps:
                try:
                    self._scope.require_capsule_read(actor_id, cap.id, via_canvas_id=via_canvas_id)
                    authorized = True
                    break
                except Exception:
                    continue
            if not authorized:
                self._scope.require(actor_id, ref.canvas_id, "read")
        return self._store.resolve_node_ref(ref_uri)

    def get_neighbors(
        self,
        actor_id: str,
        canvas_id: str,
        node_id: str,
        *,
        relation: EdgeRelation | None = None,
        depth: int = 1,
    ) -> tuple[list[Node], list[Edge]]:
        self._scope.require(actor_id, canvas_id, "read")
        nodes = {
            n.id: n for n in self._store.list_working_nodes(canvas_id) if n.status != "archived"
        }
        if node_id not in nodes:
            raise InvalidReferenceError(
                f"Node '{node_id}' not found in canvas '{canvas_id}'",
                details={"canvas_id": canvas_id, "node_id": node_id},
            )

        edges = [e for e in self._store.list_working_edges(canvas_id) if e.status == "active"]
        graph = nx.MultiGraph()
        for nid in nodes:
            graph.add_node(nid)

        edge_by_id: dict[str, Edge] = {}
        for edge in edges:
            if relation is not None and edge.relation != relation:
                continue
            src = NodeRef.parse(edge.src_ref)
            dst = NodeRef.parse(edge.dst_ref)
            if src.canvas_id == canvas_id and dst.canvas_id == canvas_id:
                if src.node_id in nodes and dst.node_id in nodes:
                    graph.add_edge(src.node_id, dst.node_id, edge_id=edge.id)
                    edge_by_id[edge.id] = edge

        lengths = nx.single_source_shortest_path_length(graph, node_id, cutoff=max(1, depth))
        neighbor_ids = [nid for nid in lengths if nid != node_id]
        connected_edges: list[Edge] = []
        seen_edge_ids: set[str] = set()
        allowed_set = set(lengths.keys())
        for u, v, data in graph.edges(data=True):
            eid = data["edge_id"]
            if u in allowed_set and v in allowed_set and eid not in seen_edge_ids:
                seen_edge_ids.add(eid)
                connected_edges.append(edge_by_id[eid])

        return [nodes[nid] for nid in neighbor_ids], connected_edges

    def search(
        self,
        actor_id: str,
        query: str,
        *,
        canvas_ids: list[str] | None = None,
        limit: int = 15,
    ) -> list[tuple[Node, float]]:
        allowed = self._scope.accessible_canvas_ids(actor_id, canvas_ids)
        return self._store.search_working_nodes(query, allowed, limit=limit)

    def commit_snapshot(
        self,
        actor_id: str,
        canvas_id: str,
        *,
        expected_rev: int,
        commit_msg: str = "",
        run_id: str | None = None,
    ) -> tuple[CanvasSnapshot, int]:
        self._scope.require(actor_id, canvas_id, "write")
        with self._store.transaction():
            snapshot, new_rev = self._store.commit_snapshot(
                canvas_id, expected_rev, commit_msg=commit_msg
            )
            self._store.append_event(
                EventRecord(
                    run_id=run_id,
                    event_type="canvas.snapshot_committed",
                    actor_id=actor_id,
                    canvas_id=canvas_id,
                    payload={
                        "version": snapshot.version,
                        "rev": new_rev,
                        "commit_msg": commit_msg,
                    },
                )
            )
        return snapshot, new_rev

    def upsert_view_state(self, actor_id: str, view: NodeViewState) -> NodeViewState:
        """Update pure UI coordinates/collapsed state without mutating semantic working_rev."""
        self._scope.require(actor_id, view.canvas_id, "write")
        return self._store.upsert_view_state(view)

    def _prepare_validated_edges(
        self,
        actor_id: str,
        canvas_id: str,
        candidate_links: list[dict[str, Any]],
        *,
        pending_nodes: dict[str, Node] | None = None,
        archived_node_ids: set[str] | frozenset[str] = (),
    ) -> list[Edge]:
        """Validate endpoints, reject self-loops/cycles, and deduplicate (src, dst, relation)."""
        if not candidate_links:
            return []

        existing_edges = self._store.list_working_edges(canvas_id)
        existing_by_key: dict[tuple[str, str, str], Edge] = {}
        effective_edges_by_id: dict[str, Edge] = {}
        archived_uris = {
            NodeRef(canvas_id=canvas_id, node_id=nid).to_uri()
            for nid in archived_node_ids
        }

        for existing in existing_edges:
            if existing.status != "active":
                continue
            if existing.src_ref in archived_uris or existing.dst_ref in archived_uris:
                continue
            effective_edges_by_id[existing.id] = existing
            key = (existing.src_ref, existing.dst_ref, str(existing.relation))
            existing_by_key.setdefault(key, existing)

        deduped_by_key: dict[tuple[str, str, str], Edge] = {}
        ordered_keys: list[tuple[str, str, str]] = []

        for item in candidate_links:
            status: EdgeStatus = item.get("status", "active")
            allow_archived = status != "active"
            parsed_src = self._validate_edge_endpoint(
                actor_id,
                canvas_id,
                item["src_ref"],
                pending_nodes=pending_nodes,
                archived_node_ids=archived_node_ids,
                allow_archived=allow_archived,
            )
            parsed_dst = self._validate_edge_endpoint(
                actor_id,
                canvas_id,
                item["dst_ref"],
                pending_nodes=pending_nodes,
                archived_node_ids=archived_node_ids,
                allow_archived=allow_archived,
            )
            src_uri = parsed_src.to_uri()
            dst_uri = parsed_dst.to_uri()
            relation = item["relation"]

            key = (src_uri, dst_uri, str(relation))
            prior_existing = existing_by_key.get(key)
            rationale = item.get("rationale") or (
                prior_existing.rationale if prior_existing else ""
            )
            if key in deduped_by_key:
                edge_id = deduped_by_key[key].id
            else:
                default_id = prior_existing.id if prior_existing else _new_id("e")
                edge_id = item.get("edge_id") or default_id

            edge = Edge(
                id=edge_id,
                canvas_id=canvas_id,
                src_ref=src_uri,
                dst_ref=dst_uri,
                relation=relation,
                status=status,
                rationale=rationale,
            )
            if src_uri == dst_uri:
                raise InvalidReferenceError(
                    f"Self-loop edge is not allowed on '{src_uri}' ({relation})",
                    details={
                        "canvas_id": canvas_id,
                        "src_ref": src_uri,
                        "dst_ref": dst_uri,
                        "relation": relation,
                    },
                )
            if status == "active":
                src_node = self._resolve_endpoint_node(
                    actor_id, canvas_id, parsed_src, pending_nodes=pending_nodes
                )
                dst_node = self._resolve_endpoint_node(
                    actor_id, canvas_id, parsed_dst, pending_nodes=pending_nodes
                )
                if src_node is not None and dst_node is not None:
                    mismatch = semantic_edge_mismatch_reason(
                        src_node.kind, dst_node.kind, str(relation)
                    )
                    if mismatch:
                        raise InvalidReferenceError(
                            f"Invalid semantic edge {src_node.id} "
                            f"--[{relation}]--> {dst_node.id}: {mismatch}",
                            details={
                                "canvas_id": canvas_id,
                                "src_ref": src_uri,
                                "dst_ref": dst_uri,
                                "src_kind": src_node.kind,
                                "dst_kind": dst_node.kind,
                                "relation": str(relation),
                            },
                        )
            if key not in deduped_by_key:
                ordered_keys.append(key)
            deduped_by_key[key] = edge
            if status == "active":
                effective_edges_by_id[edge.id] = edge
            else:
                effective_edges_by_id.pop(edge.id, None)

        prepared_edges = [deduped_by_key[k] for k in ordered_keys]
        has_new_dag = any(
            e.status == "active" and str(e.relation) in _DAG_EDGE_RELATIONS
            for e in prepared_edges
        )
        if has_new_dag:
            dag = nx.DiGraph()
            for e in effective_edges_by_id.values():
                if e.status != "active" or str(e.relation) not in _DAG_EDGE_RELATIONS:
                    continue
                dag.add_edge(e.src_ref, e.dst_ref, relation=str(e.relation))

            if dag.number_of_edges() > 0 and not nx.is_directed_acyclic_graph(dag):
                cycle = nx.find_cycle(dag, orientation="original")
                titles_by_id = {
                    n.id: n.title for n in self._store.list_working_nodes(canvas_id)
                }
                if pending_nodes:
                    for nid, node in pending_nodes.items():
                        titles_by_id[nid] = node.title

                def _fmt(ref_str: str) -> str:
                    nid = ref_str.split(":")[-1]
                    title = titles_by_id.get(nid)
                    return f"「{title}」({nid})" if title else nid

                cycle_nodes = [u for u, _, _ in cycle] + [cycle[0][0]]
                chain_parts = [_fmt(cycle[0][0])]
                for u, v, _ in cycle:
                    rel = dag[u][v].get("relation", "depends_on")
                    chain_parts.append(f"--[{rel}]--> {_fmt(v)}")
                raise InvalidReferenceError(
                    "Dependency cycle detected in graph edges: "
                    + " ".join(chain_parts)
                    + ". Reverse one edge direction or use a non-dependency relation "
                    "('references', 'supports', 'qualifies') instead.",
                    details={
                        "canvas_id": canvas_id,
                        "cycle": cycle_nodes,
                        "relations": sorted(_DAG_EDGE_RELATIONS),
                    },
                )

        return prepared_edges

    def _validate_edge_endpoint(
        self,
        actor_id: str,
        canvas_id: str,
        ref_uri: str,
        *,
        pending_node_ids: set[str] | None = None,
        pending_nodes: dict[str, Node] | None = None,
        archived_node_ids: set[str] | frozenset[str] = (),
        allow_archived: bool = False,
    ) -> NodeRef:
        ref = NodeRef.parse(ref_uri)
        if ref.canvas_id != canvas_id and ref.version is None:
            raise InvalidReferenceError(
                f"Cross-canvas edge endpoint '{ref_uri}' must target "
                "an immutable snapshot version (@vN)",
                details={"canvas_id": canvas_id, "ref": ref_uri},
            )
        if ref.canvas_id == canvas_id and ref.version is None:
            if not allow_archived and ref.node_id in archived_node_ids:
                raise InvalidReferenceError(
                    f"Cannot link archived node '{ref.to_uri()}'",
                    details={"canvas_id": canvas_id, "ref": ref.to_uri()},
                )
            if pending_nodes and ref.node_id in pending_nodes:
                pending_node = pending_nodes[ref.node_id]
                if not allow_archived and pending_node.status == "archived":
                    raise InvalidReferenceError(
                        f"Cannot link archived node '{ref.to_uri()}'",
                        details={"canvas_id": canvas_id, "ref": ref.to_uri()},
                    )
                return ref
            if pending_node_ids and ref.node_id in pending_node_ids:
                return ref
        # Ensure target node exists, is readable by the actor, and is active unless archiving.
        node = self.read_node(actor_id, ref.to_uri(), via_canvas_id=canvas_id)
        if not allow_archived and node.status == "archived":
            raise InvalidReferenceError(
                f"Cannot link archived node '{ref.to_uri()}'",
                details={"canvas_id": canvas_id, "ref": ref.to_uri()},
            )
        return ref

    def _resolve_endpoint_node(
        self,
        actor_id: str,
        canvas_id: str,
        ref: NodeRef,
        *,
        pending_nodes: dict[str, Node] | None = None,
    ) -> Node | None:
        """Resolve an edge endpoint Node object from pending batch writes or persisted storage."""
        if ref.canvas_id == canvas_id and ref.version is None:
            if pending_nodes and ref.node_id in pending_nodes:
                return pending_nodes[ref.node_id]
        try:
            return self.read_node(actor_id, ref.to_uri(), via_canvas_id=canvas_id)
        except Exception:
            return None
