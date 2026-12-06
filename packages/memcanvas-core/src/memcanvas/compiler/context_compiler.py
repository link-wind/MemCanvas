"""Structure-aware Context Compiler with budget control and Expansion Hints."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from memcanvas.domain.models import (
    CompiledContext,
    Edge,
    EventRecord,
    ExpansionHint,
    Node,
    NodeKind,
    NodeRef,
)
from memcanvas.engine.compaction import analyze_canvas_compaction
from memcanvas.engine.composition import estimate_tokens, extract_terms
from memcanvas.engine.scope import ScopeManager
from memcanvas.storage.sqlite_store import SQLiteStore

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


@dataclass(frozen=True)
class CompilerConfig:
    alpha_relevance: float = 0.45
    beta_dependency: float = 0.25
    gamma_priority: float = 0.20
    delta_cost: float = 0.10
    enable_edges: bool = True
    enable_expansion_hints: bool = True


class ContextCompiler:
    """Compiles a budgeted working context from a Canvas, imported Capsules, and Expansion Hints."""

    def __init__(
        self,
        store: SQLiteStore,
        scope: ScopeManager,
        config: CompilerConfig | None = None,
    ) -> None:
        self._store = store
        self._scope = scope
        self.config = config or CompilerConfig()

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
    ) -> CompiledContext:
        self._scope.require(actor_id, canvas_id, "read")
        cfg = config or self.config
        canvas = self._store.get_canvas(canvas_id)
        nodes = [n for n in self._store.list_working_nodes(canvas_id) if n.status != "archived"]
        edges = (
            [e for e in self._store.list_working_edges(canvas_id) if e.status == "active"]
            if cfg.enable_edges
            else []
        )

        view_pinned = {
            v.node_id for v in self._store.list_view_states(canvas_id) if v.pinned_to_context
        }
        pinned_set = set(pinned_node_ids) | view_pinned
        focused_set = set(focused_node_ids)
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

        # Generate Expansion Hints for imported capsules (skipping already-expanded ones).
        hints: list[ExpansionHint] = []
        if cfg.enable_expansion_hints:
            hints = self._compute_expansion_hints(
                canvas_id, query_terms, exclude_capsule_ids=exclude_capsule_ids,
                frontier_capsule_ids=frontier_capsule_ids,
            )

        # Score nodes with normalized interpretable formula.
        node_costs = {n.id: max(1, estimate_tokens(self._render_node(n))) for n in nodes}
        max_cost = max(node_costs.values(), default=1)

        scored: list[tuple[int, float, Node]] = []
        for node in nodes:
            att_text = " ".join(f"{a.title} {a.uri}" for a in node.attachments)
            node_terms = set(
                extract_terms(f"{node.title} {node.content} {node.source_ref or ''} {att_text}")
            )
            rel = len(query_terms & node_terms) / max(1, len(query_terms)) if query_terms else 0.0
            dep = degree.get(node.id, 0) / max(1, max_degree)
            prio = _KIND_PRIORITY.get(node.kind, 0.5)
            cost_norm = node_costs[node.id] / max(1, max_cost)
            focus_boost = (
                0.35
                if node.id in focused_set
                else (0.18 if node.id in neighbor_set else 0.0)
            )
            is_pinned = 1 if node.id in pinned_set else 0
            score = (
                cfg.alpha_relevance * rel
                + cfg.beta_dependency * dep
                + cfg.gamma_priority * prio
                - cfg.delta_cost * cost_norm
                + focus_boost
                + (0.50 if is_pinned else 0.0)
            )
            scored.append((is_pinned, score, node))
        scored.sort(key=lambda item: (-item[0], -item[1], item[2].id))

        # Assemble output strictly within token_budget.
        sections: list[str] = []
        header = (
            f"# Canvas: {canvas.title} ({canvas.id} @rev={canvas.working_rev}, "
            f"latest_snapshot=v{canvas.latest_version})"
        )
        sections.append(header)
        used_tokens = estimate_tokens(header)

        included_refs: list[str] = []
        included_node_ids: set[str] = set()
        omitted_refs: list[str] = []
        warnings: list[str] = []

        # Reserve budget for high-signal Expansion Hints (rendered incrementally).
        hint_lines = self._render_hint_lines(hints)
        reserved_hint_budget = min(
            estimate_tokens("## Expansion Hints\n" + "\n".join(hint_lines)) if hint_lines else 0,
            max(0, (token_budget - used_tokens) // 3),
        )
        node_budget = max(0, token_budget - used_tokens - reserved_hint_budget)

        rendered_nodes: list[str] = []
        for is_pinned, _, node in scored:
            ref_uri = NodeRef(canvas_id=canvas_id, node_id=node.id).to_uri()
            block = self._render_node(node)
            if is_pinned:
                block = f"[PINNED] {block}"
            elif node.id in focused_set:
                block = f"[FOCUSED] {block}"
            cost = estimate_tokens(block)
            if cost <= node_budget or (is_pinned and cost <= max(node_budget, token_budget // 2)):
                rendered_nodes.append(block)
                node_budget = max(0, node_budget - cost)
                used_tokens += cost
                included_refs.append(ref_uri)
                included_node_ids.add(node.id)
            else:
                omitted_refs.append(ref_uri)

        if rendered_nodes:
            sections.append("## Nodes\n" + "\n".join(rendered_nodes))

        # Append relations connecting included nodes (and flag uncovered dependencies!).
        if cfg.enable_edges and edges:
            included_edge_lines: list[str] = []
            uncovered_deps: set[str] = set()
            remaining = max(0, token_budget - used_tokens - reserved_hint_budget)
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
                    cost = estimate_tokens(line)
                    if cost <= remaining:
                        included_edge_lines.append(line)
                        remaining -= cost
                        used_tokens += cost
            if included_edge_lines:
                sections.append("## Relations\n" + "\n".join(included_edge_lines))
            if uncovered_deps:
                warnings.append(
                    "Uncovered dependency/caveat endpoints outside budget: "
                    + ", ".join(sorted(uncovered_deps))
                )

        if hint_lines:
            rendered_hints: list[str] = []
            hint_header = "## Expansion Hints"
            remaining_for_hints = max(0, token_budget - used_tokens)
            hdr_cost = estimate_tokens(hint_header)
            if hdr_cost < remaining_for_hints:
                remaining_for_hints -= hdr_cost
                for line in hint_lines:
                    lcost = estimate_tokens(line)
                    if lcost <= remaining_for_hints:
                        rendered_hints.append(line)
                        remaining_for_hints -= lcost
            if rendered_hints:
                block = hint_header + "\n" + "\n".join(rendered_hints)
                sections.append(block)
                used_tokens += estimate_tokens(block)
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
            adv_cost = estimate_tokens(adv_block)
            if used_tokens + adv_cost <= token_budget:
                sections.insert(1, adv_block)
                used_tokens += adv_cost
            warnings.append(
                f"Canvas density ({compaction['non_capsule_node_count']} non-capsule nodes) "
                "exceeds flat threshold; sub-canvas compaction recommended."
            )

        text = "\n\n".join(sections)
        compiled = CompiledContext(
            canvas_id=canvas_id,
            token_budget=token_budget,
            estimated_tokens=min(token_budget, estimate_tokens(text)),
            text=text,
            included_refs=included_refs,
            omitted_refs=omitted_refs,
            expansion_hints=hints,
            warnings=warnings,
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
                },
                token_out=compiled.estimated_tokens,
            )
        )
        return compiled

    def _compute_expansion_hints(
        self,
        canvas_id: str,
        query_terms: set[str],
        *,
        exclude_capsule_ids: set[str] | None = None,
        frontier_capsule_ids: Sequence[str] = (),
    ) -> list[ExpansionHint]:
        hints: list[ExpansionHint] = []
        excluded = exclude_capsule_ids or set()
        frontier = set(frontier_capsule_ids) - excluded
        for capsule_id in sorted(frontier):
            hints.append(ExpansionHint(
                capsule_id=capsule_id,
                capsule_node_id="",
                reason="unexpanded nested capsule",
            ))
        imports = self._store.list_canvas_imports(canvas_id)
        for imp in imports:
            if imp.capsule_id in excluded or imp.capsule_id in frontier:
                continue
            cap = self._store.get_capsule(imp.capsule_id)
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

            if matched_terms or cap.system_caveat_refs:
                reasons: list[str] = []
                if matched_terms:
                    reasons.append(f"matches terms [{', '.join(matched_terms[:6])}]")
                if cap.system_caveat_refs:
                    reasons.append(
                        f"has {len(cap.system_caveat_refs)} undisclosed caveat/contradiction ref(s)"
                    )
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
            if "caveat/contradiction" in h.reason:
                caveat_seg = h.reason.split("has ", 1)[-1].replace(
                    "undisclosed caveat/contradiction ref(s)", "caveat(s)"
                )
                parts.append(caveat_seg)
            if h.matched_terms:
                parts.append(f"terms=[{', '.join(h.matched_terms[:4])}]")
            if h.candidate_node_ids:
                parts.append(f"nodes=[{', '.join(h.candidate_node_ids[:3])}]")
            lines.append(
                f"- Capsule {h.capsule_id} (node {h.capsule_node_id}): {'; '.join(parts)}"
            )
        return lines
