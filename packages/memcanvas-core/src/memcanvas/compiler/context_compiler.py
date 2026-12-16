"""Structure-aware, auditable Context Compiler with stratified budgets, caching, and routing."""

from __future__ import annotations

import threading
from collections import OrderedDict, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from math import hypot
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from memcanvas.domain.models import (
    BudgetBucketUsage,
    CompilationReport,
    CompiledContext,
    CompositionFinding,
    Edge,
    EventRecord,
    ExpansionHint,
    Node,
    NodeCompileDecision,
    NodeKind,
    NodeRef,
    RoutedCanvasScore,
)
from memcanvas.engine.compaction import analyze_canvas_compaction
from memcanvas.engine.composition import estimate_tokens, extract_terms
from memcanvas.engine.composition_validator import CompositionValidator
from memcanvas.engine.scope import ScopeManager
from memcanvas.storage.sqlite_store import SQLiteStore

if TYPE_CHECKING:
    from memcanvas.engine.embeddings import TextEmbedder

BucketName = Literal[
    "header_and_conflicts",
    "pinned",
    "caveats_and_conflicts",
    "decisions_and_modules",
    "capsules",
    "evidence_and_artifacts",
    "relations_and_hints",
]

_KIND_PRIORITY: dict[NodeKind, float] = {
    "question": 1.0,
    "module": 0.92,
    "decision": 0.90,
    "capsule": 0.85,
    "artifact": 0.80,
    "claim": 0.75,
    "reference": 0.70,
    "evidence": 0.65,
}

_CONFLICT_COMPOSITION_CODES = frozenset(
    {"DIAMOND_VERSION_SKEW", "CONSTRAINT_KEY_CONFLICT", "UNSATISFIED_ASSUMPTION"}
)


@dataclass(frozen=True)
class CompilerConfig:
    alpha_relevance: float = 0.45
    beta_dependency: float = 0.25
    gamma_priority: float = 0.20
    delta_cost: float = 0.10
    enable_edges: bool = True
    enable_expansion_hints: bool = True
    enable_composition_conflicts: bool = True
    enable_semantic: bool = True
    semantic_weight: float = 0.5
    semantic_hint_threshold: float = 0.45
    small_graph_direct_threshold: int = 12
    pinned_budget_ratio: float = 0.35
    caveat_floor_ratio: float = 0.25
    decision_floor_ratio: float = 0.25
    capsule_floor_ratio: float = 0.15


def try_load_local_embedder(
    cache_dir: Path | None = None, *, local_files_only: bool = True
) -> TextEmbedder | None:
    """Load the optional embedder on request, using cached model files by default."""
    try:
        from memcanvas.engine.embeddings import FastEmbedder

        return FastEmbedder(cache_dir=cache_dir, local_files_only=local_files_only)
    except Exception:
        return None


class _EmbeddingError(Exception):
    """The optional embedder could not score this frame."""


def _embed(
    embedder: TextEmbedder, texts: Sequence[str], *, query: bool = False
) -> list[tuple[float, ...]]:
    if not texts:
        return []
    try:
        vectors = embedder.embed(texts, query=query)
        if len(vectors) != len(texts):
            raise ValueError("Unexpected number of embedding vectors")
        return vectors
    except Exception as exc:
        raise _EmbeddingError from exc


def _similarities(
    query: tuple[float, ...], vectors: Sequence[tuple[float, ...]]
) -> list[float]:
    norm = hypot(*query)
    unit_query = tuple(x / norm for x in query) if norm else query
    scores = []
    for vector in vectors:
        if len(vector) != len(query):
            raise _EmbeddingError("Inconsistent embedding dimensions")
        vector_norm = hypot(*vector)
        dot = (
            sum(x * (y / vector_norm) for x, y in zip(unit_query, vector, strict=True))
            if vector_norm
            else 0.0
        )
        scores.append(min(1.0, max(0.0, dot)))
    return scores


