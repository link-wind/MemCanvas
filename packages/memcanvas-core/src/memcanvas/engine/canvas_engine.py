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
        parsed_src = self._validate_edge_endpoint(actor_id, canvas_id, src_ref)
        parsed_dst = self._validate_edge_endpoint(actor_id, canvas_id, dst_ref)

        edge = Edge(
            id=edge_id or _new_id("e"),
            canvas_id=canvas_id,
            src_ref=parsed_src.to_uri(),
            dst_ref=parsed_dst.to_uri(),
            relation=relation,
            status=status,
            rationale=rationale,
        )
        saved, new_rev = self._store.upsert_working_edge(edge, expected_rev)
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
        edges_to_save: list[Edge] = []
        for item in links:
            parsed_src = self._validate_edge_endpoint(actor_id, canvas_id, item["src_ref"])
            parsed_dst = self._validate_edge_endpoint(actor_id, canvas_id, item["dst_ref"])
            edges_to_save.append(
                Edge(
                    id=item.get("edge_id") or _new_id("e"),
                    canvas_id=canvas_id,
                    src_ref=parsed_src.to_uri(),
                    dst_ref=parsed_dst.to_uri(),
                    relation=item["relation"],
                    status=item.get("status", "active"),
                    rationale=item.get("rationale", ""),
                )
            )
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
        nodes = {n.id: n for n in self._store.list_working_nodes(canvas_id)}
        if node_id not in nodes:
            raise InvalidReferenceError(
                f"Node '{node_id}' not found in canvas '{canvas_id}'",
                details={"canvas_id": canvas_id, "node_id": node_id},
            )

        edges = self._store.list_working_edges(canvas_id)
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
        snapshot, new_rev = self._store.commit_snapshot(
            canvas_id, expected_rev, commit_msg=commit_msg
        )
        self._store.append_event(
            EventRecord(
                run_id=run_id,
                event_type="canvas.snapshot_committed",
                actor_id=actor_id,
                canvas_id=canvas_id,
                payload={"version": snapshot.version, "rev": new_rev, "commit_msg": commit_msg},
            )
        )
        return snapshot, new_rev

    def upsert_view_state(self, actor_id: str, view: NodeViewState) -> NodeViewState:
        """Update pure UI coordinates/collapsed state without mutating semantic working_rev."""
        self._scope.require(actor_id, view.canvas_id, "write")
        return self._store.upsert_view_state(view)

    def _validate_edge_endpoint(self, actor_id: str, canvas_id: str, ref_uri: str) -> NodeRef:
        ref = NodeRef.parse(ref_uri)
        if ref.canvas_id != canvas_id and ref.version is None:
            raise InvalidReferenceError(
                f"Cross-canvas edge endpoint '{ref_uri}' must target "
                "an immutable snapshot version (@vN)",
                details={"canvas_id": canvas_id, "ref": ref_uri},
            )
        # Ensure target node exists and is readable by the actor.
        self.read_node(actor_id, ref.to_uri(), via_canvas_id=canvas_id)
        return ref
