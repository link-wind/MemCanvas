"""Wire projections for canvas responses."""

from typing import Any, Literal, NotRequired, TypedDict

from .workspace import AttachmentModel, CanvasModel, EdgeRelation, NodeKind, NodeProgress, NodeZone


class SnapshotDiff(TypedDict):
    added_node_ids: list[str]
    modified_node_ids: list[str]
    removed_node_ids: list[str]


class CanvasSnapshotSummary(TypedDict):
    canvas_id: str
    version: int
    parent_version: int | None
    commit_msg: str
    created_at: str
    node_count: int
    edge_count: int
    diff: SnapshotDiff


class NodeModel(TypedDict):
    id: str
    canvas_id: str
    kind: NodeKind
    title: str
    content: str
    source_ref: str | None
    status: Literal["active", "proposed", "archived"]
    progress: NotRequired[NodeProgress | None]
    attachments: NotRequired[list[AttachmentModel]]
    metadata: dict[str, Any]


class EdgeModel(TypedDict):
    id: str
    canvas_id: str
    src_ref: str
    dst_ref: str
    relation: EdgeRelation
    status: Literal["active", "proposed", "archived"]
    rationale: str


class CanvasSnapshotDetail(TypedDict):
    canvas_id: str
    version: int
    parent_version: int | None
    commit_msg: str
    created_at: str
    nodes: list[NodeModel]
    edges: list[EdgeModel]
    diff: SnapshotDiff


class ViewStateModel(TypedDict):
    canvas_id: str
    node_id: str
    x: float
    y: float
    width: int | None
    height: int | None
    collapsed: bool
    pinned_by_user: bool
    pinned_to_context: NotRequired[bool]
    color: str | None


class LintWarning(TypedDict):
    code: str
    severity: Literal["warning", "error"]
    message: str
    node_ids: list[str]


class CapsulePreviewNode(TypedDict):
    id: str
    kind: NodeKind
    title: str
    content: str
    progress: NodeProgress | None
    zone: NodeZone | None
    extension_point: bool | str | None
    exported: bool
    attachment_count: int
    primary_code_ref: str | None


class CapsulePreviewEdge(TypedDict):
    id: str
    src_id: str
    dst_id: str
    relation: EdgeRelation
    rationale: str


class CapsulePreviewData(TypedDict):
    capsule_id: str
    source_canvas_id: str
    source_version: int
    node_count: int
    edge_count: int
    nodes: list[CapsulePreviewNode]
    edges: list[CapsulePreviewEdge]


class CapsuleContractConstraintsItem(TypedDict):
    statement: NotRequired[str]
    domain: NotRequired[str | None]
    key: NotRequired[str | None]
    value: NotRequired[str | None]
    severity: NotRequired[Literal["hard", "soft"]]
    source_node_ids: NotRequired[list[str]]


class CapsuleContractKeyClaimsItem(TypedDict):
    statement: str
    evidence_node_ids: list[str]


class CapsuleContractCaveatsAndAssumptionsItem(TypedDict):
    condition: str
    source_node_ids: list[str]


class CapsuleContract(TypedDict):
    constraints: NotRequired[list[CapsuleContractConstraintsItem]]
    purpose: str
    key_claims: list[CapsuleContractKeyClaimsItem]
    caveats_and_assumptions: list[CapsuleContractCaveatsAndAssumptionsItem]
    open_questions: list[str]
    exported_node_ids: list[str]


class CapsuleModel(TypedDict):
    id: str
    source_canvas_id: str
    source_version: int
    contract: CapsuleContract
    lint_warnings: list[LintWarning]
    system_caveat_refs: list[str]
    node_stats: dict[str, int]
    created_at: str


class CanvasDetailResponseImportsItem(TypedDict):
    target_canvas_id: str
    target_node_id: str
    capsule_id: str


class CanvasDetailResponse(TypedDict):
    canvas: CanvasModel
    nodes: list[NodeModel]
    edges: list[EdgeModel]
    imports: list[CanvasDetailResponseImportsItem]
    imported_capsules: dict[str, CapsuleModel]
    imported_capsule_previews: NotRequired[dict[str, CapsulePreviewData]]
    view_states: list[ViewStateModel]


class ExpandResult(TypedDict):
    capsule_id: str
    source_canvas_id: str
    source_version: int
    depth_reached: int
    token_budget: int
    estimated_tokens: int
    nodes: list[NodeModel]
    edges: list[EdgeModel]
    omitted_node_ids: list[str]
    visited_capsules: list[str]
    warnings: list[str]
