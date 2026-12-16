"""Lightweight Memory Lifecycle & Consolidation built on staged ``proposed`` changesets."""

from __future__ import annotations

import uuid
from collections import defaultdict
from math import hypot
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from memcanvas.domain.errors import NotFoundError
from memcanvas.domain.models import (
    Attachment,
    Edge,
    EventRecord,
    MemoryMaintenanceFinding,
    MemoryMaintenanceReport,
    MemoryProposal,
    MemoryProposalItem,
    MemoryProposalMatch,
    Node,
    NodeKind,
    NodeRef,
)
from memcanvas.engine.artifacts import check_code_ref_drift, default_allowed_code_roots
from memcanvas.engine.composition import extract_terms
from memcanvas.engine.composition_validator import CompositionValidator
from memcanvas.engine.scope import ScopeManager
from memcanvas.storage.sqlite_store import SQLiteStore

if TYPE_CHECKING:
    from memcanvas.engine.embeddings import TextEmbedder

_SUPERSEDE_CUES = (
    "replace",
    "replaces",
    "supersede",
    "supersedes",
    "deprecate",
    "deprecated",
    "migrate",
    "migrated",
    "instead of",
    "no longer",
    "switch from",
    "替换",
    "替代",
    "弃用",
    "改为",
    "不再",
    "取代",
)


