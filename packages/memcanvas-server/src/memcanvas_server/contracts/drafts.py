"""Wire projections for drafts responses."""

from typing import Any, Literal, NotRequired, TypedDict

from .runs import MemoryHit


class TaskReferenceInput(TypedDict):
    kind: Literal["node", "file", "bot"]
    path: NotRequired[str]
    node_id: NotRequired[str]
    bot_id: NotRequired[str]
    canvas_id: NotRequired[str]
    version: NotRequired[int | str]
    ref: NotRequired[str]


class DraftPlanItemInput(TypedDict):
    reasoning_effort: NotRequired[str | None]
    transport: NotRequired[Literal["auto", "app-server", "stream-json"]]
    item_key: str
    title: str
    role: str
    prompt: str
    depends_on: list[str]
    node_refs: list[str | dict[str, Any]]
    executor: str
    provider: str
    model: str
    max_steps: int
    execution_location: str
    permission_mode: str
    allowed_scope: list[str] | dict[str, Any]
    hard_path_isolation: bool
    inputs: list[str] | dict[str, Any]
    acceptance_criteria: list[str]
    expected_handoff: list[str] | dict[str, Any]


class CoordinationTaskRecord(TypedDict):
    id: str
    task_number: int
    canvas_id: str
    bot_id: str
    source_session_id: str
    title: str
    goal: str
    status: str
    active_plan_id: str | None
    active_draft_revision: int
    references: list[TaskReferenceInput]
    cancel_requested: NotRequired[int | bool]
    created_at: str
    updated_at: str


class TaskDraftRecordErrorsItem(TypedDict):
    code: str
    item_key: NotRequired[str]


class TaskDraftRecord(TypedDict):
    id: str
    task_id: str
    revision: int
    status: Literal["draft", "superseded", "confirmed", "cancelled", "rejected"]
    title: str
    goal: str
    max_concurrency: int
    base_sha: str | None
    frozen_rev: int
    dirty_repo: int | bool
    items: list[DraftPlanItemInput]
    authorization: dict[str, Any]
    model_scope: dict[str, Any]
    warnings: list[str]
    errors: list[TaskDraftRecordErrorsItem]
    plan_digest: str
    raw_model_output: NotRequired[str | None]
    ready_batch_item_keys: NotRequired[list[str]]
    queued_item_keys: NotRequired[list[str]]
    created_at: str
    updated_at: str


class TaskPlanDiff(TypedDict):
    added_items: list[str]
    removed_items: list[str]
    modified_items: list[str]
    affected_future_items: list[str]
    unaffected_running_items: list[str]


class TaskDraftResponseError(TypedDict):
    code: str
    detail: NotRequired[str]
    errors: NotRequired[list[Any]]


class TaskDraftResponse(TaskDraftRecord):
    task: CoordinationTaskRecord
    draft: TaskDraftRecord
    plan_diff: TaskPlanDiff | None
    error: NotRequired[TaskDraftResponseError | None]


class TaskDraftContextPreviewAuthorizationScopeBot(TypedDict):
    id: str
    name: str
    role: str


class TaskDraftContextPreviewAuthorizationScopeNodesItem(TypedDict):
    ref: str
    hash: str
    title: str
    summary: str


class TaskDraftContextPreviewAuthorizationScopeFilesItem(TypedDict):
    path: str
    version: str
    summary: str


class TaskDraftContextPreviewAuthorizationScopeBotsItem(TypedDict):
    id: str
    name: str
    role: str


class TaskDraftContextPreviewAuthorizationScope(TypedDict):
    canvas_id: str
    bot: TaskDraftContextPreviewAuthorizationScopeBot
    nodes: list[TaskDraftContextPreviewAuthorizationScopeNodesItem]
    files: list[TaskDraftContextPreviewAuthorizationScopeFilesItem]
    bots: list[TaskDraftContextPreviewAuthorizationScopeBotsItem]
    references: list[TaskReferenceInput]
    excluded: list[str]


class TaskDraftContextPreviewModelProcessingScope(TypedDict):
    provider: str
    model: str
    model_id: str
    classification: Literal["local", "external", "cli"]
    endpoint: str | None
    endpoint_digest: str


class TaskDraftContextPreviewCapabilitiesValue(TypedDict):
    available: bool
    read_only: bool
    worktree: bool
    mid_run_input: bool
    hard_path_isolation: bool
    scope: str
    notes: NotRequired[str]


class TaskDraftContextPreviewContextSummary(TypedDict):
    goal: str
    project_memory: NotRequired[str]
    memory_hits: NotRequired[list[MemoryHit]]


class TaskDraftContextPreview(TypedDict):
    task_id: str
    draft_revision: int
    draft_status: str
    authorization_scope: TaskDraftContextPreviewAuthorizationScope
    model_processing_scope: TaskDraftContextPreviewModelProcessingScope
    capabilities: dict[str, TaskDraftContextPreviewCapabilitiesValue]
    base_sha: str | None
    dirty_repo: bool
    working_rev: int
    context_summary: TaskDraftContextPreviewContextSummary
    context_digest: str
