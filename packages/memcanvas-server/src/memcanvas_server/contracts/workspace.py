"""Wire projections for workspace responses."""

from typing import Any, Literal, NotRequired, TypedDict

type NodeKind = Literal[
    "module", "artifact", "reference", "decision", "evidence", "capsule", "claim", "question"
]


type NodeProgress = Literal["planned", "building", "verified", "blocked", "stale"]


type NodeZone = Literal["entry", "core", "external", "crosscutting"]


type AttachmentType = Literal["image", "html", "code_ref", "repo", "url", "doc"]


type EdgeRelation = Literal[
    "depends_on",
    "implements",
    "references",
    "supports",
    "qualifies",
    "contradicts",
    "supersedes",
    "cites",
]


class AttachmentModel(TypedDict):
    id: str
    type: AttachmentType
    title: str
    uri: str
    mime_type: NotRequired[str | None]
    line_start: NotRequired[int | None]
    line_end: NotRequired[int | None]
    sha256: NotRequired[str | None]
    excerpt: NotRequired[str]
    metadata: NotRequired[dict[str, Any]]


class WorkspaceArtifactItem(TypedDict):
    name: str
    uri: str
    type: AttachmentType
    mime_type: str
    size_bytes: int
    updated_at: str
    preview_url: str


class CodePreviewResponse(TypedDict):
    exists: bool
    resolved_path: str
    line_start: int
    line_end: int
    total_lines: int
    truncated: NotRequired[bool]
    content: str
    sha256: str | None
    drift_status: Literal["ok", "stale", "missing", "untracked"]


class CanvasLintFinding(TypedDict):
    code: str
    severity: Literal["info", "warning", "error"]
    node_id: str | None
    edge_id: NotRequired[str]
    attachment_id: NotRequired[str]
    uri: NotRequired[str]
    cited_node_id: NotRequired[str]
    capsule_id: NotRequired[str]
    source_canvas_id: NotRequired[str]
    current_version: NotRequired[int]
    latest_version: NotRequired[int]
    latest_capsule_id: NotRequired[str]
    message: str


class CompactionSuggestion(TypedDict):
    suggested_title: str
    anchor_node_id: str
    node_ids: list[str]
    node_titles: list[str]
    internal_edge_count: int
    boundary_edge_count: int
    reason: str


class CanvasLintResponse(TypedDict):
    canvas_id: str
    active_node_count: int
    active_edge_count: int
    risk_edge_count: int
    grounded_evidence_count: int
    stale_artifact_node_ids: list[str]
    compact_recommended: NotRequired[bool]
    compaction_suggestions: NotRequired[list[CompactionSuggestion]]
    finding_count: int
    findings: list[CanvasLintFinding]
    ready_to_pack: bool
    node_ids: list[str]


class HierarchyEdgeItem(TypedDict):
    container_canvas_id: str
    source_canvas_id: str
    capsule_id: str
    source_version: int
    target_node_id: str


class CanvasStatsItem(TypedDict):
    active_node_count: int
    capsule_node_count: int
    active_edge_count: int


class KnownWorkspaceItem(TypedDict):
    name: str
    workspace_dir: str


class RepoBindingConfig(TypedDict):
    root: str
    default_branch: str
    ignored_globs: list[str]
    preferred_coding_agent: str
    auto_sync_drift_after_code_run: bool


class RepoDirtyFile(TypedDict):
    path: str
    status: str
    previous_path: NotRequired[str]


class RepoStatusResponse(TypedDict):
    bound: bool
    repo: RepoBindingConfig | None
    repo_root: str | None
    is_git_repo: bool
    branch: str
    head_sha: str
    dirty_files: list[RepoDirtyFile]
    stale_code_ref_count: int
    missing_code_ref_count: int


class CanvasModel(TypedDict):
    id: str
    title: str
    description: str
    working_rev: int
    latest_version: int
    owner_scope: str
    created_at: str
    updated_at: str


class InitFromRepoResponseScanModulesItem(TypedDict):
    path: str
    entry_files: list[str]


