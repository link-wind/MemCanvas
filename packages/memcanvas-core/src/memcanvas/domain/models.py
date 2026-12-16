"""Core Pydantic domain models for MemCanvas.

Semantic state (Node, Edge, Canvas, Snapshot, Capsule) is intentionally decoupled
from visual canvas layout (NodeViewState).
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from memcanvas.domain.errors import InvalidReferenceError

UNIVERSAL_NODE_KINDS: tuple[str, ...] = (
    "module",
    "artifact",
    "reference",
    "decision",
    "evidence",
    "capsule",
)
NodeKind = Literal[
    "module",
    "artifact",
    "reference",
    "decision",
    "evidence",
    "capsule",
    "claim",
    "question",
]
NodeProgress = Literal["planned", "building", "verified", "blocked", "stale"]
NodeStatus = Literal["active", "proposed", "archived"]
AttachmentType = Literal["image", "html", "code_ref", "repo", "url", "doc"]
EdgeRelation = Literal[
    "supports",
    "contradicts",
    "qualifies",
    "depends_on",
    "implements",
    "references",
    "supersedes",
    "cites",
]
EdgeStatus = Literal["active", "proposed", "archived"]
ScopeRole = Literal["read", "write", "admin"]

_NODE_REF_PATTERN = re.compile(
    r"^(?P<canvas_id>[A-Za-z0-9_.-]+)@(?:(?P<head>HEAD)|v(?P<version>[1-9][0-9]*)):(?P<node_id>[A-Za-z0-9_.-]+)$"
)


def utc_now() -> datetime:
    return datetime.now(UTC)


class NodeRef(BaseModel):
    """Unified node address across HEAD working trees and immutable snapshots.

    Formats:
    - Immutable snapshot node: ``{canvas_id}@v{version}:{node_id}``
    - Working-tree node: ``{canvas_id}@HEAD:{node_id}``
    """

    model_config = ConfigDict(frozen=True)

    canvas_id: str
    node_id: str
    version: int | None = None

    @property
    def is_immutable(self) -> bool:
        return self.version is not None

    def to_uri(self) -> str:
        ver = f"v{self.version}" if self.version is not None else "HEAD"
        return f"{self.canvas_id}@{ver}:{self.node_id}"

    @classmethod
    def parse(cls, uri: str) -> NodeRef:
        match = _NODE_REF_PATTERN.match(uri.strip())
        if not match:
            raise InvalidReferenceError(
                f"Invalid NodeRef '{uri}'. Expected '<canvas_id>@HEAD:<node_id>' "
                "or '<canvas_id>@v<n>:<node_id>'",
                details={"uri": uri},
            )
        version_str = match.group("version")
        return cls(
            canvas_id=match.group("canvas_id"),
            node_id=match.group("node_id"),
            version=int(version_str) if version_str is not None else None,
        )

    def __str__(self) -> str:
        return self.to_uri()


class Attachment(BaseModel):
    """Multimodal payload attached to any node (hosted artifacts, local code refs, repos, docs)."""

    id: str = Field(default_factory=lambda: f"att_{uuid.uuid4().hex[:8]}")
    type: AttachmentType
    title: str = Field(min_length=1)
    uri: str = Field(min_length=1)
    mime_type: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    sha256: str | None = None
    excerpt: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class Node(BaseModel):
    id: str
    canvas_id: str
    kind: NodeKind
    title: str
    content: str = ""
    source_ref: str | None = None
    status: NodeStatus = "active"
    progress: NodeProgress | None = None
    attachments: list[Attachment] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class Edge(BaseModel):
    id: str
    canvas_id: str
    src_ref: str
    dst_ref: str
    relation: EdgeRelation
    status: EdgeStatus = "active"
    rationale: str = ""
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator("src_ref", "dst_ref")
    @classmethod
    def _validate_node_ref(cls, value: str) -> str:
        return NodeRef.parse(value).to_uri()


class Canvas(BaseModel):
    id: str
    title: str
    description: str = ""
    working_rev: int = 0
    latest_version: int = 0
    owner_scope: str = "default"
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class CanvasSnapshot(BaseModel):
    canvas_id: str
    version: int
    parent_version: int | None = None
    commit_msg: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    nodes: list[Node] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)


class ContractClaim(BaseModel):
    statement: str = Field(min_length=1)
    evidence_node_ids: list[str] = Field(default_factory=list)


class ContractCaveat(BaseModel):
    condition: str = Field(min_length=1)
    source_node_ids: list[str] = Field(default_factory=list)


class ContractAssumption(BaseModel):
    """Precondition assumed by a Capsule when composed into another Canvas."""

    statement: str = Field(min_length=1)
    domain: str | None = None
    key: str | None = None
    expected_value: str | None = None
    required: bool = False
    source_node_ids: list[str] = Field(default_factory=list)


class ContractConstraint(BaseModel):
    """Usage limit or invariant exported by a Capsule to downstream consumers."""

    statement: str = Field(min_length=1)
    domain: str | None = None
    key: str | None = None
    value: str | None = None
    severity: Literal["hard", "soft"] = "hard"
    source_node_ids: list[str] = Field(default_factory=list)


class CapsuleDependency(BaseModel):
    """Explicit upstream Capsule version dependency declared or inferred at pack time."""

    capsule_id: str
    source_canvas_id: str
    source_version: int
    reason: str = ""


class CapsuleContract(BaseModel):
    """Agent-authored interface contract submitted during ``pack_canvas``."""

    purpose: str = Field(min_length=1)
    key_claims: list[ContractClaim] = Field(default_factory=list)
    caveats_and_assumptions: list[ContractCaveat] = Field(default_factory=list)
    assumptions: list[ContractAssumption] = Field(default_factory=list)
    constraints: list[ContractConstraint] = Field(default_factory=list)
    dependencies: list[CapsuleDependency] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    exported_node_ids: list[str] = Field(default_factory=list)


class CompositionFinding(BaseModel):
    """Cross-capsule compatibility finding emitted by L1/L2/L3 CompositionValidator."""

    tier: Literal["L1", "L2", "L3"]
    code: str
    severity: Literal["warning", "error"] = "warning"
    message: str
    capsule_ids: list[str] = Field(default_factory=list)
    node_ids: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)


class LintWarning(BaseModel):
    code: str
    severity: Literal["warning", "error"] = "warning"
    message: str
    node_ids: list[str] = Field(default_factory=list)


class Capsule(BaseModel):
    id: str
    source_canvas_id: str
    source_version: int
    contract: CapsuleContract
    lint_warnings: list[LintWarning] = Field(default_factory=list)
    system_caveat_refs: list[str] = Field(default_factory=list)
    detail_index: dict[str, list[str]] = Field(default_factory=dict)
    node_stats: dict[str, int] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class CapsuleImport(BaseModel):
    target_canvas_id: str
    target_node_id: str
    capsule_id: str
    created_at: datetime = Field(default_factory=utc_now)


class ScopeGrant(BaseModel):
    agent_id: str
    canvas_id: str
    role: ScopeRole
    created_at: datetime = Field(default_factory=utc_now)


class NodeViewState(BaseModel):
    """Pure UI/layout state strictly isolated from semantic snapshots."""

    canvas_id: str
    node_id: str
    x: float = 0.0
    y: float = 0.0
    width: float | None = None
    height: float | None = None
    collapsed: bool = False
    pinned_by_user: bool = False
    pinned_to_context: bool = False
    color: str | None = None


DocSourceType = Literal["pdf", "arxiv", "markdown", "text"]


class Document(BaseModel):
    """Local ingested scientific paper or reference document in workspace corpus/."""

    id: str
    title: str
    authors: list[str] = Field(default_factory=list)
    source_type: DocSourceType = "markdown"
    source_uri: str = ""
    file_path: str = ""
    page_count: int = 1
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class DocChunk(BaseModel):
    """Indexed paragraph/section excerpt supporting clickable evidence provenance."""

    doc_id: str
    chunk_id: str
    page_no: int = 1
    section: str = ""
    text: str
    token_count: int = 0

    @property
    def source_ref(self) -> str:
        return f"{self.doc_id}#{self.chunk_id}"


class EventRecord(BaseModel):
    seq: int | None = None
    run_id: str | None = None
    event_type: str
    actor_id: str
    canvas_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    token_in: int = 0
    token_out: int = 0
    created_at: datetime = Field(default_factory=utc_now)


class ExpansionHint(BaseModel):
    capsule_id: str
    capsule_node_id: str
    matched_terms: list[str] = Field(default_factory=list)
    candidate_node_ids: list[str] = Field(default_factory=list)
    reason: str


class BudgetBucketUsage(BaseModel):
    """Per-stratum token allocation summary inside a CompilationReport."""

    bucket: Literal[
        "header_and_conflicts",
        "pinned",
        "caveats_and_conflicts",
        "decisions_and_modules",
        "capsules",
        "evidence_and_artifacts",
        "relations_and_hints",
    ]
    tokens: int = 0
    item_count: int = 0
    floor_tokens: int = 0


class NodeCompileDecision(BaseModel):
    """Auditable inclusion/omission decision for a single Canvas node."""

    node_ref: str
    node_id: str
    title: str
    kind: NodeKind
    bucket: str
    tokens: int
    score: float
    decision: Literal["included", "omitted"]
    reason: str


class RoutedCanvasScore(BaseModel):
    """Workspace-level routing attribution for a candidate Canvas."""

    canvas_id: str
    title: str
    score: float
    allocated_budget: int
    reason: str


class CompilationReport(BaseModel):
    """Structured audit report attached to every CompiledContext."""

    routed_canvases: list[RoutedCanvasScore] = Field(default_factory=list)
    buckets: list[BudgetBucketUsage] = Field(default_factory=list)
    node_decisions: list[NodeCompileDecision] = Field(default_factory=list)
    composition_findings: list[CompositionFinding] = Field(default_factory=list)
    cache_hit: bool = False


class CompiledContext(BaseModel):
    canvas_id: str
    token_budget: int
    estimated_tokens: int
    text: str
    included_refs: list[str] = Field(default_factory=list)
    omitted_refs: list[str] = Field(default_factory=list)
    expansion_hints: list[ExpansionHint] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    report: CompilationReport | None = None


class MemoryProposalMatch(BaseModel):
    """Similarity match against an existing active node during memory consolidation."""

    node_id: str
    title: str
    kind: NodeKind
    score: float
    match_reason: str


class MemoryProposalItem(BaseModel):
    """Single staged candidate item inside a MemoryProposal changeset."""

    staged_node_id: str
    kind: NodeKind
    title: str
    content: str = ""
    recommended_action: Literal["create", "update", "supersedes"]
    target_node_id: str | None = None
    staged_edge_id: str | None = None
    matches: list[MemoryProposalMatch] = Field(default_factory=list)


class MemoryProposal(BaseModel):
    """Staged proposed-memory changeset awaiting acceptance or rejection."""

    proposal_id: str
    canvas_id: str
    actor_id: str
    status: Literal["pending", "accepted", "rejected"] = "pending"
    working_rev: int
    items: list[MemoryProposalItem] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)


class MemoryMaintenanceFinding(BaseModel):
    """Zero-LLM memory hygiene diagnostic finding."""

    code: Literal[
        "UNARCHIVED_SUPERSEDED",
        "STALE_CODE_REF",
        "MISSING_CODE_REF",
        "OUTDATED_CAPSULE_IMPORT",
    ]
    severity: Literal["warning", "error"] = "warning"
    node_ids: list[str] = Field(default_factory=list)
    message: str
    suggested_action: str
    details: dict[str, Any] = Field(default_factory=dict)


class MemoryMaintenanceReport(BaseModel):
    """Deterministic hygiene audit report for a Canvas."""

    canvas_id: str
    working_rev: int
    finding_count: int = 0
    findings: list[MemoryMaintenanceFinding] = Field(default_factory=list)


class ExpandResult(BaseModel):
    capsule_id: str
    source_canvas_id: str
    source_version: int
    depth_reached: int
    token_budget: int
    estimated_tokens: int
    nodes: list[Node] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)
    omitted_node_ids: list[str] = Field(default_factory=list)
    visited_capsules: list[str] = Field(default_factory=list)
    unexpanded_nested_capsule_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
