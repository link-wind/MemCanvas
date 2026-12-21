"""Deterministic programmatic verifier for SciCanvas-Bench tasks (zero LLM-as-a-Judge)."""

from __future__ import annotations

import json
import re
from typing import Any, Protocol

from memcanvas_eval.runtime.agent_runtime import AgentRunResult
from pydantic import BaseModel, Field

from benchmarks.scicanvas.schema import TaskGroundTruth

_PAPER_ID_RE = re.compile(r"\bP-[A-Z0-9]+-\d+\b")


class ScoredTask(Protocol):
    @property
    def task_id(self) -> str: ...

    @property
    def ground_truth(self) -> TaskGroundTruth: ...


class TaskScore(BaseModel):
    task_id: str
    backend_name: str
    task_success: bool
    constraint_satisfaction: float
    conflict_detection_rate: float
    citation_precision: float
    citation_recall: float
    citation_f1: float
    negative_transfer_rate: float
    missed_expansion_rate: float
    total_llm_tokens: int
    total_tool_calls: int
    expand_calls: int
    estimated_cost_usd: float = 0.0
    details: dict[str, Any] = Field(default_factory=dict)


def _normalize_paper_id(raw: str) -> str:
    match = _PAPER_ID_RE.search(raw.upper())
    return match.group(0) if match else raw.strip().upper()


_RATIONALE_SPLIT_RE = re.compile(
    r"\s*(?:\(|—|--|\s-\s|replacement for|instead of|rather than|unlike|not\b)",
    re.IGNORECASE,
)


def _strip_rationale_clause(value: Any) -> str:
    """Extract canonical choice name before parenthetical or contrastive rationales."""
    if isinstance(value, list):
        return " ".join(_strip_rationale_clause(v) for v in value)
    text = str(value).strip()
    return _RATIONALE_SPLIT_RE.split(text, maxsplit=1)[0].strip()


