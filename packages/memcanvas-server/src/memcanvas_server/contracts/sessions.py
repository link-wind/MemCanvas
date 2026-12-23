"""Wire projections for sessions responses."""

from typing import Any, Literal, NotRequired, TypedDict

from pydantic import BaseModel

from memcanvas_server.coding import accounts, driver


class AgentTraceToolCall(TypedDict):
    call_id: NotRequired[str]
    name: str
    ok: bool
    status: NotRequired[Literal["running", "ok", "error"]]
    token_cost: int
    duration_ms: NotRequired[float]
    args: dict[str, Any]
    error: NotRequired[str]
    summary: NotRequired[dict[str, Any]]


type CodingAgentId = driver.CodingAgentId


type CodingPermissionMode = Literal["read-only", "ask", "auto"]


type CodingTransport = Literal["auto", "stream-json", "acp", "app-server"]


type AccountAgent = accounts.AccountAgent


class AgentAccountUsageItem(TypedDict):
    minutes: int
    used_percent: float


class AgentAccount(TypedDict):
    status: Literal["signed_in", "signed_out", "unavailable", "custom", "not_installed"]
    email: NotRequired[str | None]
    plan: NotRequired[str | None]
    usage: NotRequired[list[AgentAccountUsageItem]]


class CodingAgentInfo(TypedDict):
    id: CodingAgentId
    name: str
    available: bool
    executable: str | None
    version: str | None
    supports_stream_json: bool
    supports_resume: bool
    supports_acp: bool
    supports_app_server: NotRequired[bool]
    description: str
    supported_permissions: list[CodingPermissionMode]
    supports_read_only: bool
    supports_model_override: bool
    supports_dangerous_auto: bool
    acp_supported_permissions: list[CodingPermissionMode]
    acp_supports_model_override: bool
    permission_notes: str | None


class CodingAgentsResponse(TypedDict):
    account_agents: NotRequired[list[AccountAgent]]
    agents: list[CodingAgentInfo]
    preferred_coding_agent: CodingAgentId


class ForkRequest(BaseModel):
    run_id: str | None = None


class RewindRequest(BaseModel):
    run_id: str
    restore_files: bool = False


class RewindPreview(TypedDict):
    turn_count: int
    worktree_isolated: bool
    restorable: bool
    reason: str | None


class RewindResult(TypedDict):
    files_restored: NotRequired[bool]
    pre_rewind_ref: NotRequired[str | None]
    restored_attachments: NotRequired[list[dict[str, Any]]]
    session_id: str
    rewound_run_ids: list[str]
    prompt: str


class AgentSession(TypedDict):
    provider_instance_id: NotRequired[str | None]
    context_cleared_after_rowid: NotRequired[int | None]
    external_session: NotRequired[dict[str, str | dict[str, Any]]]
    reasoning_effort: NotRequired[str | None]
    id: str
    canvas_id: str
    title: str
    model: str
    executor: Literal["builtin"] | CodingAgentId
    bound_node_ids: list[str]
    archived: bool
    turn_count: int
    updated_at: str


class PendingDecisionItemOptionsItem(TypedDict):
    label: str
    description: NotRequired[str]
    value: NotRequired[str]


class PendingDecisionItem(TypedDict):
    id: str
    decision_id: str
    interaction_id: str
    canvas_id: str
    task_id: str
    plan_id: str
    plan_revision: int
    item_id: str
    attempt_id: str
    run_id: str
    decision_kind: str
    version: int
    status: Literal["pending", "resolved", "rejected", "expired"]
    prompt: str
    options: list[str | PendingDecisionItemOptionsItem]
    blocking_item_ids: list[str]
    source_sender: str
    resolution: NotRequired[dict[str, Any] | None]
    resolved_by: NotRequired[str | None]
    resolved_at: NotRequired[str | None]
    created_at: str
    updated_at: str


class InboxPendingApprovalItem(TypedDict):
    session_id: str
    canvas_id: str
    interaction_id: NotRequired[str]
    task_id: NotRequired[str]
    item_id: NotRequired[str]
    attempt_id: NotRequired[str]
    kind: Literal["approval"]
    run_id: str
    approval_id: str
    decline_feedback: NotRequired[bool]
    call_id: str
    name: str
    args: dict[str, Any]


class AgentQuestionOption(TypedDict):
    label: str
    description: NotRequired[str]
    recommended: NotRequired[bool]


class AgentQuestionItem(TypedDict):
    question: str
    multi_select: NotRequired[bool]
    options: list[AgentQuestionOption]


class InboxPendingQuestionItem(TypedDict):
    session_id: str
    canvas_id: str
    interaction_id: NotRequired[str]
    task_id: NotRequired[str]
    item_id: NotRequired[str]
    attempt_id: NotRequired[str]
    kind: Literal["question"]
    decision_id: NotRequired[str]
    run_id: str
    question_id: str
    call_id: str
    questions: list[AgentQuestionItem]


class InboxPendingDecisionItemOptionsItem(TypedDict):
    label: str
    description: NotRequired[str]
    value: NotRequired[str]


class InboxPendingDecisionItem(TypedDict):
    session_id: NotRequired[str]
    canvas_id: str
    interaction_id: str
    task_id: str
    item_id: str
    attempt_id: str
    kind: Literal["decision"]
    id: str
    decision_id: str
    plan_id: str
    plan_revision: int
    run_id: str
    decision_kind: str
    version: int
    status: Literal["pending", "resolved", "rejected", "expired"]
    prompt: str
    options: list[str | InboxPendingDecisionItemOptionsItem]
    blocking_item_ids: list[str]
    source_sender: str
    resolution: NotRequired[dict[str, Any] | None]
    resolved_by: NotRequired[str | None]
    resolved_at: NotRequired[str | None]
    created_at: str
    updated_at: str


type AgentInboxItem = InboxPendingApprovalItem | InboxPendingQuestionItem | InboxPendingDecisionItem


type ExecutionLocation = Literal["direct", "worktree"]


class SteerReceipt(TypedDict):
    run_id: str
    turn_id: str
    accepted: bool


class CodexTurn(TypedDict):
    requested_effort: NotRequired[str | None]
    resolved_effort: NotRequired[str | None]
    reasoning_effort: NotRequired[str | None]
    permission_mode: CodingPermissionMode
    execution_location: ExecutionLocation
    turn_id: str
    model: str
    can_steer: bool
    accepted_inputs: list[str]


class AgentRunDetailSpansItem(TypedDict):
    id: str
    name: str
    started_at: str
    duration_ms: float
    status: str
