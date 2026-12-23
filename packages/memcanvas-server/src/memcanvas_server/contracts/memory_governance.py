"""Contracts for deterministic governance. Validate individual input ops in the planner."""

from typing import Any, Literal, NotRequired, TypedDict

from pydantic import BaseModel


class TidyOp(TypedDict):
    op: Literal["merge", "retire", "demote"]
    refs: NotRequired[list[str]]
    keep_ref: NotRequired[str]
    ref: NotRequired[str]
    reason: NotRequired[str]
    topic: NotRequired[str]
    titles: NotRequired[list[str]]


class TidySkip(TypedDict):
    index: NotRequired[int]
    ref: NotRequired[str]
    reason: str


class TidyPreview(TypedDict):
    snapshot_rev: int
    total_active: int
    max_loss: int
    ops: list[TidyOp]
    skipped: list[TidySkip]


class TidyRequest(BaseModel, extra="forbid"):
    expected_rev: int | None = None
    ops: list[Any] | None = None


class TidyResult(TypedDict):
    run_id: str | None
    applied_rev: int
    applied_count: int
    skipped: list[TidySkip]
    can_undo: bool


class TidyRun(TidyResult):
    status: Literal["applied", "undone"]
    created_at: str


class TidyUndo(TypedDict):
    run_id: str
    working_rev: int
    restored_count: int


class SalvageCandidate(TypedDict):
    candidate_hash: str
    day: str
    source: Literal["memory", "run"]
    source_id: str
    content: str
    preview: str
    superseded_note: str | None


class SalvageList(TypedDict):
    canvas_id: str
    candidates: list[SalvageCandidate]


class SalvageDismissal(TypedDict):
    candidate_hash: str
    status: Literal["dismissed"]
