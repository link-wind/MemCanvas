"""Composition Engine: Agent-authored Pack, Linting, DAG Import, Recursive Expand."""

from __future__ import annotations

import math
import re
import uuid
from collections import Counter, defaultdict, deque
from typing import TYPE_CHECKING

import networkx as nx

from memcanvas.domain.errors import (
    ContainmentCycleError,
    ContractValidationError,
)
from memcanvas.domain.models import (
    CanvasSnapshot,
    Capsule,
    CapsuleContract,
    CapsuleDependency,
    CapsuleImport,
    CompositionFinding,
    Edge,
    EventRecord,
    ExpandResult,
    LintWarning,
    Node,
    NodeRef,
)
from memcanvas.engine.canvas_engine import _DAG_EDGE_RELATIONS
from memcanvas.engine.composition_validator import (
    CompositionValidator,
    SemanticReviewCallable,
)
from memcanvas.engine.scope import ScopeManager
from memcanvas.storage.sqlite_store import SQLiteStore

if TYPE_CHECKING:
    from memcanvas.runtime.gateway import ProviderGateway

_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{2,}|[\u4e00-\u9fff]{2,}")
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "are",
        "was",
        "were",
        "have",
        "has",
        "had",
        "not",
        "but",
        "can",
        "may",
        "will",
        "into",
        "when",
        "where",
        "which",
        "their",
        "they",
        "them",
        "these",
        "those",
        "than",
        "then",
        "also",
        "only",
        "under",
        "over",
        "about",
        "using",
        "used",
        "based",
    }
)


def estimate_tokens(text: str) -> int:
    """Fast, deterministic offline token estimate (~4 chars/token ASCII, ~1.5 chars/token CJK)."""
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cjk
    return max(1, int(other / 4.0 + cjk / 1.5))


def extract_terms(text: str) -> list[str]:
    """Extract normalized lexical terms for deterministic detail indexing and expansion hints."""
    terms: list[str] = []
    for raw in _WORD_RE.findall(text):
        tok = raw.lower()
        if tok in _STOPWORDS:
            continue
        if all("\u4e00" <= ch <= "\u9fff" for ch in tok) and len(tok) > 2:
            # Add bigrams for Chinese phrases so substring queries match reliably.
            for i in range(len(tok) - 1):
                terms.append(tok[i : i + 2])
        terms.append(tok)
    return list(dict.fromkeys(terms))


def _node_text_tokens(node: Node) -> int:
    # Include serialized JSON key/metadata overhead (~28 tokens) so expand_capsule
    # stays strictly within its advertised tool-output token budget.
    header = f"[{node.kind}:{node.id}] {node.title}"
    src = f" (source: {node.source_ref})" if node.source_ref else ""
    return estimate_tokens(f"{header}{src}\n{node.content}") + 28


def _edge_text_tokens(edge: Edge) -> int:
    return estimate_tokens(f"{edge.src_ref} {edge.relation} {edge.dst_ref} {edge.rationale}") + 14


def _node_preview(node: Node, pointer: str, budget: int) -> Node | None:
    suffix = f"[…] Truncated preview. {pointer}"
    preview = node.model_copy(update={"content": suffix})
    if _node_text_tokens(preview) >= budget:
        return None
    lo, hi = 0, len(node.content)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        candidate = node.model_copy(update={"content": f"{node.content[:mid]}\n{suffix}"})
        if _node_text_tokens(candidate) <= budget:
            lo = mid
        else:
            hi = mid - 1
    return node.model_copy(update={"content": f"{node.content[:lo].rstrip()}\n{suffix}"})


