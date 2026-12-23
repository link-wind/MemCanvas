"""Wire projections for runs responses."""

from typing import Any, Literal, NotRequired, TypedDict

from ..coding.bot_offers import BotOffer
from .sessions import (
    AgentQuestionItem,
    AgentRunDetailSpansItem,
    AgentTraceToolCall,
    CodexTurn,
    CodingAgentId,
    CodingTransport,
    ExecutionLocation,
)
from .workspace import DriftReport


class AutoMemoryUpdate(TypedDict):
    node_id: str
    action: Literal["added", "updated"]
    kind: str
    category: Literal["decision", "constraint", "convention", "architecture"]
    title: str
    content: str
    forgotten: bool


class MemoryHit(TypedDict):
    node_id: str
    canvas_id: str
    title: str
    kind: str
    version: Literal["HEAD"] | int
    source_refs: list[str]
    drifted: bool
    drifted_files: list[str]


class ChangedFileStat(TypedDict):
    path: str
    additions: int
    deletions: int
    checkout_id: NotRequired[str | None]
    base_sha: NotRequired[str | None]
    head_sha: NotRequired[str | None]


class CodingSummaryCandidateDrift(TypedDict):
    error: str


class CodingPacketBudget(TypedDict):
    context_window: NotRequired[int]
    context_tokens: NotRequired[int]
    context_budget: int
    rendered_tokens: int
    compiled_context_tokens: int
    caveat_tokens: int
    code_ref_tokens: int
    memory_tokens: int
    overhead_tokens: int
    context_omitted_refs: int
    memory_truncated: bool


class CodingCaveatItem(TypedDict):
    relation: NotRequired[str]
    src_ref: NotRequired[str]
    dst_ref: NotRequired[str]
    src_summary: NotRequired[str]
    dst_summary: NotRequired[str]
    rationale: NotRequired[str]
    kind: NotRequired[str]
    ref: NotRequired[str]
    summary: NotRequired[str]


class CodingSummaryDriftReport(TypedDict):
    error: str


class RideAlongEntry(TypedDict):
    kind: Literal["memory_updated", "code_drift", "handoff", "mcp_changed"]
    summary: str


class HandoffMetadata(TypedDict):
    status: Literal["pending", "inline", "injected"]
    from_agent: str
    to_agent: str
    from_instance_id: str
    to_instance_id: str
    reason: str
    included_count: int
    omitted_count: int
    omitted_item_ids: list[str]
    inline_context_length: int
    turn_count: int


class CodingSummary(TypedDict):
    handoff: NotRequired[HandoffMetadata]
    ride_along: NotRequired[list[RideAlongEntry]]
    bot_offer: NotRequired[BotOffer]
    memory_updates: NotRequired[list[AutoMemoryUpdate]]
    reasoning_text: NotRequired[str]
    reasoning_duration_ms: NotRequired[int | None]
    requested_effort: NotRequired[str | None]
    resolved_effort: NotRequired[str | None]
    reasoning_effort: NotRequired[str | None]
    changed_file_stats: NotRequired[list[ChangedFileStat]]
    usage: NotRequired[dict[str, int]]
    control_fallback: NotRequired[str]
    turn_id: NotRequired[str]
    resolved_model: NotRequired[str]
    accepted_inputs: NotRequired[list[str]]
    checkout_id: NotRequired[str | None]
    execution_location: NotRequired[ExecutionLocation]
    candidate_drift: NotRequired[DriftReport | CodingSummaryCandidateDrift | None]
    coding_agent: CodingAgentId
    transport: NotRequired[CodingTransport]
    workdir: str
    branch: str | None
    changed_files: list[str]
    diff_stat: str
    diff_error: NotRequired[str]
    packet_budget: NotRequired[CodingPacketBudget]
    external_session_id: str | None
    exit_code: int | None
    stderr_tail: str
    injected_caveats: list[CodingCaveatItem]
    drift_report: DriftReport | CodingSummaryDriftReport | None


class CostSummary(TypedDict):
    llm_calls: int
    prompt_tokens: int
    completion_tokens: int
    cache_hit_tokens: int
    tool_calls: int
    expand_calls: int
    estimated_cost_usd: float
    coding_summary: NotRequired[CodingSummary | None]


class PersistedAgentRunTracesItem(TypedDict):
    step: int
    compiled_tokens: int
    expansion_hint_count: int
    assistant_content: NotRequired[str]
    tool_calls: list[AgentTraceToolCall]


class PersistedAgentRun(TypedDict):
    memory_hits: NotRequired[list[MemoryHit]]
    follow_up_of_attempt_id: NotRequired[str | None]
    session_id: NotRequired[str | None]
    artifacts: NotRequired[dict[str, Any]]
    proposal_id: NotRequired[str | None]
    proposal_status: NotRequired[str | None]
    id: str
    canvas_id: str
    actor_id: str
    model: str
    prompt: str
    status: str
    config: NotRequired[dict[str, Any]]
    final_answer: str
    steps_taken: int
    terminated_reason: str
    cost: CostSummary
    traces: list[PersistedAgentRunTracesItem]
    created_at: str
    finished_at: str | None


class AgentRunDetailPendingApprovalsItem(TypedDict):
    approval_id: str
    decline_feedback: NotRequired[bool]
    call_id: str
    name: str
    args: dict[str, Any]


class AgentRunDetailPendingQuestionsItem(TypedDict):
    decision_id: NotRequired[str]
    question_id: str
    call_id: str
    questions: list[AgentQuestionItem]


class AgentRunDetail(TypedDict):
    spans: NotRequired[list[AgentRunDetailSpansItem]]
    codex_turn: NotRequired[CodexTurn | None]
    event_seq: NotRequired[int]
    streaming_reasoning: NotRequired[str]
    streaming_tools: NotRequired[list[AgentTraceToolCall]]
    reasoning_active: NotRequired[bool]
    reasoning_duration_ms: NotRequired[int | None]
    streaming_text: NotRequired[str]
    gap: NotRequired[bool]
    run: PersistedAgentRun
    pending_approvals: list[AgentRunDetailPendingApprovalsItem]
    pending_questions: list[AgentRunDetailPendingQuestionsItem]


class RunLaunch(TypedDict):
    handoff: NotRequired[HandoffMetadata]
    model_switch: NotRequired[str]
    run_id: str
    session_id: str
    status: str
    memory_hits: NotRequired[list[MemoryHit]]