class ContextCompiler:
    """Compiles auditable, budgeted working context from Canvases, Capsules, and Hints."""

    def __init__(
        self,
        store: SQLiteStore,
        scope: ScopeManager,
        config: CompilerConfig | None = None,
        embedder: TextEmbedder | None = None,
        *,
        max_cache_entries: int = 64,
    ) -> None:
        self._store = store
        self._scope = scope
        self.config = config or CompilerConfig()
        self._embedder = embedder
        self._validator = CompositionValidator(store)
        self._cache_lock = threading.RLock()
        self._cache: OrderedDict[tuple[Any, ...], CompiledContext] = OrderedDict()
        self._max_cache_entries = max(1, max_cache_entries)

    def clear_cache(self) -> None:
        with self._cache_lock:
            self._cache.clear()

    def _mounted_capsule_signature(
        self,
        canvas_id: str,
    ) -> tuple[tuple[str, str, int], ...]:
        latest_by_canvas: dict[str, int] = {}
        for cap in self._store.list_capsules():
            prev = latest_by_canvas.get(cap.source_canvas_id, 0)
            if cap.source_version > prev:
                latest_by_canvas[cap.source_canvas_id] = cap.source_version

        sig: list[tuple[str, str, int]] = []
        for imp in self._store.list_canvas_imports(canvas_id):
            try:
                cap = self._store.get_capsule(imp.capsule_id)
                latest_v = latest_by_canvas.get(cap.source_canvas_id, cap.source_version)
                sig.append((imp.target_node_id, cap.id, latest_v))
            except Exception:
                sig.append((imp.target_node_id, imp.capsule_id, 0))
        return tuple(sorted(sig))

    def compile(
        self,
        actor_id: str,
        canvas_id: str,
        *,
        query: str = "",
        token_budget: int = 2000,
        config: CompilerConfig | None = None,
        run_id: str | None = None,
        exclude_capsule_ids: set[str] | None = None,
        frontier_capsule_ids: Sequence[str] = (),
        focused_node_ids: Sequence[str] = (),
        pinned_node_ids: Sequence[str] = (),
        embedder: TextEmbedder | None = None,
        include_proposed: bool = False,
        use_cache: bool = True,
    ) -> CompiledContext:
        self._scope.require(actor_id, canvas_id, "read")
        if token_budget < 0:
            raise ValueError("token_budget must be non-negative")
        cfg = config or self.config
        canvas = self._store.get_canvas(canvas_id)

        view_pinned = {
            v.node_id for v in self._store.list_view_states(canvas_id) if v.pinned_to_context
        }
        pinned_set = set(pinned_node_ids) | view_pinned
        focused_set = set(focused_node_ids)
        selected_embedder = embedder if embedder is not None else self._embedder

        cache_key = (
            canvas_id,
            canvas.working_rev,
            include_proposed,
            tuple(sorted(pinned_set)),
            tuple(sorted(focused_set)),
            tuple(sorted(exclude_capsule_ids or ())),
            tuple(sorted(frontier_capsule_ids)),
            self._mounted_capsule_signature(canvas_id),
            query,
            token_budget,
            cfg,
            id(selected_embedder) if (cfg.enable_semantic and selected_embedder) else None,
        )
        if use_cache:
            with self._cache_lock:
                cached = self._cache.get(cache_key)
                if cached is not None:
                    self._cache.move_to_end(cache_key)
                    cached_report = (
                        cached.report.model_copy(update={"cache_hit": True})
                        if cached.report is not None
                        else CompilationReport(cache_hit=True)
                    )
                    return cached.model_copy(update={"report": cached_report})

        all_working_nodes = self._store.list_working_nodes(canvas_id)
        if include_proposed:
            nodes = [n for n in all_working_nodes if n.status != "archived"]
        else:
            nodes = [n for n in all_working_nodes if n.status == "active"]

        edges = (
            [e for e in self._store.list_working_edges(canvas_id) if e.status == "active"]
            if cfg.enable_edges
            else []
        )

        # Cross-capsule L1/L2 composition findings (deterministic, zero-LLM).
        composition_findings = (
            self._validator.validate_canvas(canvas_id) if cfg.enable_composition_conflicts else []
        )
        conflict_findings = [
            f for f in composition_findings if f.code in _CONFLICT_COMPOSITION_CODES
        ]

        # Identify high-signal caveat/conflict nodes so stratified floors protect them.
        caveat_node_ids: set[str] = set()
        for edge in edges:
            src = NodeRef.parse(edge.src_ref)
            dst = NodeRef.parse(edge.dst_ref)
            if edge.relation == "contradicts":
                if src.canvas_id == canvas_id:
                    caveat_node_ids.add(src.node_id)
                if dst.canvas_id == canvas_id:
                    caveat_node_ids.add(dst.node_id)
            elif edge.relation in ("qualifies", "supersedes"):
                if src.canvas_id == canvas_id:
                    caveat_node_ids.add(src.node_id)
        for finding in conflict_findings:
            caveat_node_ids.update(finding.node_ids)
        for node in nodes:
            if node.kind == "capsule":
                cap_id = node.metadata.get("capsule_id")
                if isinstance(cap_id, str):
                    try:
                        cap = self._store.get_capsule(cap_id)
                        if cap.system_caveat_refs:
                            caveat_node_ids.add(node.id)
                    except Exception:
                        pass

        neighbor_set: set[str] = set()
        if focused_set and edges:
            for edge in edges:
                src = NodeRef.parse(edge.src_ref)
                dst = NodeRef.parse(edge.dst_ref)
                if src.canvas_id == canvas_id and dst.canvas_id == canvas_id:
                    if src.node_id in focused_set:
                        neighbor_set.add(dst.node_id)
                    if dst.node_id in focused_set:
                        neighbor_set.add(src.node_id)
            neighbor_set -= focused_set

        # Build query terms from explicit query plus open question / blocked / focused nodes.
        focus_texts = [query]
        for n in nodes:
            if n.kind == "question" or n.progress == "blocked" or n.id in focused_set:
                focus_texts.append(f"{n.title} {n.content}")
        query_terms = set(extract_terms(" ".join(focus_texts)))

        # Compute degree/dependency centrality.
        degree: dict[str, int] = defaultdict(int)
        for edge in edges:
            src = NodeRef.parse(edge.src_ref)
            dst = NodeRef.parse(edge.dst_ref)
            if src.canvas_id == canvas_id:
                degree[src.node_id] += 2 if edge.relation in ("contradicts", "qualifies") else 1
            if dst.canvas_id == canvas_id:
                degree[dst.node_id] += 2 if edge.relation in ("contradicts", "qualifies") else 1
        max_degree = max(degree.values(), default=1)

        node_texts = [
            " ".join(
                [
                    node.title,
                    node.content,
                    node.source_ref or "",
                    *(f"{att.title} {att.uri}" for att in node.attachments),
                ]
            ).strip()
            for node in nodes
        ]
        semantic_scores: dict[str, float] = {}
        hints: list[ExpansionHint] | None = None
        if cfg.enable_semantic and selected_embedder is not None and query.strip():
            try:
                query_vector = _embed(selected_embedder, [query], query=True)[0]
                scores = _similarities(query_vector, _embed(selected_embedder, node_texts))
                if cfg.enable_expansion_hints:
                    hints = self._compute_expansion_hints(
                        canvas_id,
                        query_terms,
                        embedder=selected_embedder,
                        query_vector=query_vector,
                        semantic_threshold=cfg.semantic_hint_threshold,
                        exclude_capsule_ids=exclude_capsule_ids,
                        frontier_capsule_ids=frontier_capsule_ids,
                    )
                semantic_scores = {
                    node.id: score for node, score in zip(nodes, scores, strict=True)
                }
            except _EmbeddingError:
                pass
        if hints is None:
            hints = (
                self._compute_expansion_hints(
                    canvas_id,
                    query_terms,
                    exclude_capsule_ids=exclude_capsule_ids,
                    frontier_capsule_ids=frontier_capsule_ids,
                )
                if cfg.enable_expansion_hints
                else []
            )

        # Score nodes with normalized interpretable formula and assign primary stratum bucket.
        node_blocks = {node.id: self._render_node(node) for node in nodes}
        node_costs = {node_id: estimate_tokens(block) for node_id, block in node_blocks.items()}
        max_cost = max(node_costs.values(), default=1)

        node_scores: dict[str, float] = {}
        node_buckets: dict[str, BucketName] = {}
        scored_items: list[tuple[int, float, Node]] = []
        for node, node_text in zip(nodes, node_texts, strict=True):
            node_terms = set(extract_terms(node_text))
            lex_rel = len(query_terms & node_terms) / max(1, len(query_terms))
            rel = lex_rel
            if node.id in semantic_scores:
                sem_rel = semantic_scores[node.id]
                blended = cfg.semantic_weight * sem_rel + (1.0 - cfg.semantic_weight) * lex_rel
                rel = max(lex_rel, blended)
            dep = degree.get(node.id, 0) / max(1, max_degree)
            prio = _KIND_PRIORITY.get(node.kind, 0.5)
            cost_norm = node_costs[node.id] / max(1, max_cost)
            focus_boost = (
                0.35
                if node.id in focused_set
                else (0.18 if node.id in neighbor_set else 0.0)
            )
            is_pinned = 1 if node.id in pinned_set else 0
            score = round(
                cfg.alpha_relevance * rel
                + cfg.beta_dependency * dep
                + cfg.gamma_priority * prio
                - cfg.delta_cost * cost_norm
                + focus_boost
                + (0.50 if is_pinned else 0.0),
                4,
            )
            node_scores[node.id] = score
            if is_pinned:
                bucket: BucketName = "pinned"
            elif node.id in caveat_node_ids:
                bucket = "caveats_and_conflicts"
            elif node.kind in ("decision", "question", "module"):
                bucket = "decisions_and_modules"
            elif node.kind == "capsule":
                bucket = "capsules"
            else:
                bucket = "evidence_and_artifacts"
            node_buckets[node.id] = bucket
            scored_items.append((is_pinned, score, node))
        scored_items.sort(key=lambda item: (-item[0], -item[1], item[2].id))

        # Assemble output strictly within token_budget.
        sections: list[str] = []
        warnings: list[str] = []
        header = (
            f"# Canvas: {canvas.title} ({canvas.id} @rev={canvas.working_rev}, "
            f"latest_snapshot=v{canvas.latest_version})"
        )
        header_cost = estimate_tokens(header)
        if header_cost <= token_budget:
            sections.append(header)

        def section(title: str, lines: Sequence[str]) -> str:
            return title + "\n" + "\n".join(lines) if lines else ""

        def fits(*blocks: str, reserve: int = 0) -> bool:
            text = "\n\n".join(part for part in [*sections, *blocks] if part)
            return estimate_tokens(text) + reserve <= token_budget

        in_scope = [f"{n.title} [{n.id}]" for n in nodes if n.progress == "building"]
        out_of_scope = [f"{n.title} [{n.id}]" for n in nodes if n.progress == "planned"]
        ext_points = [
            (
                f"{n.title} [{n.id}] ({n.metadata['extension_point'].strip()})"
                if isinstance(n.metadata.get("extension_point"), str)
                and n.metadata["extension_point"].strip()
                else f"{n.title} [{n.id}]"
            )
            for n in nodes
            if bool(n.metadata.get("extension_point"))
        ]
        scope_lines: list[str] = []
        if in_scope:
            scope_lines.append("IN_SCOPE (building): " + ", ".join(in_scope[:8]))
        if out_of_scope:
            scope_lines.append(
                "OUT_OF_SCOPE (planned — do not modify unless asked): "
                + ", ".join(out_of_scope[:8])
            )
        if ext_points:
            scope_lines.append("EXTENSION_POINTS (preferred hooks): " + ", ".join(ext_points[:6]))
        scope_block = section("## Scope Mask", scope_lines)
        if scope_block and fits(scope_block):
            sections.append(scope_block)

        # Bucket 0: Always surface active L1/L2 cross-capsule composition conflicts early.
        if conflict_findings:
            conflict_lines = [
                f"- [{f.tier}:{f.code}] ({f.severity}) {f.message}" for f in conflict_findings
            ]
            conflict_block = section("## Composition Conflicts", conflict_lines)
            if conflict_block and fits(conflict_block):
                sections.append(conflict_block)
            for cf in conflict_findings:
                warnings.append(f"[{cf.tier}:{cf.code}] {cf.message}")

        header_and_conflicts_tokens = estimate_tokens("\n\n".join(sections)) if sections else 0

        hint_lines = self._render_hint_lines(hints)
        full_hints = section("## Expansion Hints", hint_lines)
        rendered_block_by_id: dict[str, str] = {}
        for is_pinned, _, node in scored_items:
            block = node_blocks[node.id]
            if is_pinned:
                block = f"[PINNED] {block}"
            elif node.id in focused_set:
                block = f"[FOCUSED] {block}"
            rendered_block_by_id[node.id] = block

        nodes_header = "## Nodes"
        all_ordered_blocks = [rendered_block_by_id[node.id] for _, _, node in scored_items]
        direct = (
            len(nodes) <= cfg.small_graph_direct_threshold
            and header_cost <= token_budget
            and fits(section(nodes_header, all_ordered_blocks), full_hints)
        )
        reserved_hint_budget = min(
            estimate_tokens(full_hints),
            max(0, (token_budget - header_and_conflicts_tokens) // 3),
        )
        node_pool = max(0, token_budget - header_and_conflicts_tokens - reserved_hint_budget)
        pinned_floor = int(node_pool * cfg.pinned_budget_ratio)
        caveat_floor = int(node_pool * cfg.caveat_floor_ratio)
        decision_floor = int(node_pool * cfg.decision_floor_ratio)
        capsule_floor = int(node_pool * cfg.capsule_floor_ratio)

        included_node_ids: set[str] = set()
        inclusion_reason: dict[str, str] = {}
        rendered_nodes: list[str] = []

        def _try_admit(node: Node, reason: str, *, bypass_hint_reserve: bool = False) -> bool:
            block = rendered_block_by_id[node.id]
            candidate = section(nodes_header, [*rendered_nodes, block])
            reserve = 0 if (direct or bypass_hint_reserve) else reserved_hint_budget
            if direct or fits(candidate, reserve=reserve):
                rendered_nodes.append(block)
                included_node_ids.add(node.id)
                inclusion_reason[node.id] = reason
                return True
            return False

        if direct:
            for _, _, node in scored_items:
                _try_admit(node, "direct_small_graph")
        else:
            # Phase A: Protected stratified floors (pinned, caveats, decisions/modules, capsules).
            strata_passes: list[tuple[BucketName, int, str, bool]] = [
                ("pinned", pinned_floor, "pinned_floor_protected", True),
                ("caveats_and_conflicts", caveat_floor, "caveat_floor_protected", False),
                ("decisions_and_modules", decision_floor, "decision_floor_protected", False),
                ("capsules", capsule_floor, "capsule_floor_protected", False),
            ]
            for bucket_name, floor_cap, reason_code, allow_pin_bypass in strata_passes:
                bucket_used = 0
                candidates = [
                    node for _, _, node in scored_items if node_buckets[node.id] == bucket_name
                ]
                for node in candidates:
                    if node.id in included_node_ids:
                        continue
                    cost = node_costs[node.id]
                    within_floor = bucket_used == 0 or (bucket_used + cost <= floor_cap)
                    pin_bypass = allow_pin_bypass and cost <= max(1, token_budget // 2)
                    if not within_floor and not pin_bypass:
                        continue
                    if _try_admit(node, reason_code, bypass_hint_reserve=pin_bypass):
                        bucket_used += cost

            # Phase B: Greedy spillover fill across all remaining nodes by global score.
            for _, _, node in scored_items:
                if node.id in included_node_ids:
                    continue
                _try_admit(node, "score_ranked_fill")

        # Re-order included nodes cleanly for readable prompt presentation.
        ordered_included = sorted(
            [node for _, _, node in scored_items if node.id in included_node_ids],
            key=lambda n: (
                0 if n.id in pinned_set else 1,
                0 if n.id in caveat_node_ids else 1,
                -node_scores[n.id],
                n.id,
            ),
        )
        included_refs = [
            NodeRef(canvas_id=canvas_id, node_id=n.id).to_uri() for n in ordered_included
        ]
        omitted_nodes = [node for _, _, node in scored_items if node.id not in included_node_ids]
        omitted_refs = [
            NodeRef(canvas_id=canvas_id, node_id=n.id).to_uri() for n in omitted_nodes
        ]
        if ordered_included:
            sections.append(
                section(nodes_header, [rendered_block_by_id[n.id] for n in ordered_included])
            )

        # Bucket 5: Append relations connecting included nodes and expansion hints.
        rel_and_hint_tokens = 0
        rel_and_hint_items = 0
        if cfg.enable_edges and edges:
            included_edge_lines: list[str] = []
            uncovered_deps: set[str] = set()
            relations_header = "## Relations"
            hint_tail = full_hints if direct else ""
            edge_reserve = 0 if direct else reserved_hint_budget
            for edge in edges:
                src = NodeRef.parse(edge.src_ref)
                dst = NodeRef.parse(edge.dst_ref)
                src_in = src.canvas_id == canvas_id and src.node_id in included_node_ids
                dst_in = dst.canvas_id == canvas_id and dst.node_id in included_node_ids
                if src_in and not dst_in:
                    uncovered_deps.add(edge.dst_ref)
                if dst_in and not src_in and edge.relation in ("contradicts", "qualifies"):
                    uncovered_deps.add(edge.src_ref)
                if src_in or dst_in:
                    line = self._render_edge(edge)
                    candidate = section(relations_header, [*included_edge_lines, line])
                    if fits(candidate, hint_tail, reserve=edge_reserve):
                        included_edge_lines.append(line)
            if included_edge_lines:
                rel_block = section(relations_header, included_edge_lines)
                sections.append(rel_block)
                rel_and_hint_tokens += estimate_tokens(rel_block)
                rel_and_hint_items += len(included_edge_lines)
            if uncovered_deps:
                warnings.append(
                    "Uncovered dependency/caveat endpoints outside budget: "
                    + ", ".join(sorted(uncovered_deps))
                )

        if hint_lines:
            rendered_hints: list[str] = []
            hint_header = "## Expansion Hints"
            for line in hint_lines:
                if fits(section(hint_header, [*rendered_hints, line])):
                    rendered_hints.append(line)
            if rendered_hints:
                hint_block = section(hint_header, rendered_hints)
                sections.append(hint_block)
                rel_and_hint_tokens += estimate_tokens(hint_block)
                rel_and_hint_items += len(rendered_hints)
            truncated_hints = len(hint_lines) - len(rendered_hints)
            if truncated_hints > 0:
                warnings.append(f"{truncated_hints} expansion hint(s) truncated by token budget")

        if omitted_refs:
            warnings.append(
                f"Omitted {len(omitted_refs)} node(s) due to token budget ({token_budget})"
            )

        compaction = analyze_canvas_compaction(
            canvas_id,
            nodes,
            edges,
            omitted_count=len(omitted_refs),
        )
        if compaction["needs_compact"] and cfg.enable_expansion_hints:
            adv_lines = [
                f"[COMPACT SUGGESTED] Active canvas has {compaction['non_capsule_node_count']} "
                f"non-capsule nodes (threshold={compaction['threshold']}, "
                f"omitted={len(omitted_refs)}). "
                "Fold a dense cluster into a sub-canvas Capsule via `compact_subcanvas`:"
            ]
            for sug in compaction["suggestions"]:
                adv_lines.append(
                    f"- '{sug['suggested_title']}': node_ids={sug['node_ids']} ({sug['reason']})"
                )
            adv_block = "## Canvas Compaction Advisory\n" + "\n".join(adv_lines)
            if fits(adv_block):
                sections.insert(1, adv_block)
            warnings.append(
                f"Canvas density ({compaction['non_capsule_node_count']} non-capsule nodes) "
                "exceeds flat threshold; sub-canvas compaction recommended."
            )

        # Build structured CompilationReport.
        bucket_totals: dict[BucketName, int] = defaultdict(int)
        bucket_counts: dict[BucketName, int] = defaultdict(int)
        bucket_totals["header_and_conflicts"] = header_and_conflicts_tokens
        bucket_counts["header_and_conflicts"] = 1 + len(conflict_findings)
        bucket_totals["relations_and_hints"] = rel_and_hint_tokens
        bucket_counts["relations_and_hints"] = rel_and_hint_items

        node_decisions: list[NodeCompileDecision] = []
        for _, _, node in scored_items:
            b = node_buckets[node.id]
            cost = node_costs[node.id]
            is_inc = node.id in included_node_ids
            if is_inc:
                bucket_totals[b] += cost
                bucket_counts[b] += 1
            node_decisions.append(
                NodeCompileDecision(
                    node_ref=NodeRef(canvas_id=canvas_id, node_id=node.id).to_uri(),
                    node_id=node.id,
                    title=node.title,
                    kind=node.kind,
                    bucket=b,
                    tokens=cost,
                    score=node_scores[node.id],
                    decision="included" if is_inc else "omitted",
                    reason=inclusion_reason.get(node.id, "token_budget_exceeded"),
                )
            )

        floor_map: dict[BucketName, int] = {
            "header_and_conflicts": header_and_conflicts_tokens,
            "pinned": pinned_floor,
            "caveats_and_conflicts": caveat_floor,
            "decisions_and_modules": decision_floor,
            "capsules": capsule_floor,
            "evidence_and_artifacts": 0,
            "relations_and_hints": reserved_hint_budget,
        }
        buckets_summary = [
            BudgetBucketUsage(
                bucket=bname,
                tokens=bucket_totals[bname],
                item_count=bucket_counts[bname],
                floor_tokens=floor_map[bname],
            )
            for bname in (
                "header_and_conflicts",
                "pinned",
                "caveats_and_conflicts",
                "decisions_and_modules",
                "capsules",
                "evidence_and_artifacts",
                "relations_and_hints",
            )
        ]
        report = CompilationReport(
            routed_canvases=[
                RoutedCanvasScore(
                    canvas_id=canvas.id,
                    title=canvas.title,
                    score=1.0,
                    allocated_budget=token_budget,
                    reason="explicit_canvas_id",
                )
            ],
            buckets=buckets_summary,
            node_decisions=node_decisions,
            composition_findings=composition_findings,
            cache_hit=False,
        )

        text = "\n\n".join(sections)
        compiled = CompiledContext(
            canvas_id=canvas_id,
            token_budget=token_budget,
            estimated_tokens=estimate_tokens(text),
            text=text,
            included_refs=included_refs,
            omitted_refs=omitted_refs,
            expansion_hints=hints,
            warnings=warnings,
            report=report,
        )
        self._store.append_event(
            EventRecord(
                run_id=run_id,
                event_type="compiler.frame_ready",
                actor_id=actor_id,
                canvas_id=canvas_id,
                payload={
                    "token_budget": token_budget,
                    "estimated_tokens": compiled.estimated_tokens,
                    "included_count": len(included_refs),
                    "omitted_count": len(omitted_refs),
                    "hint_count": len(hints),
                    "composition_finding_count": len(composition_findings),
                },
                token_out=compiled.estimated_tokens,
            )
        )
        if use_cache:
            with self._cache_lock:
                self._cache[cache_key] = compiled
                self._cache.move_to_end(cache_key)
                while len(self._cache) > self._max_cache_entries:
                    self._cache.popitem(last=False)
        return compiled

    def route_and_compile(
        self,
        actor_id: str,
        query: str,
        *,
        token_budget: int = 2000,
        max_canvases: int = 2,
        config: CompilerConfig | None = None,
        run_id: str | None = None,
        embedder: TextEmbedder | None = None,
        include_proposed: bool = False,
    ) -> CompiledContext:
        """Route a task query across authorized workspace Canvases and compile budgeted context."""
        if token_budget < 0:
            raise ValueError("token_budget must be non-negative")
        all_canvases = self._store.list_canvases()
        accessible_ids = self._scope.accessible_canvas_ids(
            actor_id, [c.id for c in all_canvases]
        )
        if not accessible_ids:
            return CompiledContext(
                canvas_id="",
                token_budget=token_budget,
                estimated_tokens=0,
                text="",
                warnings=["No accessible canvases found in workspace."],
                report=CompilationReport(),
            )

        canvas_by_id = {c.id: c for c in all_canvases if c.id in set(accessible_ids)}
        query_terms = set(extract_terms(query))

        # Score accessible canvases using FTS5 BM25 hits + title/description + node lexical overlap.
        fts_hits_by_canvas: dict[str, float] = defaultdict(float)
        if query.strip():
            for hit_node, bm25_score in self._store.search_working_nodes(
                query, accessible_ids, limit=40
            ):
                if not include_proposed and hit_node.status != "active":
                    continue
                if hit_node.status == "archived":
                    continue
                fts_hits_by_canvas[hit_node.canvas_id] += max(0.25, min(5.0, bm25_score + 1.0))

        selected_embedder = embedder if embedder is not None else self._embedder
        cfg = config or self.config
        canvas_texts: list[str] = []
        ordered_accessible = [canvas_by_id[cid] for cid in accessible_ids if cid in canvas_by_id]
        for cvs in ordered_accessible:
            active_nodes = [
                n
                for n in self._store.list_working_nodes(cvs.id)
                if (n.status != "archived" if include_proposed else n.status == "active")
            ]
            node_blob = " ".join(f"{n.title} {n.content[:180]}" for n in active_nodes[:12])
            canvas_texts.append(f"{cvs.title} {cvs.description} {node_blob}".strip())

        sem_by_canvas: dict[str, float] = {}
        if cfg.enable_semantic and selected_embedder is not None and query.strip() and canvas_texts:
            try:
                q_vec = _embed(selected_embedder, [query], query=True)[0]
                sims = _similarities(q_vec, _embed(selected_embedder, canvas_texts))
                sem_by_canvas = {
                    cvs.id: sim for cvs, sim in zip(ordered_accessible, sims, strict=True)
                }
            except _EmbeddingError:
                pass

        ranked: list[tuple[float, str, str, str]] = []
        for cvs, blob in zip(ordered_accessible, canvas_texts, strict=True):
            blob_terms = set(extract_terms(blob))
            lex_overlap = len(query_terms & blob_terms) / max(1, len(query_terms))
            fts_score = min(1.0, fts_hits_by_canvas.get(cvs.id, 0.0) / 5.0)
            sem_score = sem_by_canvas.get(cvs.id, 0.0)
            total = round(0.45 * fts_score + 0.35 * lex_overlap + 0.20 * sem_score, 4)
            reasons: list[str] = []
            if fts_hits_by_canvas.get(cvs.id, 0.0) > 0:
                reasons.append("fts_match")
            if lex_overlap > 0:
                reasons.append(f"lex={lex_overlap:.2f}")
            if sem_score > 0:
                reasons.append(f"sem={sem_score:.2f}")
            if not reasons:
                reasons.append("fallback_accessible")
            ranked.append((total, cvs.id, cvs.title, ", ".join(reasons)))

        ranked.sort(key=lambda item: (-item[0], item[1]))
        positive = [item for item in ranked if item[0] > 0]
        if not positive:
            chosen = ranked[:1]
        elif token_budget < 1400 or max_canvases <= 1 or len(positive) == 1:
            chosen = positive[:1]
        else:
            chosen = positive[: max(1, max_canvases)]

        # Single routed canvas fast path
        if len(chosen) == 1:
            score, cid, title, reason = chosen[0]
            res = self.compile(
                actor_id,
                cid,
                query=query,
                token_budget=token_budget,
                config=cfg,
                run_id=run_id,
                embedder=selected_embedder,
                include_proposed=include_proposed,
            )
            routed_entry = RoutedCanvasScore(
                canvas_id=cid,
                title=title,
                score=score,
                allocated_budget=token_budget,
                reason=reason,
            )
            updated_report = (
                res.report.model_copy(update={"routed_canvases": [routed_entry]})
                if res.report is not None
                else CompilationReport(routed_canvases=[routed_entry])
            )
            return res.model_copy(update={"report": updated_report})

        # Multi-canvas proportional budget split
        score_sum = sum(max(0.05, item[0]) for item in chosen)
        allocations: list[tuple[tuple[float, str, str, str], int]] = []
        remaining = token_budget
        for idx, item in enumerate(chosen):
            if idx == len(chosen) - 1:
                alloc = max(0, remaining)
            else:
                share = int(round(token_budget * (max(0.05, item[0]) / score_sum)))
                alloc = max(350, min(remaining - 350 * (len(chosen) - idx - 1), share))
                remaining -= alloc
            allocations.append((item, max(0, alloc)))

        parts: list[str] = []
        included_refs: list[str] = []
        omitted_refs: list[str] = []
        hints: list[ExpansionHint] = []
        warnings: list[str] = []
        routed_scores: list[RoutedCanvasScore] = []
        all_node_decisions: list[NodeCompileDecision] = []
        all_comp_findings: list[CompositionFinding] = []
        bucket_agg: dict[BucketName, BudgetBucketUsage] = {}
        all_cache_hit = True

        for (score, cid, title, reason), alloc in allocations:
            sub = self.compile(
                actor_id,
                cid,
                query=query,
                token_budget=alloc,
                config=cfg,
                run_id=run_id,
                embedder=selected_embedder,
                include_proposed=include_proposed,
            )
            if sub.text:
                parts.append(sub.text)
            included_refs.extend(sub.included_refs)
            omitted_refs.extend(sub.omitted_refs)
            hints.extend(sub.expansion_hints)
            warnings.extend(sub.warnings)
            routed_scores.append(
                RoutedCanvasScore(
                    canvas_id=cid,
                    title=title,
                    score=score,
                    allocated_budget=alloc,
                    reason=reason,
                )
            )
            if sub.report is not None:
                all_cache_hit = all_cache_hit and sub.report.cache_hit
                all_node_decisions.extend(sub.report.node_decisions)
                all_comp_findings.extend(sub.report.composition_findings)
                for b in sub.report.buckets:
                    prev = bucket_agg.get(b.bucket)
                    if prev is None:
                        bucket_agg[b.bucket] = b.model_copy()
                    else:
                        bucket_agg[b.bucket] = BudgetBucketUsage(
                            bucket=b.bucket,
                            tokens=prev.tokens + b.tokens,
                            item_count=prev.item_count + b.item_count,
                            floor_tokens=prev.floor_tokens + b.floor_tokens,
                        )

        merged_text = "\n\n---\n\n".join(parts)
        return CompiledContext(
            canvas_id=chosen[0][1],
            token_budget=token_budget,
            estimated_tokens=estimate_tokens(merged_text),
            text=merged_text,
            included_refs=included_refs,
            omitted_refs=omitted_refs,
            expansion_hints=hints,
            warnings=warnings,
            report=CompilationReport(
                routed_canvases=routed_scores,
                buckets=list(bucket_agg.values()),
                node_decisions=all_node_decisions,
                composition_findings=all_comp_findings,
                cache_hit=all_cache_hit,
            ),
        )

    def _compute_expansion_hints(
        self,
        canvas_id: str,
        query_terms: set[str],
        *,
        exclude_capsule_ids: set[str] | None = None,
        frontier_capsule_ids: Sequence[str] = (),
        embedder: TextEmbedder | None = None,
        query_vector: tuple[float, ...] = (),
        semantic_threshold: float = 0.45,
    ) -> list[ExpansionHint]:
        hints: list[ExpansionHint] = []
        excluded = exclude_capsule_ids or set()
        frontier = set(frontier_capsule_ids) - excluded
        for capsule_id in sorted(frontier):
            hints.append(
                ExpansionHint(
                    capsule_id=capsule_id,
                    capsule_node_id="",
                    reason="unexpanded nested capsule",
                )
            )
        candidates = [
            (imp, self._store.get_capsule(imp.capsule_id))
            for imp in self._store.list_canvas_imports(canvas_id)
            if imp.capsule_id not in excluded and imp.capsule_id not in frontier
        ]
        semantic_scores: dict[str, float] = {}
        if embedder is not None and candidates:
            unique_capsules = {cap.id: cap for _, cap in candidates}
            texts = []
            for cap in unique_capsules.values():
                contract = cap.contract
                texts.append(
                    "\n".join(
                        [
                            contract.purpose,
                            *(claim.statement for claim in contract.key_claims),
                            *(cons.statement for cons in contract.constraints),
                            *(assump.statement for assump in contract.assumptions),
                            *(caveat.condition for caveat in contract.caveats_and_assumptions),
                            *contract.open_questions,
                        ]
                    )
                )
            scores = _similarities(query_vector, _embed(embedder, texts))
            semantic_scores = dict(zip(unique_capsules, scores, strict=True))

        for imp, cap in candidates:
            matched_terms: list[str] = []
            candidate_nodes: set[str] = set()

            for term in sorted(query_terms):
                hits = cap.detail_index.get(term)
                if hits:
                    matched_terms.append(term)
                    candidate_nodes.update(hits)

            # Always surface undisclosed system caveats as high-signal expansion hints.
            for caveat_uri in cap.system_caveat_refs:
                candidate_nodes.add(NodeRef.parse(caveat_uri).node_id)

            reasons: list[str] = []
            if matched_terms:
                reasons.append(f"matches terms [{', '.join(matched_terms[:6])}]")
            if cap.system_caveat_refs:
                reasons.append(
                    f"has {len(cap.system_caveat_refs)} undisclosed caveat/contradiction ref(s)"
                )
            score = semantic_scores.get(cap.id)
            if score is not None and score >= semantic_threshold:
                reasons.append(f"semantic match (score={score:.2f})")
            if reasons:
                hints.append(
                    ExpansionHint(
                        capsule_id=cap.id,
                        capsule_node_id=imp.target_node_id,
                        matched_terms=matched_terms[:8],
                        candidate_node_ids=sorted(candidate_nodes)[:12],
                        reason="; ".join(reasons),
                    )
                )
        return hints

    @staticmethod
    def _render_node(node: Node) -> str:
        ref = NodeRef(canvas_id=node.canvas_id, node_id=node.id).to_uri()
        extras: list[str] = []
        if node.progress:
            extras.append(f"progress={node.progress}")
        if node.kind == "capsule" and isinstance(node.metadata.get("capsule_id"), str):
            extras.append(f"capsule_id={node.metadata['capsule_id']}")
        if node.source_ref:
            extras.append(f"source={node.source_ref}")
        for att in node.attachments[:4]:
            loc = f"#L{att.line_start}-{att.line_end}" if att.line_start and att.line_end else ""
            extras.append(f"att:{att.type}={att.uri}{loc}")
        extra_str = (" | " + " | ".join(extras)) if extras else ""
        body = f"\n  {node.content}" if node.content else ""
        return f"- [{node.kind.upper()}] {ref} — {node.title}{extra_str}{body}"

    @staticmethod
    def _render_edge(edge: Edge) -> str:
        why = f" ({edge.rationale})" if edge.rationale else ""
        return f"- {edge.src_ref} --[{edge.relation}]--> {edge.dst_ref}{why}"

    @staticmethod
    def _render_hint_lines(hints: list[ExpansionHint]) -> list[str]:
        # Prioritize capsules with undisclosed system caveats and strongest query term matches.
        ordered = sorted(
            hints,
            key=lambda h: (
                bool(h.capsule_node_id),
                0 if "caveat/contradiction" in h.reason else 1,
                -len(h.matched_terms),
                h.capsule_id,
            ),
        )
        lines: list[str] = []
        for h in ordered:
            if not h.capsule_node_id:
                lines.append(f"- Capsule {h.capsule_id}: {h.reason}")
                continue
            parts: list[str] = []
            for reason in h.reason.split("; "):
                if "caveat/contradiction" in reason:
                    parts.append(
                        reason.removeprefix("has ").replace(
                            "undisclosed caveat/contradiction ref(s)", "caveat(s)"
                        )
                    )
                elif reason.startswith("semantic match"):
                    parts.append(reason)
            if h.matched_terms:
                parts.append(f"terms=[{', '.join(h.matched_terms[:4])}]")
            if h.candidate_node_ids:
                parts.append(f"nodes=[{', '.join(h.candidate_node_ids[:3])}]")
            lines.append(
                f"- Capsule {h.capsule_id} (node {h.capsule_node_id}): "
                f"{'; '.join(parts) or h.reason}"
            )
        return lines
