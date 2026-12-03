"""Bind held-out questions and grade factual slots with exact PDF chunk citations."""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from benchmarks.real_scicanvas.loader import SOURCE_REF, Corpus, _compact_parts
from benchmarks.real_scicanvas.tasks import TASKS, Criterion, TaskSpec


@dataclass(frozen=True)
class BoundTask:
    spec: TaskSpec
    evidence_refs: dict[str, tuple[str, ...]]

    @property
    def prompt(self) -> str:
        fields = ", ".join(criterion.key for criterion in self.spec.criteria)
        return (
            f"{self.spec.question}\n\n"
            f"Required criteria: {fields}. Give one short value per criterion. "
            "Return only JSON of the form "
            '{"answers":[{"criterion":"field","value":"short answer",'
            '"citation":"arxiv_XXXX_XXXXX#pN_cM","quote":"contiguous verbatim excerpt"}]}. '
            "The quote must be copied from its cited chunk and support the value for that "
            "criterion. Include evidence from each paper implicated by the question. "
            "Omit a criterion if its evidence cannot be found."
        )


def _anchor_key(value: str) -> str:
    return _compact_parts(value)[0]


def bind_tasks(
    corpus: Corpus, specs: tuple[TaskSpec, ...] = TASKS
) -> tuple[tuple[BoundTask, ...], dict[str, list[str]]]:
    """Resolve each evidence anchor to actual doc_chunks, with no fixed assumed chunk numbers."""
    if len({spec.task_id for spec in specs}) != len(specs):
        raise ValueError("Duplicate RealSciCanvas task IDs.")
    gold_ids = {criterion.arxiv_id for task in specs for criterion in task.criteria}
    index = defaultdict(list)
    for ref, chunk in corpus.chunks.items():
        if chunk.doc_id in corpus.documents and chunk.doc_id[6:].replace("_", ".") in gold_ids:
            index[chunk.doc_id].append((ref, _anchor_key(chunk.text)))
    tasks, failures = [], {}
    for spec in specs:
        if (
            len({criterion.arxiv_id for criterion in spec.criteria}) < 2
            or len({criterion.key for criterion in spec.criteria}) != len(spec.criteria)
            or any(not _anchor_key(c.anchor) or not c.accepted for c in spec.criteria)
        ):
            raise ValueError(f"Invalid cross-paper rubric: {spec.task_id}.")
        errors, evidence = [], {}
        for criterion in spec.criteria:
            doc_id = "arxiv_" + criterion.arxiv_id.replace(".", "_")
            if doc_id not in corpus.documents:
                errors.append(f"{criterion.key}: paper {criterion.arxiv_id} unverified")
                continue
            anchor = _anchor_key(criterion.anchor)
            refs = tuple(ref for ref, body in index[doc_id] if anchor in body)
            if refs:
                evidence[criterion.key] = refs
            else:
                errors.append(f"{criterion.key}: evidence span absent from {doc_id} chunks")
        if errors:
            failures[spec.task_id] = errors
        else:
            tasks.append(BoundTask(spec, evidence))
    return tuple(tasks), failures


def task_coverage(tasks: tuple[BoundTask, ...]) -> dict[str, Any]:
    ids = {criterion.arxiv_id for task in tasks for criterion in task.spec.criteria}
    return {
        "tasks": len(tasks),
        "kinds": dict(sorted(Counter(task.spec.kind for task in tasks).items())),
        "evidence_papers": sorted(ids),
        "evidence_criteria": sum(len(task.spec.criteria) for task in tasks),
    }


class CriterionScore(BaseModel):
    criterion: str
    value_correct: bool
    citation_exists: bool
    quote_verbatim: bool
    evidence_matches: bool


class AnswerScore(BaseModel):
    passed: bool
    valid_schema: bool
    expected_criteria: int
    answered_criteria: int
    supported_criteria: int
    unsupported_claims: int
    hallucination_rate: float | None
    paper_coverage: float
    rows: list[CriterionScore]


def _normalized_value(text: str) -> str:
    value = unicodedata.normalize("NFKC", text).casefold().strip()
    return re.sub(r"\s+", " ", re.sub(r"[-‐‑–—]", " ", value)).rstrip(".")


_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "from", "into", "this", "their",
    "uses", "using", "only", "most", "are", "was", "can", "via", "per",
    "when", "than", "more",
})


def _quote_text(value: str) -> str:
    return " ".join(value.split())


def _pdf_verbatim_text(value: str) -> str:
    """Normalize PDF line-wrap hyphens and typographic quotes without relaxing word fidelity."""
    text = (
        value.replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )
    text = re.sub(r"([A-Za-z])-\s*\n\s*([A-Za-z])", r"\1\2", text)
    text = re.sub(r"([A-Za-z])-\s+([A-Za-z])", r"\1\2", text)
    return " ".join(text.split())


