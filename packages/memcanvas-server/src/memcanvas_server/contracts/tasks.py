"""Wire projections for tasks responses."""

from typing import Any, Literal, NotRequired, TypedDict

from .drafts import CoordinationTaskRecord, TaskDraftRecord, TaskPlanDiff
from .runs import ChangedFileStat
from .sessions import AgentInboxItem, PendingDecisionItem


class CoordinationPlanItem(TypedDict):
    reasoning_effort: NotRequired[str | None]
    id: str
    plan_id: str
    item_key: str
    position: int
    title: str
    role: str
    prompt: str
    depends_on_item_ids: list[str]
    node_refs: list[str | dict[str, Any]]
    executor: str
    model: str
    provider: str
    max_steps: int
    execution_location: str
    permission_mode: str
    allowed_scope: list[str] | dict[str, Any]
    inputs: list[str] | dict[str, Any]
    acceptance_criteria: list[str]
    expected_handoff: list[str] | dict[str, Any]
    base_sha: str | None
    stale: int | bool
    status: str
    attempt: int
    attempt_id: str
    run_id: str | None
    session_id: str | None


class CoordinationAttemptRecordHandoffCommandsItem(TypedDict):
    command: str
    exit_code: int | None


class CoordinationAttemptRecordHandoff(TypedDict):
    reasoning_effort: NotRequired[str | None]
    coding_agent: NotRequired[str | None]
    model: NotRequired[str | None]
    merged_sha: NotRequired[str]
    merged_checkout_id: NotRequired[str]
    candidate_tested_sha: NotRequired[str]
    candidate_test_summary: NotRequired[str]
    summary: NotRequired[str]
    changed_files: NotRequired[list[str]]
    changed_file_stats: NotRequired[list[ChangedFileStat]]
    unexpected_source_changes: NotRequired[list[str]]
    commands: NotRequired[list[CoordinationAttemptRecordHandoffCommandsItem]]
    tested_sha: NotRequired[str | None]
    version: NotRequired[str]
    omissions: NotRequired[list[Any]]
    open_risks: NotRequired[list[Any]]
    evidence_refs: NotRequired[list[Any]]
    run_id: NotRequired[str]
    attempt_id: NotRequired[str]


class CoordinationAttemptRecordInputsSnapshotUpstreamItemCommandsItem(TypedDict):
    command: str
    exit_code: int | None


class CoordinationAttemptRecordInputsSnapshotUpstreamItem(TypedDict):
    item_key: str
    upstream_attempt_id: str
    verified_by: NotRequired[str]
    summary: NotRequired[str]
    changed_files: NotRequired[list[str]]
    commands: NotRequired[list[CoordinationAttemptRecordInputsSnapshotUpstreamItemCommandsItem]]
    tested_sha: NotRequired[str | None]
    version: NotRequired[str]


class CoordinationAttemptRecordInputsSnapshotOmittedItem(TypedDict):
    item_key: str
    reason: str


class CoordinationAttemptRecordInputsSnapshot(TypedDict):
    upstream: NotRequired[list[CoordinationAttemptRecordInputsSnapshotUpstreamItem]]
    omitted: NotRequired[list[CoordinationAttemptRecordInputsSnapshotOmittedItem]]


class CoordinationAttemptRecord(TypedDict):
    id: str
    plan_id: str
    item_id: str
    item_key: str
    plan_revision: int
    attempt: int
    dispatch_key: str
    status: str
    owner_instance_id: str | None
    session_id: str | None
    run_id: str | None
    run_status: NotRequired[str | None]
    terminated_reason: NotRequired[str | None]
    checkout_id: str | None
    candidate_checkout_id: NotRequired[str]
    verification_status: str
    verified_by: str | None
    verified_at: str | None
    handoff: CoordinationAttemptRecordHandoff
    inputs_snapshot: CoordinationAttemptRecordInputsSnapshot
    error: str | None
    created_at: str
    updated_at: str


class CoordinationEventRecord(TypedDict):
    cursor: int
    event_id: str
    idempotency_key: str | None
    canvas_id: str
    task_id: str
    plan_id: str | None
    plan_revision: int
    item_id: str | None
    attempt_id: str | None
    message_type: str
    sender_kind: str
    sender_id: str
    recipient_kind: str
    recipient_id: str
    delivery_status: str
    content: str
    payload: dict[str, Any]
    evidence_refs: list[Any]
    created_at: str


type FollowUpAction = Literal[
    "check_launch",
    "decision",
    "question",
    "approval",
    "check_plan",
    "retry",
    "inspect",
    "merge",
    "verify",
    "watch",
    "wait",
    "queued",
    "verified",
    "stopped",
]


class FollowUpItem(TypedDict):
    key: str
    title: str
    status: str
    attempt: int
    action: FollowUpAction
    affected: list[str]
    waiting_for: list[str]
    dependencies: list[str]
    blockers: list[str]
    criteria: list[str]
    retest: str
    summary: str
    failure: str
    files: int
    merged: bool
    needs_merge: bool
    unexpected_changes: int
    failed_commands: int
    risks: int
    omissions: int


class ReviewEventPayloadObservationsItem(TypedDict):
    key: str
    note: str


class ReviewEventPayload(TypedDict):
    coding_agent: Literal["codex", "claude"]
    language: Literal["zh", "en"]
    version: str
    observations: list[ReviewEventPayloadObservationsItem]


class ReviewEvent(TypedDict):
    cursor: int
    event_id: str
    idempotency_key: str | None
    canvas_id: str
    task_id: str
    plan_id: str | None
    plan_revision: int
    item_id: str | None
    attempt_id: str | None
    message_type: str
    sender_kind: str
    sender_id: str
    recipient_kind: str
    recipient_id: str
    delivery_status: str
    content: str
    payload: ReviewEventPayload
    evidence_refs: list[Any]
    created_at: str


class CoordinatorBriefData(TypedDict):
    goal: str
    revision: int
    status: str
    stopping: bool
    items: list[FollowUpItem]


class CoordinatorBrief(TypedDict):
    version: str
    interactions: dict[str, str]
    reviews: list[ReviewEvent]
    data: CoordinatorBriefData


class ReviewPreviewContextSummary(TypedDict):
    goal: str
    revision: int
    status: str
    stopping: bool
    items: list[FollowUpItem]


class ReviewPreviewModelProcessingScope(TypedDict):
    provider: Literal["codex", "claude"]
    endpoint: str


class ReviewPreview(TypedDict):
    task_id: str
    version: str
    language: Literal["zh", "en"]
    context_digest: str
    context_summary: ReviewPreviewContextSummary
    model_processing_scope: ReviewPreviewModelProcessingScope


class TaskSnapshotActivePlan(TypedDict):
    id: str
    status: str
    draft_revision: int
    max_concurrency: int
    base_sha: str | None
    confirmed_by: str | None
    confirmed_at: str | None


class TaskSnapshot(TypedDict):
    briefing: NotRequired[CoordinatorBrief | None]
    task: CoordinationTaskRecord
    drafts: list[TaskDraftRecord]
    draft: TaskDraftRecord
    plan_diff: TaskPlanDiff | None
    active_plan: TaskSnapshotActivePlan | None
    items: list[CoordinationPlanItem]
    attempts: list[CoordinationAttemptRecord]
    follow_ups: NotRequired[list[CoordinationEventRecord]]
    active_runs: list[CoordinationAttemptRecord]
    blocking_reasons: dict[str, list[str]]
    pending_decisions: list[PendingDecisionItem]
    inbox: list[AgentInboxItem]
    pending_decision_count: int
    worktree_refs: list[str]
    event_watermark: int
    state_rev: int