class CompositionEngine:
    """Implements Pack / Lint / Import / Recursive Expand with strict DAG and budget invariants."""

    def __init__(self, store: SQLiteStore, scope: ScopeManager) -> None:
        self._store = store
        self._scope = scope
        self.validator = CompositionValidator(store)

    def validate_composition(
        self,
        actor_id: str,
        canvas_id: str,
        *,
        enable_semantic_review: bool = False,
        gateway: ProviderGateway | None = None,
        model: str = "deepseek-v3.2",
        provider_name: str | None = None,
        timeout_seconds: float = 15.0,
        semantic_reviewer: SemanticReviewCallable | None = None,
    ) -> list[CompositionFinding]:
        """Validate cross-capsule composition compatibility (L1/L2 + optional L3)."""
        self._scope.require(actor_id, canvas_id, "read")
        return self.validator.validate_canvas(
            canvas_id,
            enable_semantic_review=enable_semantic_review,
            gateway=gateway,
            model=model,
            provider_name=provider_name,
            timeout_seconds=timeout_seconds,
            semantic_reviewer=semantic_reviewer,
        )

    def pack_canvas(
        self,
        actor_id: str,
        canvas_id: str,
        contract: CapsuleContract,
        *,
        expected_rev: int,
        commit_msg: str = "pack_canvas",
        enable_lint: bool = True,
        enable_detail_index: bool = True,
        capsule_id: str | None = None,
        run_id: str | None = None,
    ) -> tuple[Capsule, int]:
        """Freeze an immutable snapshot, validate/lint the agent's contract, and emit a Capsule."""
        self._scope.require(actor_id, canvas_id, "write")

        # Validate, freeze snapshot, and persist capsule atomically inside one transaction.
        with self._store.transaction():
            working_node_ids = {n.id for n in self._store.list_working_nodes(canvas_id)}
            self._validate_contract_refs(contract, working_node_ids)
            self._validate_packable_graph_health(canvas_id)

            snapshot, new_rev = self._store.commit_snapshot(
                canvas_id, expected_rev, commit_msg=commit_msg
            )

            # Auto-populate contract.dependencies from active nested Capsule nodes in snapshot.
            enriched_contract = self._merge_inferred_dependencies(snapshot, contract)

            lint_warnings: list[LintWarning] = []
            system_caveat_refs: list[str] = []
            if enable_lint:
                lint_warnings, system_caveat_refs = self._lint_contract(
                    snapshot, enriched_contract
                )
                system_caveat_refs = self._propagate_nested_caveats(snapshot, system_caveat_refs)

            detail_index = self._build_detail_index(snapshot) if enable_detail_index else {}
            node_stats = dict(Counter(n.kind for n in snapshot.nodes if n.status != "archived"))

            cap = Capsule(
                id=capsule_id or f"cap_{uuid.uuid4().hex[:10]}",
                source_canvas_id=canvas_id,
                source_version=snapshot.version,
                contract=enriched_contract,
                lint_warnings=lint_warnings,
                system_caveat_refs=system_caveat_refs,
                detail_index=detail_index,
                node_stats=node_stats,
            )
            self._store.save_capsule(cap)
            self._store.append_event(
                EventRecord(
                    run_id=run_id,
                    event_type="capsule.packed",
                    actor_id=actor_id,
                    canvas_id=canvas_id,
                    payload={
                        "capsule_id": cap.id,
                        "source_version": cap.source_version,
                        "lint_warning_count": len(lint_warnings),
                        "system_caveat_count": len(system_caveat_refs),
                        "dependency_count": len(enriched_contract.dependencies),
                    },
                )
            )
        return cap, new_rev

    def import_capsule(
        self,
        actor_id: str,
        target_canvas_id: str,
        capsule_id: str,
        *,
        expected_rev: int,
        node_id: str | None = None,
        run_id: str | None = None,
    ) -> tuple[Node, int]:
        """Attach an immutable Capsule as a node in target_canvas_id while rejecting DAG cycles."""
        saved_node, new_rev, _ = self.import_capsule_with_diagnostics(
            actor_id,
            target_canvas_id,
            capsule_id,
            expected_rev=expected_rev,
            node_id=node_id,
            run_id=run_id,
        )
        return saved_node, new_rev

    def import_capsule_with_diagnostics(
        self,
        actor_id: str,
        target_canvas_id: str,
        capsule_id: str,
        *,
        expected_rev: int,
        node_id: str | None = None,
        run_id: str | None = None,
    ) -> tuple[Node, int, list[CompositionFinding]]:
        """Attach an immutable Capsule and return non-blocking L1/L2 composition findings."""
        self._scope.require(actor_id, target_canvas_id, "write")
        self._scope.require_capsule_read(actor_id, capsule_id)
        capsule = self._store.get_capsule(capsule_id)

        cid_node = node_id or f"capnode_{uuid.uuid4().hex[:8]}"
        source_canvas = self._store.get_canvas(capsule.source_canvas_id)
        summary_lines = [f"Purpose: {capsule.contract.purpose}"]
        if capsule.contract.key_claims:
            summary_lines.append(
                "Key Claims: " + "; ".join(c.statement for c in capsule.contract.key_claims)
            )
        if capsule.contract.constraints:
            summary_lines.append(
                "Constraints: " + "; ".join(c.statement for c in capsule.contract.constraints)
            )
        if capsule.contract.assumptions:
            summary_lines.append(
                "Assumptions: " + "; ".join(a.statement for a in capsule.contract.assumptions)
            )
        if capsule.contract.caveats_and_assumptions:
            summary_lines.append(
                "Caveats: "
                + "; ".join(c.condition for c in capsule.contract.caveats_and_assumptions)
            )
        if capsule.system_caveat_refs:
            summary_lines.append(
                f"System Caveat Refs ({len(capsule.system_caveat_refs)}): "
                + ", ".join(capsule.system_caveat_refs)
            )

        capsule_node = Node(
            id=cid_node,
            canvas_id=target_canvas_id,
            kind="capsule",
            title=f"[Capsule] {source_canvas.title} @v{capsule.source_version}",
            content="\n".join(summary_lines),
            source_ref=f"{capsule.source_canvas_id}@v{capsule.source_version}",
            metadata={
                "capsule_id": capsule.id,
                "source_canvas_id": capsule.source_canvas_id,
                "source_version": capsule.source_version,
            },
        )
        with self._store.transaction():
            self._reject_containment_cycle(target_canvas_id, capsule)
            saved_node, new_rev = self._store.upsert_working_node(capsule_node, expected_rev)
            self._store.record_capsule_import(
                CapsuleImport(
                    target_canvas_id=target_canvas_id,
                    target_node_id=saved_node.id,
                    capsule_id=capsule.id,
                )
            )
            composition_findings = self.validator.validate_canvas(target_canvas_id)
            self._store.append_event(
                EventRecord(
                    run_id=run_id,
                    event_type="capsule.imported",
                    actor_id=actor_id,
                    canvas_id=target_canvas_id,
                    payload={
                        "target_node_id": saved_node.id,
                        "capsule_id": capsule.id,
                        "source_canvas_id": capsule.source_canvas_id,
                        "source_version": capsule.source_version,
                        "rev": new_rev,
                        "composition_finding_count": len(composition_findings),
                    },
                )
            )
        return saved_node, new_rev, composition_findings

    def expand_capsule(
        self,
        actor_id: str,
        capsule_id: str,
        *,
        query: str = "",
        token_budget: int = 1200,
        max_depth: int = 2,
        max_nodes_per_capsule: int = 8,
        via_canvas_id: str | None = None,
        conflict_aware: bool = True,
        run_id: str | None = None,
    ) -> ExpandResult:
        """Selectively expand a Capsule snapshot recursively (up to max_depth) under budget."""
        self._scope.require_capsule_read(actor_id, capsule_id, via_canvas_id=via_canvas_id)
        root_capsule = self._store.get_capsule(capsule_id)

        query_terms = set(extract_terms(query))
        visited_capsules: list[str] = []
        frontier: dict[str, str] = {}
        selected_nodes: list[Node] = []
        selected_node_keys: set[str] = set()
        selected_edges: list[Edge] = []
        selected_edge_ids: set[str] = set()
        omitted_node_ids: list[str] = []
        warnings: list[str] = []
        remaining_budget = max(0, token_budget)
        depth_reached = 0
        preview_node: tuple[Node, int] | None = None

        def _node_ref(cap: Capsule, node: Node) -> str:
            return NodeRef(
                canvas_id=cap.source_canvas_id, version=cap.source_version, node_id=node.id
            ).to_uri()

        def _expand_recursive(cap: Capsule, depth: int) -> None:
            nonlocal remaining_budget, depth_reached, preview_node
            if cap.id in visited_capsules:
                warnings.append(f"Skipped already-visited capsule '{cap.id}'")
                return
            visited_capsules.append(cap.id)

            snap = self._store.get_snapshot(cap.source_canvas_id, cap.source_version)
            active_nodes = [n for n in snap.nodes if n.status != "archived"]
            node_map = {n.id: n for n in active_nodes}

            # Map intra-snapshot conflict / qualifier / superseding neighbors.
            critical_neighbors: dict[str, set[str]] = defaultdict(set)
            edge_by_node: dict[str, list[Edge]] = defaultdict(list)
            for edge in snap.edges:
                if edge.status != "active":
                    continue
                src = NodeRef.parse(edge.src_ref)
                dst = NodeRef.parse(edge.dst_ref)
                if src.canvas_id == cap.source_canvas_id and dst.canvas_id == cap.source_canvas_id:
                    edge_by_node[src.node_id].append(edge)
                    edge_by_node[dst.node_id].append(edge)
                    if edge.relation in ("contradicts", "qualifies", "supersedes"):
                        critical_neighbors[src.node_id].add(dst.node_id)
                        critical_neighbors[dst.node_id].add(src.node_id)

            exported_set = set(cap.contract.exported_node_ids)
            system_caveat_ids = {
                NodeRef.parse(uri).node_id
                for uri in cap.system_caveat_refs
                if NodeRef.parse(uri).canvas_id == cap.source_canvas_id
            }

            # Compute per-snapshot IDF weights so rare specific terms outrank boilerplate words.
            node_term_sets: dict[str, set[str]] = {}
            df_counts: Counter[str] = Counter()
            for node in active_nodes:
                tset = set(extract_terms(f"{node.title} {node.content} {node.source_ref or ''}"))
                node_term_sets[node.id] = tset
                for t in tset:
                    df_counts[t] += 1
            n_docs = max(1, len(active_nodes))

            # Rank candidate nodes by IDF-weighted query match + contract priority + caveat risk.
            scored: list[tuple[float, Node]] = []
            for node in active_nodes:
                node_terms = node_term_sets[node.id]
                matched = (query_terms & node_terms) if query_terms else set()
                idf_score = sum(
                    math.log((n_docs + 1.0) / (df_counts[t] + 1.0)) + 1.0 for t in matched
                )
                is_exported = node.id in exported_set
                is_caveat = node.id in system_caveat_ids
                is_nested_cap = node.kind == "capsule"

                if query_terms and not matched and not (is_exported or is_caveat or is_nested_cap):
                    continue

                score = idf_score * 2.5
                if is_caveat:
                    score += 5.0
                if is_exported:
                    score += 2.5
                if is_nested_cap:
                    score += 3.5 if depth < max_depth else 3.0
                if node.kind == "evidence":
                    score += 0.5
                scored.append((score, node))

            scored.sort(key=lambda item: (-item[0], item[1].id))
            if depth == 1:
                top_match = next(
                    (node for _, node in scored
                     if not query_terms or query_terms & node_term_sets[node.id]),
                    None,
                )
                if top_match and _node_text_tokens(top_match) > remaining_budget:
                    preview_node = (top_match, cap.source_version)

            # Build ordered queue with conflict-aware pull-in and per-capsule selectivity cap.
            ordered_ids: list[str] = []
            seen_local: set[str] = set()
            for _, node in scored:
                if len(ordered_ids) >= max_nodes_per_capsule and node.id not in system_caveat_ids:
                    if node.kind != "capsule":
                        continue
                if node.id not in seen_local:
                    seen_local.add(node.id)
                    ordered_ids.append(node.id)
                if conflict_aware:
                    for neighbor_id in sorted(critical_neighbors.get(node.id, ())):
                        if neighbor_id in node_map and neighbor_id not in seen_local:
                            seen_local.add(neighbor_id)
                            ordered_ids.append(neighbor_id)

            nested_to_expand: list[Capsule] = []
            nested_ids: list[str] = []
            returned_node = False
            for nid in ordered_ids:
                node = node_map[nid]
                key = _node_ref(cap, node)
                nested_id = node.metadata.get("capsule_id") if node.kind == "capsule" else None
                if isinstance(nested_id, str):
                    nested_ids.append(nested_id)
                cost = _node_text_tokens(node)
                if key in selected_node_keys or cost <= remaining_budget:
                    returned_node = True
                    if isinstance(nested_id, str) and depth < max_depth:
                        nested_to_expand.append(self._store.get_capsule(nested_id))
                    if key in selected_node_keys:
                        continue
                    selected_nodes.append(node)
                    selected_node_keys.add(key)
                    remaining_budget -= cost
                    for edge in edge_by_node.get(nid, ()):
                        if edge.id not in selected_edge_ids:
                            ecost = _edge_text_tokens(edge)
                            if ecost <= remaining_budget:
                                selected_edge_ids.add(edge.id)
                                selected_edges.append(edge)
                                remaining_budget -= ecost
                elif node.id in system_caveat_ids or node.id in exported_set:
                    omitted_node_ids.append(_node_ref(cap, node))

            if depth > 1 and ordered_ids and not returned_node:
                visited_capsules.remove(cap.id)
                frontier[cap.id] = "Token budget"
                return
            depth_reached = max(depth_reached, depth)

            scheduled = {item.id for item in nested_to_expand}
            for nested_id in nested_ids:
                if nested_id not in scheduled:
                    reason = "Depth limit" if depth >= max_depth else "Token budget"
                    frontier.setdefault(nested_id, reason)

            for nested_cap in nested_to_expand:
                if remaining_budget > 0:
                    _expand_recursive(nested_cap, depth + 1)
                else:
                    frontier.setdefault(nested_cap.id, "Token budget")

        _expand_recursive(root_capsule, depth=1)
        unexpanded = [cid for cid in frontier if cid not in visited_capsules]
        for cid in unexpanded:
            warnings.append(
                f"{frontier[cid]} stopped before nested capsule '{cid}'; "
                f"call inspect(capsule_id='{cid}') to continue"
            )

        if not selected_nodes and preview_node:
            node, version = preview_node
            ref = NodeRef(canvas_id=node.canvas_id, version=version, node_id=node.id).to_uri()
            pointer = f"Call inspect(node_ref='{ref}') for the full node."
            preview = _node_preview(node, pointer, remaining_budget)
            if preview is not None:
                selected_nodes.append(preview)
                remaining_budget -= _node_text_tokens(preview)
            else:
                warnings.append(f"Token budget too small for a node preview. {pointer}")

        if omitted_node_ids:
            warnings.append(
                f"Token budget ({token_budget}) omitted "
                f"{len(omitted_node_ids)} node(s) during expansion"
            )

        estimated_used = max(0, token_budget - remaining_budget)
        result = ExpandResult(
            capsule_id=root_capsule.id,
            source_canvas_id=root_capsule.source_canvas_id,
            source_version=root_capsule.source_version,
            depth_reached=depth_reached,
            token_budget=token_budget,
            estimated_tokens=estimated_used,
            nodes=selected_nodes,
            edges=selected_edges,
            omitted_node_ids=omitted_node_ids,
            visited_capsules=visited_capsules,
            unexpanded_nested_capsule_ids=unexpanded,
            warnings=warnings,
        )
        self._store.append_event(
            EventRecord(
                run_id=run_id,
                event_type="capsule.expanded",
                actor_id=actor_id,
                canvas_id=via_canvas_id or root_capsule.source_canvas_id,
                payload={
                    "capsule_id": root_capsule.id,
                    "query": query,
                    "depth_reached": depth_reached,
                    "returned_nodes": len(selected_nodes),
                    "omitted_nodes": len(omitted_node_ids),
                    "visited_capsules": visited_capsules,
                    "unexpanded_nested_capsule_ids": unexpanded,
                },
                token_out=estimated_used,
            )
        )
        return result

    # ------------------------------------------------------------------
    # Internal Helpers: Contract Validation, Linting, Indexing, DAG Check
    # ------------------------------------------------------------------

    def _validate_packable_graph_health(self, canvas_id: str) -> None:
        """Reject packing on self-loops, duplicate edges, or DAG cycles."""
        active_edges = [
            e for e in self._store.list_working_edges(canvas_id) if e.status == "active"
        ]
        seen_keys: set[tuple[str, str, str]] = set()
        dag = nx.DiGraph()
        for edge in active_edges:
            src = NodeRef.parse(edge.src_ref)
            dst = NodeRef.parse(edge.dst_ref)
            if src.to_uri() == dst.to_uri():
                raise ContractValidationError(
                    f"Cannot pack canvas '{canvas_id}': active self-loop edge "
                    f"'{edge.id}' ({edge.relation}) on '{src.node_id}'. Fix or archive it first.",
                    details={"canvas_id": canvas_id, "edge_id": edge.id, "node_id": src.node_id},
                )
            key = (edge.src_ref, edge.dst_ref, str(edge.relation))
            if key in seen_keys:
                raise ContractValidationError(
                    f"Cannot pack canvas '{canvas_id}': duplicate active edge "
                    f"'{edge.relation}' from '{edge.src_ref}' to '{edge.dst_ref}'.",
                    details={"canvas_id": canvas_id, "edge_id": edge.id},
                )
            seen_keys.add(key)
            if str(edge.relation) in _DAG_EDGE_RELATIONS:
                dag.add_edge(edge.src_ref, edge.dst_ref)

        if dag.number_of_edges() > 0 and not nx.is_directed_acyclic_graph(dag):
            cycle = nx.find_cycle(dag, orientation="original")
            cycle_ids = [u.split(":")[-1] for u, _, _ in cycle] + [cycle[0][0].split(":")[-1]]
            raise ContractValidationError(
                f"Cannot pack canvas '{canvas_id}': dependency cycle detected "
                f"({' -> '.join(cycle_ids)}). Break the cycle before packing.",
                details={"canvas_id": canvas_id, "cycle": cycle_ids},
            )

    def _merge_inferred_dependencies(
        self,
        snapshot: CanvasSnapshot,
        contract: CapsuleContract,
    ) -> CapsuleContract:
        """Auto-record active imported Capsules from snapshot into contract.dependencies."""
        deps = list(contract.dependencies)
        seen_ids = {d.capsule_id for d in deps}
        for node in snapshot.nodes:
            if node.status != "active" or node.kind != "capsule":
                continue
            nested_id = node.metadata.get("capsule_id")
            if not isinstance(nested_id, str) or nested_id in seen_ids:
                continue
            try:
                nested_cap = self._store.get_capsule(nested_id)
            except Exception:
                continue
            deps.append(
                CapsuleDependency(
                    capsule_id=nested_cap.id,
                    source_canvas_id=nested_cap.source_canvas_id,
                    source_version=nested_cap.source_version,
                    reason=f"Imported in snapshot node '{node.id}'",
                )
            )
            seen_ids.add(nested_cap.id)
        if len(deps) == len(contract.dependencies):
            return contract
        return contract.model_copy(update={"dependencies": deps})

    @staticmethod
    def _validate_contract_refs(contract: CapsuleContract, valid_node_ids: set[str]) -> None:
        missing: list[str] = []
        for nid in contract.exported_node_ids:
            if nid not in valid_node_ids:
                missing.append(nid)
        for claim in contract.key_claims:
            for nid in claim.evidence_node_ids:
                if nid not in valid_node_ids:
                    missing.append(nid)
        for caveat in contract.caveats_and_assumptions:
            for nid in caveat.source_node_ids:
                if nid not in valid_node_ids:
                    missing.append(nid)
        for assumption in contract.assumptions:
            for nid in assumption.source_node_ids:
                if nid not in valid_node_ids:
                    missing.append(nid)
        for constraint in contract.constraints:
            for nid in constraint.source_node_ids:
                if nid not in valid_node_ids:
                    missing.append(nid)
        if missing:
            unique_missing = sorted(set(missing))
            raise ContractValidationError(
                f"CapsuleContract references non-existent node IDs: {', '.join(unique_missing)}",
                details={"missing_node_ids": unique_missing},
            )

    @staticmethod
    def _lint_contract(
        snapshot: CanvasSnapshot,
        contract: CapsuleContract,
    ) -> tuple[list[LintWarning], list[str]]:
        warnings: list[LintWarning] = []
        system_caveat_refs: set[str] = set()

        cited_in_claims = {nid for claim in contract.key_claims for nid in claim.evidence_node_ids}
        cited_in_caveats = {
            nid for cav in contract.caveats_and_assumptions for nid in cav.source_node_ids
        }
        exported = set(contract.exported_node_ids)
        covered_nodes = cited_in_claims | cited_in_caveats | exported

        # 1. Check claims without evidence grounding.
        for idx, claim in enumerate(contract.key_claims):
            if not claim.evidence_node_ids:
                warnings.append(
                    LintWarning(
                        code="UNSUPPORTED_CLAIM",
                        severity="warning",
                        message=(
                            f"Claim #{idx + 1} ('{claim.statement[:60]}') has no evidence_node_ids"
                        ),
                    )
                )

        # 2. Check unreported contradictions, qualifiers, and exported superseded nodes.
        for edge in snapshot.edges:
            if edge.status != "active":
                continue
            src = NodeRef.parse(edge.src_ref)
            dst = NodeRef.parse(edge.dst_ref)
            if src.canvas_id != snapshot.canvas_id or dst.canvas_id != snapshot.canvas_id:
                continue

            if edge.relation == "contradicts":
                if src.node_id not in cited_in_caveats and dst.node_id not in cited_in_caveats:
                    system_caveat_refs.add(edge.src_ref)
                    system_caveat_refs.add(edge.dst_ref)
                    warnings.append(
                        LintWarning(
                            code="UNREPORTED_CONTRADICTION",
                            severity="warning",
                            message=(
                                f"Active contradiction ({src.node_id} -> {dst.node_id}) "
                                "is not disclosed in caveats_and_assumptions"
                            ),
                            node_ids=[src.node_id, dst.node_id],
                        )
                    )
            elif edge.relation == "qualifies":
                if src.node_id not in cited_in_caveats:
                    system_caveat_refs.add(edge.src_ref)
                    warnings.append(
                        LintWarning(
                            code="UNREPORTED_QUALIFIER",
                            severity="warning",
                            message=(
                                f"Qualifying caveat node '{src.node_id}' (limits '{dst.node_id}') "
                                "is not disclosed in caveats_and_assumptions"
                            ),
                            node_ids=[src.node_id, dst.node_id],
                        )
                    )
            elif edge.relation == "supersedes":
                disclosed_in_prose = cited_in_claims | cited_in_caveats
                if dst.node_id in covered_nodes and src.node_id not in disclosed_in_prose:
                    system_caveat_refs.add(edge.src_ref)
                    warnings.append(
                        LintWarning(
                            code="SUPERSEDED_NODE_EXPORTED",
                            severity="warning",
                            message=(
                                f"Node '{dst.node_id}' was superseded by '{src.node_id}' "
                                "without explicit replacement disclosure in claims or caveats"
                            ),
                            node_ids=[dst.node_id, src.node_id],
                        )
                    )

        return warnings, sorted(system_caveat_refs)

    def _propagate_nested_caveats(
        self,
        snapshot: CanvasSnapshot,
        local_caveat_refs: list[str],
    ) -> list[str]:
        """Propagate undisclosed system caveats transitively from imported child capsules."""
        combined = set(local_caveat_refs)
        for node in snapshot.nodes:
            if node.status == "archived" or node.kind != "capsule":
                continue
            nested_id = node.metadata.get("capsule_id")
            if not isinstance(nested_id, str):
                continue
            nested_cap = self._store.get_capsule(nested_id)
            combined.update(nested_cap.system_caveat_refs)
        return sorted(combined)

    def _build_detail_index(self, snapshot: CanvasSnapshot) -> dict[str, list[str]]:
        active = [n for n in snapshot.nodes if n.status != "archived"]
        inverted: dict[str, list[str]] = defaultdict(list)
        for node in active:
            terms = extract_terms(f"{node.title} {node.content} {node.source_ref or ''}")
            for term in terms:
                if node.id not in inverted[term]:
                    inverted[term].append(node.id)
            if node.kind == "capsule":
                nested_id = node.metadata.get("capsule_id")
                if isinstance(nested_id, str):
                    nested_cap = self._store.get_capsule(nested_id)
                    for term in nested_cap.detail_index:
                        if node.id not in inverted[term]:
                            inverted[term].append(node.id)
        # Filter high-document-frequency boilerplate terms on larger snapshots to keep hints sharp.
        n_docs = len(active)
        if n_docs >= 8:
            max_df = max(3, int(n_docs * 0.4))
            inverted = {k: v for k, v in inverted.items() if len(v) <= max_df}
        return dict(sorted(inverted.items()))

    def _reject_containment_cycle(self, target_canvas_id: str, capsule: Capsule) -> None:
        source_canvas_id = capsule.source_canvas_id
        if target_canvas_id == source_canvas_id:
            raise ContainmentCycleError([target_canvas_id, source_canvas_id])

        graph = nx.DiGraph()
        for container, contained in self._store.list_containment_pairs():
            graph.add_edge(container, contained)

        # Also incorporate nested capsules stored inside the capsule's frozen snapshot.
        self._add_snapshot_containment_edges(graph, capsule, visited=set())

        if graph.has_node(source_canvas_id) and graph.has_node(target_canvas_id):
            if nx.has_path(graph, source_canvas_id, target_canvas_id):
                path = nx.shortest_path(graph, source_canvas_id, target_canvas_id)
                raise ContainmentCycleError([target_canvas_id, *path])

    def _add_snapshot_containment_edges(
        self,
        graph: nx.DiGraph,
        capsule: Capsule,
        visited: set[str],
    ) -> None:
        if capsule.id in visited:
            return
        visited.add(capsule.id)
        snap = self._store.get_snapshot(capsule.source_canvas_id, capsule.source_version)
        for node in snap.nodes:
            if node.kind != "capsule":
                continue
            nested_id = node.metadata.get("capsule_id")
            if not isinstance(nested_id, str):
                continue
            nested_cap = self._store.get_capsule(nested_id)
            graph.add_edge(capsule.source_canvas_id, nested_cap.source_canvas_id)
            self._add_snapshot_containment_edges(graph, nested_cap, visited)

    def trace_impact(
        self,
        source_canvas_id: str,
        *,
        include_source: bool = False,
        only_stale_against_version: int | None = None,
    ) -> list[str]:
        """Return exact downstream canvas IDs affected by a change in source_canvas_id.

        Uses the active `capsule_imports` DAG (plus any nested snapshot containment) to
        compute the minimal downstream revision scope in deterministic topological order
        (direct importers before their downstream consumers; diamond nodes appear once).
        """
        dep_graph = nx.DiGraph()
        versions_by_pair: dict[tuple[str, str], set[int]] = defaultdict(set)
        for container, contained, version in self._store.list_import_edges():
            dep_graph.add_edge(contained, container)
            versions_by_pair[(container, contained)].add(version)

        direct_dependents: set[str] = set()
        for (container, contained), versions in versions_by_pair.items():
            if contained != source_canvas_id:
                continue
            if only_stale_against_version is not None:
                if only_stale_against_version in versions:
                    continue
            direct_dependents.add(container)

        affected: set[str] = set(direct_dependents)
        for dep in direct_dependents:
            if dep_graph.has_node(dep):
                affected.update(nx.descendants(dep_graph, dep))
        affected.discard(source_canvas_id)

        ordered = (
            list(nx.lexicographical_topological_sort(dep_graph.subgraph(affected)))
            if affected
            else []
        )
        if include_source:
            return [source_canvas_id, *ordered]
        return ordered