def _cosine(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    na = hypot(*a)
    nb = hypot(*b)
    if not na or not nb or len(a) != len(b):
        return 0.0
    return max(0.0, min(1.0, sum(x * y for x, y in zip(a, b, strict=True)) / (na * nb)))


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


class ConsolidationEngine:
    """Stages proposed memory items with dedup/supersession matching and maintenance checks."""

    def __init__(self, store: SQLiteStore, scope: ScopeManager) -> None:
        self._store = store
        self._scope = scope
        self._validator = CompositionValidator(store)

    def propose_memory(
        self,
        actor_id: str,
        canvas_id: str,
        items: list[dict[str, Any]],
        *,
        expected_rev: int | None = None,
        embedder: TextEmbedder | None = None,
        run_id: str | None = None,
    ) -> MemoryProposal:
        """Stage candidate memory items as ``proposed`` nodes/edges with similarity matching."""
        self._scope.require(actor_id, canvas_id, "write")
        proposal_id = f"prop_{uuid.uuid4().hex[:10]}"

        with self._store.transaction():
            canvas = self._store.get_canvas(canvas_id)
            rev_to_check = canvas.working_rev if expected_rev is None else expected_rev
            active_nodes = [
                n
                for n in self._store.list_working_nodes(canvas_id)
                if n.status == "active" and n.kind != "capsule"
            ]
            active_term_sets = {
                n.id: set(extract_terms(f"{n.title} {n.content}")) for n in active_nodes
            }
            active_title_sets = {n.id: set(extract_terms(n.title)) for n in active_nodes}

            active_vectors: dict[str, tuple[float, ...]] = {}
            if embedder is not None and active_nodes:
                try:
                    vecs = embedder.embed([f"{n.title}\n{n.content}" for n in active_nodes])
                    if len(vecs) == len(active_nodes):
                        active_vectors = {
                            n.id: v for n, v in zip(active_nodes, vecs, strict=True)
                        }
                except Exception:
                    active_vectors = {}

            staged_nodes: list[Node] = []
            staged_edges: list[Edge] = []
            proposal_items: list[MemoryProposalItem] = []

            for raw in items:
                kind: NodeKind = raw["kind"]
                title = str(raw["title"]).strip()
                content = str(raw.get("content", "")).strip()
                source_ref = raw.get("source_ref")
                progress = raw.get("progress")
                intent = str(raw.get("intent", "auto")).lower()
                raw_atts = raw.get("attachments") or []
                parsed_atts = [
                    a if isinstance(a, Attachment) else Attachment.model_validate(a)
                    for a in raw_atts
                ]

                cand_text = f"{title} {content}".strip()
                cand_terms = set(extract_terms(cand_text))
                cand_title_terms = set(extract_terms(title))

                # FTS5 hits boost
                fts_scores: dict[str, float] = {}
                for hit_node, bm25 in self._store.search_working_nodes(
                    cand_text, [canvas_id], limit=8
                ):
                    if hit_node.status == "active" and hit_node.kind != "capsule":
                        fts_scores[hit_node.id] = min(1.0, max(0.15, (bm25 + 1.0) / 5.0))

                cand_vec: tuple[float, ...] | None = None
                if active_vectors and embedder is not None:
                    try:
                        vecs = embedder.embed([cand_text], query=True)
                        if vecs:
                            cand_vec = vecs[0]
                    except Exception:
                        cand_vec = None

                matches: list[MemoryProposalMatch] = []
                for existing in active_nodes:
                    full_jac = _jaccard(cand_terms, active_term_sets[existing.id])
                    title_jac = _jaccard(cand_title_terms, active_title_sets[existing.id])
                    fts_s = fts_scores.get(existing.id, 0.0)
                    sem_s = (
                        _cosine(cand_vec, active_vectors[existing.id])
                        if (cand_vec is not None and existing.id in active_vectors)
                        else 0.0
                    )
                    if sem_s > 0:
                        blended = max(
                            title_jac,
                            0.40 * sem_s + 0.35 * full_jac + 0.25 * title_jac,
                        )
                    else:
                        blended = max(
                            title_jac * 0.95,
                            0.55 * full_jac + 0.30 * title_jac + 0.15 * fts_s,
                        )
                    score = round(min(1.0, blended), 4)
                    if score >= 0.25:
                        reasons: list[str] = []
                        if title_jac >= 0.4:
                            reasons.append(f"title_overlap={title_jac:.2f}")
                        if full_jac >= 0.3:
                            reasons.append(f"lexical={full_jac:.2f}")
                        if sem_s >= 0.5:
                            reasons.append(f"semantic={sem_s:.2f}")
                        if fts_s > 0:
                            reasons.append("fts_hit")
                        matches.append(
                            MemoryProposalMatch(
                                node_id=existing.id,
                                title=existing.title,
                                kind=existing.kind,
                                score=score,
                                match_reason=", ".join(reasons) or "lexical_match",
                            )
                        )
                matches.sort(key=lambda m: (-m.score, m.node_id))
                top_matches = matches[:5]

                lower_text = cand_text.lower()
                has_supersede_cue = any(cue in lower_text for cue in _SUPERSEDE_CUES)
                recommended: Literal["create", "update", "supersedes"] = "create"
                target_node_id: str | None = None

                if top_matches and intent != "create":
                    best = top_matches[0]
                    if intent == "supersede" and best.score >= 0.25:
                        recommended = "supersedes"
                        target_node_id = best.node_id
                    elif intent == "update" and best.score >= 0.25:
                        recommended = "update"
                        target_node_id = best.node_id
                    elif best.score >= 0.40 and has_supersede_cue:
                        recommended = "supersedes"
                        target_node_id = best.node_id
                    elif best.score >= 0.62 and best.kind == kind:
                        recommended = "update"
                        target_node_id = best.node_id
                    elif best.score >= 0.75:
                        recommended = "supersedes"
                        target_node_id = best.node_id

                staged_node_id = f"pn_{uuid.uuid4().hex[:8]}"
                extra_meta = dict(raw.get("metadata") or {})
                extra_meta.update(
                    {
                        "proposal_id": proposal_id,
                        "proposal_actor": actor_id,
                        "recommended_action": recommended,
                        "target_node_id": target_node_id,
                        "proposal_matches": [m.model_dump() for m in top_matches],
                    }
                )
                node = Node(
                    id=staged_node_id,
                    canvas_id=canvas_id,
                    kind=kind,
                    title=title,
                    content=content,
                    source_ref=source_ref,
                    status="proposed",
                    progress=progress,
                    attachments=parsed_atts,
                    metadata=extra_meta,
                )
                staged_nodes.append(node)

                staged_edge_id: str | None = None
                if recommended == "supersedes" and target_node_id is not None:
                    staged_edge_id = f"pe_{uuid.uuid4().hex[:8]}"
                    staged_edges.append(
                        Edge(
                            id=staged_edge_id,
                            canvas_id=canvas_id,
                            src_ref=NodeRef(canvas_id=canvas_id, node_id=staged_node_id).to_uri(),
                            dst_ref=NodeRef(canvas_id=canvas_id, node_id=target_node_id).to_uri(),
                            relation="supersedes",
                            status="proposed",
                            rationale=(
                                f"Proposed replacement for '{target_node_id}' "
                                f"(proposal {proposal_id})"
                            ),
                        )
                    )

                proposal_items.append(
                    MemoryProposalItem(
                        staged_node_id=staged_node_id,
                        kind=kind,
                        title=title,
                        content=content,
                        recommended_action=recommended,
                        target_node_id=target_node_id,
                        staged_edge_id=staged_edge_id,
                        matches=top_matches,
                    )
                )

            _, _, new_rev = self._store.mutate_working_graph_batch(
                canvas_id, staged_nodes, staged_edges, rev_to_check
            )
            self._store.append_event(
                EventRecord(
                    run_id=run_id,
                    event_type="memory.proposed",
                    actor_id=actor_id,
                    canvas_id=canvas_id,
                    payload={
                        "proposal_id": proposal_id,
                        "item_count": len(proposal_items),
                        "rev": new_rev,
                    },
                )
            )
        return MemoryProposal(
            proposal_id=proposal_id,
            canvas_id=canvas_id,
            actor_id=actor_id,
            status="pending",
            working_rev=new_rev,
            items=proposal_items,
        )

    def list_proposals(self, actor_id: str, canvas_id: str) -> list[MemoryProposal]:
        """List all pending staged proposals on ``canvas_id``."""
        self._scope.require(actor_id, canvas_id, "read")
        canvas = self._store.get_canvas(canvas_id)
        proposed_nodes = [
            n for n in self._store.list_working_nodes(canvas_id) if n.status == "proposed"
        ]
        proposed_edges = [
            e for e in self._store.list_working_edges(canvas_id) if e.status == "proposed"
        ]
        edge_by_src: dict[str, Edge] = {}
        for edge in proposed_edges:
            src_ref = NodeRef.parse(edge.src_ref)
            if src_ref.canvas_id == canvas_id:
                edge_by_src[src_ref.node_id] = edge

        grouped: dict[str, list[Node]] = defaultdict(list)
        for node in proposed_nodes:
            pid = str(node.metadata.get("proposal_id") or f"prop_untracked_{node.id}")
            grouped[pid].append(node)

        proposals: list[MemoryProposal] = []
        for pid, nodes in grouped.items():
            actor = str(nodes[0].metadata.get("proposal_actor") or "unknown")
            p_items: list[MemoryProposalItem] = []
            for node in nodes:
                action = str(node.metadata.get("recommended_action") or "create")
                if action not in ("create", "update", "supersedes"):
                    action = "create"
                target_id = node.metadata.get("target_node_id")
                raw_matches = node.metadata.get("proposal_matches") or []
                parsed_matches = [
                    MemoryProposalMatch.model_validate(m)
                    for m in raw_matches
                    if isinstance(m, dict)
                ]
                staged_edge = edge_by_src.get(node.id)
                p_items.append(
                    MemoryProposalItem(
                        staged_node_id=node.id,
                        kind=node.kind,
                        title=node.title,
                        content=node.content,
                        recommended_action=action,  # type: ignore[arg-type]
                        target_node_id=str(target_id) if isinstance(target_id, str) else None,
                        staged_edge_id=staged_edge.id if staged_edge is not None else None,
                        matches=parsed_matches,
                    )
                )
            proposals.append(
                MemoryProposal(
                    proposal_id=pid,
                    canvas_id=canvas_id,
                    actor_id=actor,
                    status="pending",
                    working_rev=canvas.working_rev,
                    items=p_items,
                    created_at=nodes[0].created_at,
                )
            )
        proposals.sort(key=lambda p: p.created_at)
        return proposals

    def review_proposal(
        self,
        actor_id: str,
        canvas_id: str,
        proposal_id: str,
        *,
        decision: Literal["accept", "reject"],
        expected_rev: int,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        """Atomically accept or reject a staged proposal batch under optimistic concurrency."""
        self._scope.require(actor_id, canvas_id, "write")
        with self._store.transaction():
            all_nodes = self._store.list_working_nodes(canvas_id)
            nodes_by_id = {n.id: n for n in all_nodes}
            staged_nodes = [
                n
                for n in all_nodes
                if n.status == "proposed" and n.metadata.get("proposal_id") == proposal_id
            ]
            if not staged_nodes:
                raise NotFoundError(
                    f"Pending proposal '{proposal_id}' not found on canvas '{canvas_id}'",
                    details={"canvas_id": canvas_id, "proposal_id": proposal_id},
                )
            staged_uris = {
                NodeRef(canvas_id=canvas_id, node_id=n.id).to_uri() for n in staged_nodes
            }
            staged_edges = [
                e
                for e in self._store.list_working_edges(canvas_id)
                if e.status == "proposed"
                and (e.src_ref in staged_uris or e.dst_ref in staged_uris)
            ]

            nodes_to_write: list[Node] = []
            edges_to_write: list[Edge] = []
            merged_node_ids: list[str] = []
            merged_edge_ids: list[str] = []
            archived_node_ids: list[str] = []

            if decision == "accept":
                for snode in staged_nodes:
                    action = str(snode.metadata.get("recommended_action") or "create")
                    target_id = snode.metadata.get("target_node_id")
                    clean_meta = {
                        k: v
                        for k, v in snode.metadata.items()
                        if k
                        not in {
                            "proposal_id",
                            "proposal_actor",
                            "recommended_action",
                            "target_node_id",
                            "proposal_matches",
                        }
                    }
                    clean_meta["merged_from_proposal_id"] = proposal_id

                    if (
                        action == "update"
                        and isinstance(target_id, str)
                        and target_id in nodes_by_id
                        and nodes_by_id[target_id].status == "active"
                    ):
                        target = nodes_by_id[target_id]
                        merged_atts = list(target.attachments)
                        seen_att_ids = {a.id for a in merged_atts}
                        for att in snode.attachments:
                            if att.id not in seen_att_ids:
                                merged_atts.append(att)
                        updated_target = target.model_copy(
                            update={
                                "title": snode.title or target.title,
                                "content": snode.content or target.content,
                                "source_ref": snode.source_ref or target.source_ref,
                                "progress": snode.progress or target.progress,
                                "attachments": merged_atts,
                                "metadata": {**target.metadata, **clean_meta},
                            }
                        )
                        nodes_to_write.append(updated_target)
                        merged_node_ids.append(updated_target.id)
                        # Archive temporary staging stub
                        nodes_to_write.append(snode.model_copy(update={"status": "archived"}))
                        archived_node_ids.append(snode.id)
                    else:
                        promoted = snode.model_copy(
                            update={"status": "active", "metadata": clean_meta}
                        )
                        nodes_to_write.append(promoted)
                        merged_node_ids.append(promoted.id)

                for sedge in staged_edges:
                    # Only promote edges whose endpoints are not archived stubs.
                    src_id = NodeRef.parse(sedge.src_ref).node_id
                    if src_id in archived_node_ids:
                        edges_to_write.append(sedge.model_copy(update={"status": "archived"}))
                    else:
                        promoted_edge = sedge.model_copy(update={"status": "active"})
                        edges_to_write.append(promoted_edge)
                        merged_edge_ids.append(promoted_edge.id)

                _, _, new_rev = self._store.mutate_working_graph_batch(
                    canvas_id, nodes_to_write, edges_to_write, expected_rev
                )
                composition_findings = self._validator.validate_canvas(canvas_id)
                self._store.append_event(
                    EventRecord(
                        run_id=run_id,
                        event_type="memory.proposal_accepted",
                        actor_id=actor_id,
                        canvas_id=canvas_id,
                        payload={
                            "proposal_id": proposal_id,
                            "merged_node_ids": merged_node_ids,
                            "merged_edge_ids": merged_edge_ids,
                            "rev": new_rev,
                        },
                    )
                )
                return {
                    "proposal_id": proposal_id,
                    "canvas_id": canvas_id,
                    "decision": "accept",
                    "working_rev": new_rev,
                    "merged_node_ids": merged_node_ids,
                    "merged_edge_ids": merged_edge_ids,
                    "composition_findings": [
                        f.model_dump(mode="json") for f in composition_findings
                    ],
                }

            # Reject: archive staged nodes and edges cleanly without touching active nodes
            for snode in staged_nodes:
                nodes_to_write.append(snode.model_copy(update={"status": "archived"}))
                archived_node_ids.append(snode.id)
            for sedge in staged_edges:
                edges_to_write.append(sedge.model_copy(update={"status": "archived"}))

            _, _, new_rev = self._store.mutate_working_graph_batch(
                canvas_id, nodes_to_write, edges_to_write, expected_rev
            )
            self._store.append_event(
                EventRecord(
                    run_id=run_id,
                    event_type="memory.proposal_rejected",
                    actor_id=actor_id,
                    canvas_id=canvas_id,
                    payload={
                        "proposal_id": proposal_id,
                        "archived_node_ids": archived_node_ids,
                        "rev": new_rev,
                    },
                )
            )
            return {
                "proposal_id": proposal_id,
                "canvas_id": canvas_id,
                "decision": "reject",
                "working_rev": new_rev,
                "archived_node_ids": archived_node_ids,
            }

    def analyze_maintenance(
        self,
        actor_id: str,
        canvas_id: str,
        *,
        base_dir: Path | None = None,
        allowed_code_roots: list[Path] | None = None,
    ) -> MemoryMaintenanceReport:
        """Deterministic zero-LLM memory hygiene scan for superseded, stale, and outdated items."""
        self._scope.require(actor_id, canvas_id, "read")
        canvas = self._store.get_canvas(canvas_id)
        active_nodes = [
            n for n in self._store.list_working_nodes(canvas_id) if n.status == "active"
        ]
        active_by_id = {n.id: n for n in active_nodes}
        active_edges = [
            e for e in self._store.list_working_edges(canvas_id) if e.status == "active"
        ]
        findings: list[MemoryMaintenanceFinding] = []

        # 1. Active nodes superseded by another active node
        seen_superseded: set[str] = set()
        for edge in active_edges:
            if edge.relation != "supersedes":
                continue
            src = NodeRef.parse(edge.src_ref)
            dst = NodeRef.parse(edge.dst_ref)
            if (
                src.canvas_id == canvas_id
                and dst.canvas_id == canvas_id
                and src.node_id in active_by_id
                and dst.node_id in active_by_id
                and dst.node_id not in seen_superseded
            ):
                seen_superseded.add(dst.node_id)
                findings.append(
                    MemoryMaintenanceFinding(
                        code="UNARCHIVED_SUPERSEDED",
                        severity="warning",
                        node_ids=[dst.node_id, src.node_id],
                        message=(
                            f"Active node '{active_by_id[dst.node_id].title}' ({dst.node_id}) "
                            f"is superseded by '{active_by_id[src.node_id].title}' ({src.node_id})."
                        ),
                        suggested_action="archive_superseded_node",
                        details={
                            "superseded_node_id": dst.node_id,
                            "replacement_node_id": src.node_id,
                        },
                    )
                )

        # 2. Stale or missing code_ref attachments
        resolved_base = base_dir
        if resolved_base is None and self._store.db_path != ":memory:":
            resolved_base = Path(self._store.db_path).expanduser().resolve().parent
        roots = allowed_code_roots or (
            default_allowed_code_roots(resolved_base) if resolved_base is not None else None
        )
        if resolved_base is not None:
            for node in active_nodes:
                for att in node.attachments:
                    if att.type != "code_ref":
                        continue
                    drift = check_code_ref_drift(
                        att, base_dir=resolved_base, allowed_roots=roots
                    )
                    if drift["status"] == "stale":
                        findings.append(
                            MemoryMaintenanceFinding(
                                code="STALE_CODE_REF",
                                severity="warning",
                                node_ids=[node.id],
                                message=(
                                    f"Code reference '{att.uri}' on '{node.title}' ({node.id}) "
                                    "drifted from its recorded SHA-256 fingerprint."
                                ),
                                suggested_action="sync_code_drift",
                                details={"attachment_id": att.id, "uri": att.uri},
                            )
                        )
                    elif drift["status"] == "missing":
                        findings.append(
                            MemoryMaintenanceFinding(
                                code="MISSING_CODE_REF",
                                severity="error",
                                node_ids=[node.id],
                                message=(
                                    f"Code reference '{att.uri}' on '{node.title}' ({node.id}) "
                                    "no longer exists on disk."
                                ),
                                suggested_action="update_or_remove_code_ref",
                                details={"attachment_id": att.id, "uri": att.uri},
                            )
                        )

        # 3. Outdated mounted Capsules
        latest_by_canvas: dict[str, tuple[int, str]] = {}
        for cap in self._store.list_capsules():
            prev = latest_by_canvas.get(cap.source_canvas_id)
            if prev is None or cap.source_version > prev[0]:
                latest_by_canvas[cap.source_canvas_id] = (cap.source_version, cap.id)

        for imp in self._store.list_canvas_imports(canvas_id):
            if imp.target_node_id not in active_by_id:
                continue
            try:
                cap = self._store.get_capsule(imp.capsule_id)
            except Exception:
                continue
            latest = latest_by_canvas.get(cap.source_canvas_id)
            if latest is not None and latest[0] > cap.source_version:
                findings.append(
                    MemoryMaintenanceFinding(
                        code="OUTDATED_CAPSULE_IMPORT",
                        severity="warning",
                        node_ids=[imp.target_node_id],
                        message=(
                            f"Mounted capsule '{active_by_id[imp.target_node_id].title}' is at "
                            f"@v{cap.source_version}, while @v{latest[0]} "
                            f"({latest[1]}) is available."
                        ),
                        suggested_action="upgrade_capsule_import",
                        details={
                            "capsule_id": cap.id,
                            "current_version": cap.source_version,
                            "latest_version": latest[0],
                            "latest_capsule_id": latest[1],
                        },
                    )
                )

        return MemoryMaintenanceReport(
            canvas_id=canvas_id,
            working_rev=canvas.working_rev,
            finding_count=len(findings),
            findings=findings,
        )