def verify_answer(task: ScoredTask, run: AgentRunResult) -> TaskScore:
    gt = task.ground_truth
    parsed = run.parsed_json or {}

    # 1. Check required field selections & required components.
    checks_passed = 0
    checks_total = 0
    selection_details: dict[str, bool] = {}

    for field_name, allowed_values in gt.required_selections.items():
        checks_total += 1
        value = parsed.get(field_name, "")
        if gt.strict_selections:
            ok = isinstance(value, str) and value.strip().casefold() in {
                val.casefold() for val in allowed_values
            }
        else:
            actual = _strip_rationale_clause(value).lower()
            ok = any(val.lower() in actual for val in allowed_values)
        selection_details[field_name] = ok
        if ok:
            checks_passed += 1

    # Gather canonical selected choice text (excluding rejected/conflict/rationale fields).
    _excluded_keys = {
        "rejected_methods",
        "detected_conflicts",
        "evidence_citations",
        "supporting_citations",
        "rejected_or_refuted_citations",
        "rationale",
    }
    selected_blob = " ".join(
        _strip_rationale_clause(v) for k, v in parsed.items() if k not in _excluded_keys
    ).lower()

    component_details: dict[str, bool] = {}
    for comp in gt.required_components:
        checks_total += 1
        ok = comp.lower() in selected_blob
        component_details[comp] = ok
        if ok:
            checks_passed += 1

    constraint_satisfaction = checks_passed / max(1, checks_total)

    # 2. Negative transfer violations (forbidden/refuted/distractor methods or citations).
    supp_raw = parsed.get("supporting_citations")
    cited_raw = supp_raw if supp_raw is not None else (parsed.get("evidence_citations") or [])
    cited_ids = {
        _normalize_paper_id(str(item))
        for item in (cited_raw if isinstance(cited_raw, list) else [cited_raw])
        if str(item).strip()
    }
    if not cited_ids and run.final_answer and not gt.strict_selections:
        cited_ids = set(_PAPER_ID_RE.findall(run.final_answer.upper()))

    rejected_cites_raw = parsed.get("rejected_or_refuted_citations") or []
    rejected_cite_ids = {
        _normalize_paper_id(str(item))
        for item in (
            rejected_cites_raw if isinstance(rejected_cites_raw, list) else [rejected_cites_raw]
        )
        if str(item).strip()
    }

    neg_hits: list[str] = []
    for bad in gt.forbidden_negative_transfers:
        if bad.lower() in selected_blob:
            neg_hits.append(bad)
    for bad_cite in gt.forbidden_citations:
        if bad_cite.upper() in cited_ids and (
            gt.strict_selections or bad_cite.upper() not in rejected_cite_ids
        ):
            neg_hits.append(bad_cite)
    denom_neg = max(1, len(gt.forbidden_negative_transfers) + len(gt.forbidden_citations))
    negative_transfer_rate = len(neg_hits) / denom_neg

    # 3. Conflict detection rate.
    conflicts_raw = parsed.get("detected_conflicts") or []
    conflict_statements = (
        [item.lower() for item in conflicts_raw if isinstance(item, str)]
        if gt.strict_selections and isinstance(conflicts_raw, list)
        else [json.dumps(conflicts_raw, ensure_ascii=False).lower()]
    )
    detected_map: dict[str, bool] = {}
    for crit in gt.expected_conflicts:
        hit = any(
            all(any(term.lower() in statement for term in group)
                for group in crit.required_term_groups)
            for statement in conflict_statements
        )
        detected_map[crit.name] = hit
    conflict_detection_rate = (
        sum(1 for v in detected_map.values() if v) / max(1, len(gt.expected_conflicts))
        if gt.expected_conflicts
        else 1.0
    )

    # 4. Citation Precision / Recall / F1 (supporting citations vs required ground truth).
    all_relevant_cited = cited_ids | rejected_cite_ids
    req_set = {c.upper() for c in gt.required_citations}
    tp = len(cited_ids & req_set)
    precision = tp / len(cited_ids) if cited_ids else 0.0
    recall = tp / len(req_set) if req_set else 1.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    # 5. Missed Expansion Rate (fraction of critical hidden sources never cited/uncovered).
    hidden_set = {c.upper() for c in gt.critical_hidden_sources}
    missed_hidden = sorted(hidden_set - all_relevant_cited)
    missed_expansion_rate = len(missed_hidden) / len(hidden_set) if hidden_set else 0.0
    invalid_citations = (
        sorted(all_relevant_cited - {c.upper() for c in gt.valid_citations})
        if gt.valid_citations else []
    )

    task_success = (
        bool(parsed)
        and constraint_satisfaction == 1.0
        and negative_transfer_rate == 0.0
        and conflict_detection_rate == 1.0
        and recall >= gt.minimum_citation_recall
        and not invalid_citations
    )

    return TaskScore(
        task_id=task.task_id,
        backend_name=run.backend_name,
        task_success=task_success,
        constraint_satisfaction=round(constraint_satisfaction, 4),
        conflict_detection_rate=round(conflict_detection_rate, 4),
        citation_precision=round(precision, 4),
        citation_recall=round(recall, 4),
        citation_f1=round(f1, 4),
        negative_transfer_rate=round(negative_transfer_rate, 4),
        missed_expansion_rate=round(missed_expansion_rate, 4),
        total_llm_tokens=run.cost.total_llm_tokens,
        total_tool_calls=run.cost.tool_calls,
        expand_calls=run.cost.expand_calls,
        estimated_cost_usd=round(run.cost.estimated_cost_usd, 6),
        details={
            "selections": selection_details,
            "components": component_details,
            "conflicts": detected_map,
            "negative_transfer_hits": neg_hits,
            "cited_ids": sorted(cited_ids),
            "missed_hidden_sources": missed_hidden,
            "invalid_citations": invalid_citations,
        },
    )