def _contains_accepted(text: str, accepted: tuple[str, ...]) -> bool:
    norm = _normalized_value(text)
    return any(
        re.search(rf"(?<!\w){re.escape(target)}(?!\w)", norm) is not None
        for item in accepted
        if (target := _normalized_value(item))
    )


def _anchor_content_overlap(quote: str, anchor: str) -> float:
    def stems(raw: str) -> set[str]:
        words = re.findall(r"[a-z0-9]+", _normalized_value(raw))
        return {word[:5] for word in words if len(word) >= 3 and word not in _STOPWORDS}

    anchor_stems = stems(anchor)
    if not anchor_stems:
        return 1.0
    return len(stems(quote) & anchor_stems) / len(anchor_stems)


def _value_matches(raw_value: str, accepted: tuple[str, ...]) -> bool:
    norm = _normalized_value(raw_value)
    targets = [_normalized_value(item) for item in accepted]
    if norm in targets:
        return True
    if len(norm.split()) <= 18:
        return any(
            re.search(rf"(?<!\w){re.escape(target)}(?!\w)", norm) is not None
            for target in targets
            if target
        )
    return False


def _score_row(
    criterion: Criterion, row: dict[str, str], task: BoundTask, corpus: Corpus
) -> CriterionScore:
    citation, quote = row["citation"], _quote_text(row["quote"])
    chunk = corpus.chunks.get(citation) if SOURCE_REF.fullmatch(citation) else None
    quote_pdf = _pdf_verbatim_text(row["quote"])
    verbatim = bool(
        chunk
        and quote
        and (quote in _quote_text(chunk.text) or quote_pdf in _pdf_verbatim_text(chunk.text))
    )
    expected_doc_id = "arxiv_" + criterion.arxiv_id.replace(".", "_")
    anchor_match = (
        verbatim
        and citation in task.evidence_refs[criterion.key]
        and _anchor_key(criterion.anchor) in _anchor_key(quote)
    )
    same_paper_quote = (
        verbatim
        and chunk is not None
        and chunk.doc_id == expected_doc_id
        and _contains_accepted(quote_pdf, criterion.accepted)
        and _anchor_content_overlap(quote_pdf, criterion.anchor) >= 0.5
    )
    return CriterionScore(
        criterion=criterion.key,
        value_correct=_value_matches(row["value"], criterion.accepted),
        citation_exists=chunk is not None,
        quote_verbatim=verbatim,
        evidence_matches=anchor_match or same_paper_quote,
    )


def _unique_object(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("Repeated JSON field.")
    return result


def _parse_answers_payload(answer: str) -> dict[str, Any] | None:
    stripped = answer.strip()
    try:
        parsed = json.loads(stripped, object_pairs_hook=_unique_object)
        if isinstance(parsed, dict) and set(parsed) == {"answers"} and isinstance(
            parsed["answers"], list
        ):
            return parsed
        return None
    except (ValueError, RecursionError):
        pass

    matches: list[dict[str, Any]] = []
    for block in re.finditer(r"```(?:json)?\s*([\s\S]*?)```", answer, re.IGNORECASE):
        try:
            parsed = json.loads(block.group(1).strip(), object_pairs_hook=_unique_object)
        except (ValueError, RecursionError):
            continue
        if isinstance(parsed, dict) and set(parsed) == {"answers"} and isinstance(
            parsed["answers"], list
        ):
            matches.append(parsed)
    return matches[0] if len(matches) == 1 else None


def verify_answer(task: BoundTask, corpus: Corpus, answer: str) -> AnswerScore:
    """Report a rubric-scoped unsupported-claim rate. Missing answers lower coverage."""
    parsed = _parse_answers_payload(answer)
    valid = parsed is not None
    raw = parsed["answers"] if valid else []
    criteria = {criterion.key: criterion for criterion in task.spec.criteria}
    seen, covered = set(), set()
    scored = []
    unsupported = 0
    for row in raw:
        if (
            not isinstance(row, dict)
            or set(row) != {"criterion", "value", "quote", "citation"}
            or any(not isinstance(value, str) for value in row.values())
            or row["criterion"] not in criteria or row["criterion"] in seen
        ):
            valid = False
            unsupported += 1
            continue
        key = row["criterion"]
        seen.add(key)
        score = _score_row(criteria[key], row, task, corpus)
        scored.append(score)
        if score.value_correct and score.evidence_matches:
            covered.add(criteria[key].arxiv_id)
        else:
            unsupported += 1
    supported = len(raw) - unsupported
    return AnswerScore(
        passed=valid and supported == len(criteria) and unsupported == 0,
        valid_schema=valid,
        expected_criteria=len(criteria),
        answered_criteria=len(raw),
        supported_criteria=supported,
        unsupported_claims=unsupported,
        hallucination_rate=unsupported / len(raw) if raw else None,
        paper_coverage=len(covered) / len({criterion.arxiv_id for criterion in criteria.values()}),
        rows=scored,
    )