_REVERSE_IMPACT_RELATIONS = frozenset({"depends_on", "implements", "references", "cites"})


def trace_canvas_node_impact(
    nodes: list[Node],
    edges: list[Edge],
    canvas_id: str,
    node_id: str | None,
) -> tuple[list[str], list[str], int, float]:
    """Compute intra-canvas downstream impact following semantic edge direction.

    - Dependency/implementation/reference edges (`A --depends_on/implements/references/cites--> B`):
      changing `B` propagates upstream to `A` (reverse traversal `dst -> src`).
    - Epistemic modifier edges (`A --supports/qualifies/contradicts/supersedes--> B`):
      changing `A` propagates forward to `B` (`src -> dst`).
    """
    valid_ids = {n.id for n in nodes if n.status != "archived"}
    affected_nodes: list[str] = []
    affected_edges: list[str] = []

    if node_id and node_id in valid_ids:
        adjacency: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for edge in edges:
            if edge.status != "active":
                continue
            src = NodeRef.parse(edge.src_ref)
            dst = NodeRef.parse(edge.dst_ref)
            if src.canvas_id != canvas_id or dst.canvas_id != canvas_id:
                continue
            if src.node_id not in valid_ids or dst.node_id not in valid_ids:
                continue
            if str(edge.relation) in _REVERSE_IMPACT_RELATIONS:
                adjacency[dst.node_id].append((src.node_id, edge.id))
            else:
                adjacency[src.node_id].append((dst.node_id, edge.id))

        visited: set[str] = {node_id}
        edge_seen: set[str] = set()
        queue: deque[str] = deque([node_id])
        while queue:
            current = queue.popleft()
            for neighbor_id, edge_id in adjacency.get(current, ()):
                if edge_id not in edge_seen:
                    edge_seen.add(edge_id)
                    affected_edges.append(edge_id)
                if neighbor_id not in visited:
                    visited.add(neighbor_id)
                    affected_nodes.append(neighbor_id)
                    queue.append(neighbor_id)

    total_nodes = len(valid_ids)
    source_count = 1 if (node_id and node_id in valid_ids) else 0
    dormant = max(0, total_nodes - source_count - len(affected_nodes))
    dormant_ratio = round(dormant / total_nodes, 4) if total_nodes > 0 else 0.0
    return affected_nodes, affected_edges, total_nodes, dormant_ratio
