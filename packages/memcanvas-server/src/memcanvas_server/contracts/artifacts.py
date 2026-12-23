"""Wire projections for artifacts responses."""

from typing import Any, Literal, NotRequired, TypedDict

from .runs import CodingSummary, CostSummary
from .sessions import AgentQuestionItem, AgentTraceToolCall
from .workspace import (
    CanvasStatsItem,
    CodeImpact,
    HierarchyEdgeItem,
    KnownWorkspaceItem,
    RepoBindingConfig,
)


class ManagedCheckoutActiveLeasesItem(TypedDict):
    id: str
    role: str
    status: str
    attempt_id: NotRequired[str | None]
    run_id: NotRequired[str | None]


class ManagedCheckoutAttemptLink(TypedDict):
    attempt_id: str
    item_id: str
    attempt: int
    task_id: str
    draft_revision: int


class ManagedCheckout(TypedDict):
    id: str
    canvas_id: str
    session_id: str
    run_id: str | None
    initial_run_id: NotRequired[str | None]
    parent_checkout_id: NotRequired[str | None]
    origin_sha: NotRequired[str | None]
    candidate_tested_sha: NotRequired[str | None]
    candidate_test_summary: NotRequired[str | None]
    candidate_verified: NotRequired[bool]
    base_sha: NotRequired[str]
    head_sha: NotRequired[str | None]
    merged_sha: NotRequired[str | None]
    branch_name: str
    target_branch: str
    worktree_path: str
    status: Literal["ready", "merged", "discarded", "conflict"]
    session_title: NotRequired[str]
    node_titles: NotRequired[list[str]]
    running: NotRequired[bool]
    dirty: NotRequired[bool]
    commit_count: NotRequired[int]
    uncommitted_files: NotRequired[list[str]]
    active_leases: NotRequired[list[ManagedCheckoutActiveLeasesItem]]
    attempt_link: NotRequired[ManagedCheckoutAttemptLink | None]
    error: NotRequired[str]


class DiffLineReference(TypedDict):
    path: str
    side: Literal["add", "del", "context"]
    line: int
    lineTextFingerprint: str


class CodeSymbolDef(TypedDict):
    name: str
    kind: str
    file_path: str
    line_start: int
    line_end: int
    parent: str | None


class CodeSymbolsImpactResponse(TypedDict):
    repo_bound: bool
    repo_root: str | None
    file_path: str | None
    symbol_name: str | None
    matched_symbols: list[CodeSymbolDef]
    direct_imports: list[str]
    direct_importers: list[str]
    transitive_importers: list[str]
    affected_files: list[str]
    total_files_indexed: int
    total_symbols: int
    truncated: bool


class AgentRunResultTracesItem(TypedDict):
    step: int
    compiled_tokens: int
    expansion_hint_count: int
    assistant_content: NotRequired[str]
    tool_calls: list[AgentTraceToolCall]


class AgentRunResult(TypedDict):
    task_id: str
    backend_name: str
    final_answer: str
    steps_taken: int
    terminated_reason: str
    cost: CostSummary
    coding_summary: NotRequired[CodingSummary | None]
    traces: list[AgentRunResultTracesItem]


class DocumentModel(TypedDict):
    id: str
    title: str
    authors: list[str]
    source_type: Literal["pdf", "arxiv", "markdown", "text"]
    source_uri: str
    file_path: str
    page_count: int
    created_at: str


class DocChunkModel(TypedDict):
    doc_id: str
    chunk_id: str
    page_no: int
    section: str
    text: str
    token_count: int


class CorpusSearchHit(TypedDict):
    document: DocumentModel
    chunk: DocChunkModel
    source_ref: str
    score: float


class ResolvedSourceRef(TypedDict):
    document: DocumentModel
    target_chunk: DocChunkModel
    context_chunks: list[DocChunkModel]


class TraceImpactResultTargetsItem(TypedDict):
    node_id: str
    title: str
    reason: str
    code: NotRequired[CodeImpact]


class TraceImpactResult(TypedDict):
    targets: NotRequired[list[TraceImpactResultTargetsItem]]
    source_canvas_id: str
    source_node_id: str | None
    source_node_ids: NotRequired[list[str]]
    affected_node_ids: list[str]
    affected_edge_ids: list[str]
    affected_canvas_ids: list[str]
    code_impact: NotRequired[list[CodeImpact]]
    total_nodes: int
    dormant_ratio: float


class AgentStreamEvent(TypedDict):
    seq: NotRequired[int]
    run_id: str
    event_type: Literal[
        "run.started",
        "step.started",
        "llm.delta",
        "llm.completed",
        "tool.approval_required",
        "tool.question_required",
        "tool.interaction_resolved",
        "coding.phase",
        "coding.turn_ready",
        "coding.input_accepted",
        "coding.context_usage",
        "tool.called",
        "tool.completed",
        "run.completed",
        "run.cancelled",
        "run.failed",
    ]
    step: int
    timestamp: str
    payload: dict[str, Any]


class PendingApprovalItem(TypedDict):
    run_id: str
    approval_id: str
    decline_feedback: NotRequired[bool]
    call_id: str
    name: str
    args: dict[str, Any]


class PendingQuestionItem(TypedDict):
    decision_id: NotRequired[str]
    run_id: str
    question_id: str
    call_id: str
    questions: list[AgentQuestionItem]


class MemoryReceipt(TypedDict):
    id: str
    canvas_id: str
    kind: Literal["decision", "constraint", "evidence", "open_question"]
    title: str
    content: str
    source_commit_sha: str | None
    test_summary: str
    target_hash: str | None
    status: Literal["pending", "accepted", "rejected", "deferred"]
    accepted_node_id: str | None
    snapshot_version: int | None
    current_working_rev: int
    source_refs: NotRequired[list[str] | None]


class WorkspaceMemory(TypedDict):
    content: str
    path: str
    exists: bool


class CanvasMarkdownExport(TypedDict):
    canvas_id: str
    filename: str
    markdown: str
    mermaid: str
    node_count: int
    edge_count: int


class RestoreWorkspaceResponse(TypedDict):
    workspace_dir: str
    name: str
    canvas_count: int
    capsule_count: int
    hierarchy_edges: NotRequired[list[HierarchyEdgeItem]]
    canvas_stats: NotRequired[dict[str, CanvasStatsItem]]
    workspaces_root: NotRequired[str]
    known_workspaces: NotRequired[list[KnownWorkspaceItem]]
    repo: NotRequired[RepoBindingConfig | None]
    repo_root: NotRequired[str | None]
    file_count: int
    repo_binding_cleared: NotRequired[bool]
    cli_overrides_cleared: NotRequired[bool]


class CorpusResults(TypedDict):
    hits: list[CorpusSearchHit]
