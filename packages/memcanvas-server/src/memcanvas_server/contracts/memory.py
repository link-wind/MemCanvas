"""Wire projections for memory responses."""

from typing import Any, Literal, NotRequired, TypedDict

from .workspace import NodeKind


class CompositionFinding(TypedDict):
    tier: Literal["L1", "L2", "L3"]
    code: str
    severity: Literal["warning", "error"]
    message: str
    capsule_ids: list[str]
    node_ids: list[str]
    details: dict[str, Any]


type CompileBucketName = Literal[
    "header_and_conflicts",
    "pinned",
    "caveats_and_conflicts",
    "decisions_and_modules",
    "capsules",
    "evidence_and_artifacts",
    "relations_and_hints",
]


class BudgetBucketUsage(TypedDict):
    bucket: CompileBucketName
    tokens: int
    item_count: int
    floor_tokens: int


class NodeCompileDecision(TypedDict):
    node_ref: str
    node_id: str
    title: str
    kind: NodeKind
    bucket: str
    tokens: int
    score: float
    decision: Literal["included", "omitted"]
    reason: str


class RoutedCanvasScore(TypedDict):
    canvas_id: str
    title: str
    score: float
    allocated_budget: float
    reason: str


class ExpansionHintModel(TypedDict):
    capsule_id: str
    capsule_node_id: str
    matched_terms: list[str]
    candidate_node_ids: list[str]
    reason: str


class CompilationReport(TypedDict):
    routed_canvases: list[RoutedCanvasScore]
    buckets: list[BudgetBucketUsage]
    node_decisions: list[NodeCompileDecision]
    composition_findings: list[CompositionFinding]
    cache_hit: bool


class CompiledContextResponse(TypedDict):
    canvas_id: str
    token_budget: int
    estimated_tokens: int
    text: str
    included_refs: list[str]
    omitted_refs: list[str]
    expansion_hints: list[ExpansionHintModel]
    warnings: list[str]
    report: NotRequired[CompilationReport | None]


class ValidateCompositionResponse(TypedDict):
    canvas_id: str
    semantic_review_enabled: bool
    finding_count: int
    findings: list[CompositionFinding]


class MemoryProposalMatch(TypedDict):
    node_id: str
    title: str
    kind: NodeKind
    score: float
    match_reason: str


class MemoryProposalItem(TypedDict):
    staged_node_id: str
    kind: NodeKind
    title: str
    content: str
    recommended_action: Literal["create", "update", "supersedes"]
    target_node_id: str | None
    staged_edge_id: str | None
    matches: list[MemoryProposalMatch]


class MemoryProposal(TypedDict):
    proposal_id: str
    canvas_id: str
    actor_id: str
    status: Literal["pending", "accepted", "rejected"]
    working_rev: int
    items: list[MemoryProposalItem]
    created_at: str


class MemoryMaintenanceFinding(TypedDict):
    code: Literal[
        "UNARCHIVED_SUPERSEDED", "STALE_CODE_REF", "MISSING_CODE_REF", "OUTDATED_CAPSULE_IMPORT"
    ]
    severity: Literal["warning", "error"]
    node_ids: list[str]
    message: str
    suggested_action: str
    details: dict[str, Any]


class MemoryMaintenanceReport(TypedDict):
    canvas_id: str
    working_rev: int
    finding_count: int
    findings: list[MemoryMaintenanceFinding]


class ProposalList(TypedDict):
    canvas_id: str
    proposals: list[MemoryProposal]