class InitFromRepoResponseScan(TypedDict):
    manifests: list[str]
    documents: NotRequired[list[str]]
    language_counts: dict[str, int]
    modules: list[InitFromRepoResponseScanModulesItem]
    root_entry_files: list[str]
    scanned_file_count: int
    truncated: bool
    is_empty_project: bool


class InitFromRepoResponseCompaction(TypedDict):
    needs_compact: bool
    active_node_count: int
    non_capsule_node_count: int
    capsule_node_count: int
    threshold: int
    suggestions: list[CompactionSuggestion]


class InitFromRepoResponse(TypedDict):
    canvas_id: str
    canvas: CanvasModel
    working_rev: int
    effective_mode: Literal["new", "existing"]
    repo_root: str
    scan: InitFromRepoResponseScan
    seeded_node_ids: list[str]
    lint: CanvasLintResponse
    compaction: InitFromRepoResponseCompaction
    written_guides: list[str]
    suggested_onboarding_prompt: NotRequired[str]


class ImportRepoResponse(TypedDict):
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
    bound: NotRequired[bool]
    is_git_repo: NotRequired[bool]
    init: InitFromRepoResponse


class DriftItem(TypedDict):
    node_id: str
    node_title: str
    attachment_id: str
    title: str
    uri: str
    status: Literal["stale", "missing", "untracked"]
    expected_sha256: str | None
    current_sha256: str | None
    current_file_sha256: NotRequired[str | None]
    renamed_to: NotRequired[str]
    line_start: int | None
    line_end: int | None


class CodeImpact(TypedDict):
    node_id: str
    source_path: str
    dependent_path: str
    depth: int
    reason: str


class DriftImpactSummary(TypedDict):
    source_node_ids: list[str]
    affected_node_ids: list[str]
    affected_edge_ids: list[str]
    affected_canvas_ids: list[str]
    code_impact: NotRequired[list[CodeImpact]]


class DriftReport(TypedDict):
    canvas_id: str
    working_rev: int
    repo_bound: bool
    base_ref: NotRequired[str | None]
    head_ref: NotRequired[str | None]
    has_drift: bool
    stale_items: list[DriftItem]
    missing_items: list[DriftItem]
    untracked_items: list[DriftItem]
    impact: DriftImpactSummary
    tracked_dirty_files: list[RepoDirtyFile]
    untracked_repo_changes: list[RepoDirtyFile]
    diff_stat: str
    suggested_sync_prompt: str


class RefreshFingerprintsResponseHashMismatchesItem(TypedDict):
    node_id: str
    node_title: str
    attachment_id: str
    title: str
    uri: str
    expected_sha256: str | None
    current_sha256: str | None
    current_file_sha256: NotRequired[str | None]
    renamed_to: NotRequired[str]
    line_start: int | None
    line_end: int | None
    status: Literal["ok"] | Literal["stale", "missing", "untracked"]
    reviewed_sha256: str | None
    reviewed_file_sha256: str | None


class RefreshFingerprintsResponse(TypedDict):
    updated_node_ids: list[str]
    refreshed_attachment_count: int
    skipped_missing: list[DriftItem]
    hash_mismatches: NotRequired[list[RefreshFingerprintsResponseHashMismatchesItem]]
    working_rev: int


class WorkspaceInfo(TypedDict):
    project_id: NotRequired[str]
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


class WorkspaceTreeNodeSummary(TypedDict):
    id: str
    kind: NodeKind
    title: str
    progress: NotRequired[NodeProgress | None]
    capsule_id: NotRequired[str | None]
    attachment_count: int
    content: NotRequired[str]
    attachment_paths: NotRequired[list[str]]


class WorkspaceTreeEdgeSummary(TypedDict):
    id: str
    src_id: str
    dst_id: str
    relation: EdgeRelation


class WorkspaceTreeCanvas(TypedDict):
    id: str
    title: str
    description: str
    working_rev: int
    latest_version: int
    nodes: list[WorkspaceTreeNodeSummary]
    edges: list[WorkspaceTreeEdgeSummary]


class WorkspaceTreeResponse(TypedDict):
    workspace: WorkspaceInfo
    canvases: list[WorkspaceTreeCanvas]
