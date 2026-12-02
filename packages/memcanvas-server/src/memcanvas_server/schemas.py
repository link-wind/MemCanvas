"""Request/Response Pydantic schemas for memcanvas-server REST API."""

from __future__ import annotations

from typing import Any

from memcanvas.domain.models import (
    CapsuleContract,
    EdgeRelation,
    NodeKind,
    NodeStatus,
)
from pydantic import BaseModel, Field


class OpenWorkspaceRequest(BaseModel):
    workspace_dir: str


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
    metadata: dict[str, Any] = Field(default_factory=dict)
    actor_id: str = "human"


class EdgeItemRequest(BaseModel):
    src_ref: str
    dst_ref: str
    relation: EdgeRelation
    rationale: str = ""


class LinkEdgesRequest(BaseModel):
    expected_rev: int
    edges: list[EdgeItemRequest] = Field(min_length=1)
    actor_id: str = "human"


class ViewStateItem(BaseModel):
    node_id: str
    x: float
    y: float
    width: float | None = None
    height: float | None = None
    collapsed: bool = False
    pinned_by_user: bool = True
    color: str | None = None


class SaveViewStateRequest(BaseModel):
    items: list[ViewStateItem]
    actor_id: str = "human"


class PackCanvasRequest(BaseModel):
    expected_rev: int
    contract: CapsuleContract
    commit_msg: str = "pack_canvas"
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
    model: str = "workbuddy/deepseek-v4.1-flash"
    reasoning_effort: str | None = "none"
    working_budget: int = 800
    max_steps: int = 6
    actor_id: str = "human"


class IngestArxivRequest(BaseModel):
    arxiv_id: str = Field(min_length=1)


class SearchCorpusRequest(BaseModel):
    query: str = Field(min_length=1)
    doc_ids: list[str] | None = None
    limit: int = 12
