"""Request/Response Pydantic schemas for memcanvas-server REST API."""

from __future__ import annotations

from typing import Any, Literal

from memcanvas.domain.models import (
    Attachment,
    CapsuleContract,
    EdgeRelation,
    EdgeStatus,
    NodeKind,
    NodeProgress,
    NodeStatus,
)
from memcanvas.runtime.gateway import ProviderAdapter
from pydantic import BaseModel, Field

from memcanvas_server.coding.adapters import CodingAgentId, CodingTransport, PermissionMode
from memcanvas_server.coding.worktree import ExecutionMode, MergeStrategy


class OpenWorkspaceRequest(BaseModel):
    workspace_dir: str


class ConfigureProviderRequest(BaseModel):
    name: str
    adapter: ProviderAdapter | None = None
    base_url: str | None = None
    api_key: str | None = Field(default=None, repr=False)
    api_key_env: str | None = None
    clear_api_key: bool = False
    persist: bool = False


class PingProviderRequest(BaseModel):
    provider: str
    model: str | None = None
    test_tool_call: bool = False


class UpdateMemoryRequest(BaseModel):
    content: str


class SaveSkillRequest(BaseModel):
    slug: str | None = None
    name: str
    description: str = ""
    prompt_guidance: str


class CodingPreferences(BaseModel):
    preferred_coding_agent: CodingAgentId = "claude"
    default_execution_mode: ExecutionMode = "direct"
    auto_sync_drift_after_code_run: bool = True
    cli_overrides: dict[str, str] = Field(default_factory=dict)


class UpdateCodingPreferencesRequest(BaseModel):
    preferred_coding_agent: CodingAgentId | None = None
    default_execution_mode: ExecutionMode | None = None
    auto_sync_drift_after_code_run: bool | None = None
    cli_overrides: dict[CodingAgentId, str] | None = None


class BindRepoRequest(BaseModel):
    repo_root: str | None = None
    default_execution_mode: Literal["direct", "worktree"] | None = None
    preferred_coding_agent: CodingAgentId | None = None
    auto_sync_drift_after_code_run: bool | None = None
    ignored_globs: list[str] | None = None


class ImportRepoRequest(BaseModel):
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
    node_ids: list[str] | None = None
    expected_rev: int | None = None
    mark_verified: bool = False
    actor_id: str = "human"


class CreateCanvasRequest(BaseModel):
    title: str = Field(min_length=1)
    description: str = ""
    canvas_id: str | None = None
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


class AgentRunRequest(BaseModel):
    prompt: str = Field(min_length=1)
    query: str | None = None
    provider: str = "magpie"
    model: str = "deepseek-v3.2"
    reasoning_effort: str | None = "none"
    working_budget: int = 2400
    max_steps: int = 32
    permission_mode: Literal["read-only", "ask", "auto"] = "auto"
    require_approval_for: list[str] = Field(default_factory=list)
    skill_id: str | None = None
    json_mode: bool = False
    include_history: bool = True
    history_since: str | None = None
    session_id: str | None = None
    focused_node_id: str | None = None
    enable_vision: bool = True
    actor_id: str = "human"


class CodingRunRequest(BaseModel):
    prompt: str = Field(min_length=1)
    coding_agent: CodingAgentId | None = None
    execution_mode: ExecutionMode | None = None
    transport: CodingTransport = "auto"
    base_ref: str | None = Field(default=None, min_length=1)
    permission_mode: PermissionMode = "ask"
    allow_dangerous_auto: bool = False
    model: str | None = None
    session_id: str | None = Field(default=None, min_length=1)
    resume_session_id: str | None = Field(default=None, min_length=1)
    focused_node_id: str | None = None
    working_budget: int = Field(default=1600, ge=0)
    auto_sync_drift: bool | None = None
    actor_id: str = "human"


class CleanupWorktreeRequest(BaseModel):
    force: bool = False
    delete_branch: bool = False


class MergeWorktreeRequest(BaseModel):
    strategy: MergeStrategy = "merge"
    commit_message: str | None = None
    cleanup_after: bool = False
    delete_branch: bool = False
    canvas_id: str | None = None
    auto_sync_drift: bool = True
    actor_id: str = "human"


class ApproveToolRequest(BaseModel):
    approval_id: str = Field(min_length=1)
    approved: bool
    reason: str = ""
    approve_all_in_run: bool = False


class AnswerQuestionRequest(BaseModel):
    question_id: str = Field(min_length=1)
    answers: list[dict[str, Any]] = Field(default_factory=list)
    skipped: bool = False


class IngestArxivRequest(BaseModel):
    arxiv_id: str = Field(min_length=1)


class SearchCorpusRequest(BaseModel):
    query: str = Field(min_length=1)
    doc_ids: list[str] | None = None
    limit: int = 12
    mode: Literal["fts", "hybrid"] = "hybrid"
