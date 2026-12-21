"""Wire projections for modules responses."""

from typing import Any, Literal, NotRequired, TypedDict

from .workspace import NodeKind


class ModuleIndexItemCodeRefsItem(TypedDict):
    id: str
    uri: str
    title: str
    line_start: NotRequired[int]
    line_end: NotRequired[int]
    sha256: NotRequired[str]


class ModuleIndexItemDependenciesItem(TypedDict):
    target_node_id: str
    relation: str
    rationale: str


class ModuleIndexItemLinkedTasksItem(TypedDict):
    task_id: str
    task_number: int
    title: str
    status: str
    item_key: NotRequired[str]


class ModuleIndexItemPosition(TypedDict):
    x: float
    y: float


class ModuleIndexItem(TypedDict):
    id: str
    kind: NodeKind
    title: str
    purpose: str
    provenance: Literal["human_decision", "code_analysis", "model_inferred"]
    status: str
    entrypoints: list[str]
    code_refs: list[ModuleIndexItemCodeRefsItem]
    dependencies: list[ModuleIndexItemDependenciesItem]
    linked_tasks: list[ModuleIndexItemLinkedTasksItem]
    layout_pinned: bool
    position: ModuleIndexItemPosition | None
    content_hash: str


class ModuleIndexResponseInferredCandidatesItem(TypedDict):
    module_key: str
    title: str
    provenance: str
    status: str
    file_count: int
    entrypoints: list[str]
    note: str


class ModuleIndexResponse(TypedDict):
    canvas_id: str
    working_rev: int
    latest_version: int
    repo_bound: bool
    static_refreshed: bool
    missing_info: list[str]
    modules: list[ModuleIndexItem]
    inferred_candidates: list[ModuleIndexResponseInferredCandidatesItem]


class MemoryCandidateRecord(TypedDict):
    id: str
    canvas_id: str
    task_id: str | None
    item_id: str | None
    attempt_id: str | None
    run_id: str | None
    kind: Literal["decision", "constraint", "evidence", "open_question"]
    title: str
    content: str
    old_value: str | None
    applicable_modules: list[str]
    source_run_id: str | None
    source_commit_sha: str | None
    requires_merged_sha: str | None
    test_summary: str
    base_working_rev: int
    target_node_id: str | None
    target_hash: str | None
    status: Literal["pending", "accepted", "rejected", "deferred"]
    accepted_node_id: str | None
    snapshot_version: int | None
    stale_rev: NotRequired[bool]
    target_changed: NotRequired[bool]
    current_working_rev: NotRequired[int]
    created_at: str
    updated_at: str


class MemoryVersionCompareResponseHistorical(TypedDict):
    source: str
    version: int | None
    hash: str | None
    title: str | None
    content: str | None


class MemoryVersionCompareResponseCurrent(TypedDict):
    working_rev: int
    hash: str | None
    title: str
    content: str
    status: str


class MemoryVersionCompareResponse(TypedDict):
    canvas_id: str
    node_id: str
    read_only: bool
    historical: MemoryVersionCompareResponseHistorical | None
    current: MemoryVersionCompareResponseCurrent | None
    changed: bool


class AutomationResultRecord(TypedDict):
    id: str
    rule_id: str
    rule_version: int
    canvas_id: str
    source_event_id: str
    event_type: Literal["attempt.failed", "item.verified"]
    action_type: Literal["reminder", "draft_memory_candidate"]
    status: Literal["created", "skipped"]
    summary: str
    artifact_ref: dict[str, Any]
    created_at: str


class AutomationRuleRecord(TypedDict):
    id: str
    canvas_id: str
    name: str
    version: int
    event_type: Literal["attempt.failed", "item.verified"]
    scope: dict[str, Any]
    action_type: Literal["reminder", "draft_memory_candidate"]
    enabled: bool
    recent_results: list[AutomationResultRecord]
    created_at: str
    updated_at: str
