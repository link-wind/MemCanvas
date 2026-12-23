"""Request/Response Pydantic schemas for memcanvas-server REST API."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from memcanvas.domain.models import (
    Attachment,
    CapsuleContract,
    EdgeRelation,
    EdgeStatus,
    NodeKind,
    NodeProgress,
    NodeStatus,
)
from pydantic import AfterValidator, AliasChoices, BaseModel, Field, field_validator

from memcanvas_server.coding.adapters import CodingAgentId, CodingTransport, PermissionMode
from memcanvas_server.coding.attachments import ComposerAttachmentRef
from memcanvas_server.coding.instances import ProviderInstanceId


class OpenWorkspaceRequest(BaseModel):
    confirmed_activity: list[str] = Field(default_factory=list)
    workspace_dir: str


class UpdateMemoryRequest(BaseModel):
    content: str


class CodingPreferences(BaseModel):
    # Keep the original wire shape for workspaces with no saved choices.
    last_used_agent: CodingAgentId | None = Field(None, exclude_if=lambda v: v is None)
    last_used_models: dict[str, str] = Field(default_factory=dict, exclude_if=lambda v: not v)
    last_used_efforts: dict[str, str] = Field(default_factory=dict, exclude_if=lambda v: not v)
    preferred_coding_agent: CodingAgentId = "codex"
    auto_sync_drift_after_code_run: bool = True
    cli_overrides: dict[str, str] = Field(default_factory=dict)


class UpdateCodingPreferencesRequest(BaseModel):
    last_used_agent: CodingAgentId | None = None
    last_used_models: dict[CodingAgentId, str] | None = None
    last_used_efforts: dict[CodingAgentId, str] | None = None
    preferred_coding_agent: CodingAgentId | None = None
    auto_sync_drift_after_code_run: bool | None = None
    cli_overrides: dict[CodingAgentId, str] | None = None

    @field_validator("last_used_models", "last_used_efforts", mode="before")
    @classmethod
    def normalize_agent_keys(cls, value):
        if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
            return value
        return {key.strip(): item for key, item in value.items() if key.strip()}


class BindRepoRequest(BaseModel):
    repo_root: str | None = None
    preferred_coding_agent: CodingAgentId | None = None
    auto_sync_drift_after_code_run: bool | None = None
    ignored_globs: list[str] | None = None


class ImportRepoRequest(BaseModel):
    confirmed_activity: list[str] = Field(default_factory=list)
    repo_root: str = Field(min_length=1)
    workspace_strategy: Literal["in_repo", "central"] = "in_repo"
    mode: Literal["auto", "new", "existing"] = "auto"
    title: str | None = Field(default=None, min_length=1)
    write_agent_guides: bool = False
    actor_id: str = "human"


class InitFromRepoRequest(BaseModel):
    canvas_id: str | None = None
    title: str | None = Field(default=None, min_length=1)
    mode: Literal["auto", "new", "existing"] = "auto"
    write_agent_guides: bool = False
    actor_id: str = "human"


class SyncDriftRequest(BaseModel):
    action: Literal["analyze", "refresh_fingerprints"] = "analyze"
    base_ref: str | None = None
    head_ref: str | None = None
    changed_files: list[str] | None = None
    node_ids: list[str] | None = None
    expected_rev: int | None = None
    expected_hashes: dict[str, str] | None = None
    expected_file_hashes: dict[str, str] | None = None
    mark_verified: bool = False
    actor_id: str = "human"


class CreateCanvasRequest(BaseModel):
    title: str = Field(min_length=1)
    description: str = ""
    canvas_id: str | None = None
    actor_id: str = "human"


class CreateSnapshotRequest(BaseModel):
    expected_rev: int | None = None
    commit_msg: str = Field(default="Milestone snapshot", min_length=1)
    actor_id: str = "human"


class UpsertNodeRequest(BaseModel):
    expected_rev: int
    node_id: str | None = None
    kind: NodeKind
    title: str = Field(min_length=1)
    content: str = ""
    source_ref: str | None = None
    status: NodeStatus = "active"
    progress: NodeProgress | None = None
    attachments: list[Attachment] | None = None
    metadata: dict[str, Any] | None = None
    actor_id: str = "human"


class AddAttachmentRequest(BaseModel):
    expected_rev: int
    attachment: Attachment
    actor_id: str = "human"


class CodePreviewRequest(BaseModel):
    uri: str = Field(min_length=1)
    line_start: int | None = None
    line_end: int | None = None
    expected_sha256: str | None = None


class EdgeItemRequest(BaseModel):
    src_ref: str
    dst_ref: str
    relation: EdgeRelation
    rationale: str = ""
    status: EdgeStatus = "active"


class LinkEdgesRequest(BaseModel):
    expected_rev: int
    edges: list[EdgeItemRequest] = Field(min_length=1)
    actor_id: str = "human"


class UpdateEdgeRequest(BaseModel):
    expected_rev: int
    relation: EdgeRelation | None = None
    rationale: str | None = None
    status: EdgeStatus | None = None
    actor_id: str = "human"


class ViewStateItem(BaseModel):
    node_id: str
    x: float
    y: float
    width: float | None = None
    height: float | None = None
    collapsed: bool = False
    pinned_by_user: bool = True
    pinned_to_context: bool | None = None
    color: str | None = None


class SaveViewStateRequest(BaseModel):
    items: list[ViewStateItem]
    actor_id: str = "human"


class PackCanvasRequest(BaseModel):
    expected_rev: int
    contract: CapsuleContract
    commit_msg: str = "pack_canvas"
    actor_id: str = "human"


class CompactSubcanvasRequest(BaseModel):
    node_ids: list[str] = Field(min_length=2)
    subcanvas_title: str | None = None
    purpose: str | None = None
    caveats: list[str] | None = None
    expected_rev: int | None = None
    actor_id: str = "human"


class ImportCapsuleRequest(BaseModel):
    expected_rev: int
    capsule_id: str
    node_id: str | None = None
    actor_id: str = "human"


class CompileContextRequest(BaseModel):
    query: str = ""
    token_budget: int = 1200
    enable_edges: bool = True
    enable_expansion_hints: bool = True
    enable_semantic: bool = True
    focused_node_ids: list[str] = Field(default_factory=list)
    pinned_node_ids: list[str] = Field(default_factory=list)
    include_proposed: bool = False
    use_cache: bool = True
    actor_id: str = "human"


class RouteCompileRequest(BaseModel):
    query: str = ""
    token_budget: int = 2000
    max_canvases: int = Field(default=2, ge=1, le=5)
    enable_edges: bool = True
    enable_expansion_hints: bool = True
    enable_semantic: bool = True
    include_proposed: bool = False
    actor_id: str = "human"


class ValidateCompositionRequest(BaseModel):
    coding_agent: Literal["codex", "claude"] | None = None
    enable_semantic_review: bool = False
    actor_id: str = "human"


class ProposeMemoryItemRequest(BaseModel):
    kind: NodeKind
    title: str = Field(min_length=1)
    content: str = ""
    source_ref: str | None = None
    progress: NodeProgress | None = None
    attachments: list[Attachment] = Field(default_factory=list)
    intent: Literal["auto", "create", "update", "supersede"] = "auto"
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProposeMemoryRequest(BaseModel):
    items: list[ProposeMemoryItemRequest] = Field(min_length=1)
    expected_rev: int | None = None
    actor_id: str = "human"


class ReviewProposalRequest(BaseModel):
    decision: Literal["accept", "reject"]
    expected_rev: int
    actor_id: str = "human"


class TraceImpactRequest(BaseModel):
    node_id: str | None = None
    include_source_canvas: bool = False
    actor_id: str = "human"


class ExpandCapsuleRequest(BaseModel):
    query: str = ""
    token_budget: int = 1200
    max_depth: int = 2
    via_canvas_id: str | None = None
    conflict_aware: bool = True
    actor_id: str = "human"


# Omitted fields retain their defaults. An explicit null model must survive
# exclude_none on PATCH as the session store's empty-string reset.
SessionModel = Annotated[str | None, AfterValidator(lambda value: value or "")]
SessionEffort = Annotated[str | None, AfterValidator(lambda value: value or None)]


class SessionCreate(BaseModel):
    provider_instance_id: ProviderInstanceId | None = None
    bot_id: str | None = None
    reasoning_effort: SessionEffort = None
    title: str = ""
    executor: CodingAgentId | None = Field(
        None, validation_alias=AliasChoices("executor", "coding_agent")
    )
    model: SessionModel = None
    bound_node_ids: list[str] = Field(default_factory=list)


class SessionPatch(BaseModel):
    provider_instance_id: ProviderInstanceId | None = None
    reasoning_effort: SessionEffort = None
    title: str | None = None
    executor: CodingAgentId | None = Field(
        None, validation_alias=AliasChoices("executor", "coding_agent")
    )
    model: SessionModel = None
    bound_node_ids: list[str] | None = None
    archived: bool | None = None


class DiscardCheckoutRequest(BaseModel):
    force: bool = Field(default=False, strict=True)


class CodingRunRequest(BaseModel):
    reset_context: bool = False
    provider_instance_id: ProviderInstanceId | None = None
    reasoning_effort: str | None = None
    prompt: str = Field(min_length=1)
    coding_agent: CodingAgentId | None = None
    execution_location: Literal["direct", "worktree"] = "direct"
    execution_mode: Literal["direct"] = Field(default="direct", exclude=True)
    transport: CodingTransport = "auto"
    permission_mode: PermissionMode | None = None
    allow_dangerous_auto: bool = False
    model: str | None = None
    session_id: str | None = Field(default=None, min_length=1)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=256)
    resume_session_id: str | None = Field(default=None, min_length=1)
    focused_node_id: str | None = None
    working_budget: int = Field(default=1600, ge=0)
    auto_sync_drift: bool | None = None
    attachments: list[ComposerAttachmentRef] = Field(default_factory=list)
    actor_id: str = "human"

    def launch_options(self):
        # Preserve the actor and other API defaults while inheriting only omitted overrides.
        return self.model_dump(exclude={"model", "reasoning_effort"} - self.model_fields_set)


class CodexSteerRequest(BaseModel):
    session_id: str = Field(min_length=1)
    turn_id: str = Field(min_length=1)
    text: str = Field(min_length=1, max_length=16000)


class ApproveToolRequest(BaseModel):
    approval_id: str = Field(min_length=1)
    approved: bool
    reason: str = Field(default="", max_length=2000)
    approve_all_in_run: bool = False


class AnswerQuestionRequest(BaseModel):
    attachments: list[ComposerAttachmentRef] = Field(default_factory=list)
    question_id: str = Field(min_length=1)
    answers: list[dict[str, Any]] = Field(default_factory=list)
    skipped: bool = False


class SearchCorpusRequest(BaseModel):
    query: str = Field(min_length=1)
    doc_ids: list[str] | None = None
    limit: int = 12
    mode: Literal["fts", "hybrid"] = "hybrid"


class SwitchBranchRequest(BaseModel):
    branch: str
    canvas_id: str | None = None
