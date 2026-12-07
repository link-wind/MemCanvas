export type NodeKind =
  | "module"
  | "artifact"
  | "reference"
  | "decision"
  | "evidence"
  | "capsule"
  | "claim"
  | "question";
export type NodeProgress = "planned" | "building" | "verified" | "blocked" | "stale";
export type AttachmentType = "image" | "html" | "code_ref" | "repo" | "url" | "doc";
export type EdgeRelation =
  | "depends_on"
  | "implements"
  | "references"
  | "supports"
  | "qualifies"
  | "contradicts"
  | "supersedes"
  | "cites";

export interface AttachmentModel {
  id: string;
  type: AttachmentType;
  title: string;
  uri: string;
  mime_type?: string | null;
  line_start?: number | null;
  line_end?: number | null;
  sha256?: string | null;
  excerpt?: string;
  metadata?: Record<string, unknown>;
}

export interface WorkspaceArtifactItem {
  name: string;
  uri: string;
  type: AttachmentType;
  mime_type: string;
  size_bytes: number;
  updated_at: string;
  preview_url: string;
}

export interface CodePreviewResponse {
  exists: boolean;
  resolved_path: string;
  line_start: number;
  line_end: number;
  total_lines: number;
  truncated?: boolean;
  content: string;
  sha256: string | null;
  drift_status: "ok" | "stale" | "missing" | "untracked";
}

export interface CanvasLintFinding {
  code: string;
  severity: "info" | "warning" | "error";
  node_id: string | null;
  edge_id?: string;
  attachment_id?: string;
  uri?: string;
  cited_node_id?: string;
  capsule_id?: string;
  source_canvas_id?: string;
  current_version?: number;
  latest_version?: number;
  latest_capsule_id?: string;
  message: string;
}

export interface CompactionSuggestion {
  suggested_title: string;
  anchor_node_id: string;
  node_ids: string[];
  node_titles: string[];
  internal_edge_count: number;
  boundary_edge_count: number;
  reason: string;
}

export interface CanvasLintResponse {
  canvas_id: string;
  active_node_count: number;
  active_edge_count: number;
  risk_edge_count: number;
  grounded_evidence_count: number;
  stale_artifact_node_ids: string[];
  compact_recommended?: boolean;
  compaction_suggestions?: CompactionSuggestion[];
  finding_count: number;
  findings: CanvasLintFinding[];
  ready_to_pack: boolean;
  node_ids: string[];
}

export interface SkillTemplateModel {
  id: string;
  name: string;
  description: string;
  prompt_guidance: string;
  source: "builtin" | "workspace";
}

export interface HierarchyEdgeItem {
  container_canvas_id: string;
  source_canvas_id: string;
  capsule_id: string;
  source_version: number;
  target_node_id: string;
}

export interface CanvasStatsItem {
  active_node_count: number;
  capsule_node_count: number;
  active_edge_count: number;
}

export interface KnownWorkspaceItem {
  name: string;
  workspace_dir: string;
}

export interface RepoBindingConfig {
  root: string;
  default_branch: string;
  ignored_globs: string[];
  default_execution_mode: "direct" | "worktree";
  preferred_coding_agent: string;
  auto_sync_drift_after_code_run: boolean;
}

export interface BindRepoRequest {
  repo_root: string | null;
  default_execution_mode?: RepoBindingConfig["default_execution_mode"];
  preferred_coding_agent?: string;
  auto_sync_drift_after_code_run?: boolean;
  ignored_globs?: string[];
}

export interface RepoDirtyFile {
  path: string;
  status: string;
}

export interface RepoStatusResponse {
  bound: boolean;
  repo: RepoBindingConfig | null;
  repo_root: string | null;
  is_git_repo: boolean;
  branch: string;
  head_sha: string;
  dirty_files: RepoDirtyFile[];
  stale_code_ref_count: number;
  missing_code_ref_count: number;
}

export interface InitFromRepoRequest {
  canvas_id?: string | null;
  title?: string | null;
  mode?: "auto" | "new" | "existing";
  write_agent_guides?: boolean;
  actor_id?: string;
}

export interface InitFromRepoResponse {
  canvas_id: string;
  canvas: CanvasModel;
  working_rev: number;
  effective_mode: "new" | "existing";
  repo_root: string;
  scan: {
    manifests: string[];
    language_counts: Record<string, number>;
    modules: Array<{ path: string; entry_files: string[] }>;
    root_entry_files: string[];
    scanned_file_count: number;
    truncated: boolean;
    is_empty_project: boolean;
  };
  seeded_node_ids: string[];
  lint: CanvasLintResponse;
  compaction: {
    needs_compact: boolean;
    active_node_count: number;
    non_capsule_node_count: number;
    capsule_node_count: number;
    threshold: number;
    suggestions: CompactionSuggestion[];
  };
  written_guides: string[];
  suggested_onboarding_prompt?: string;
}

export interface ImportRepoRequest {
  repo_root: string;
  workspace_strategy?: "in_repo" | "central";
  mode?: "auto" | "new" | "existing";
  title?: string | null;
  write_agent_guides?: boolean;
  actor_id?: string;
}

export interface ImportRepoResponse extends WorkspaceInfo {
  init: InitFromRepoResponse;
}

export interface DriftItem {
  node_id: string;
  node_title: string;
  attachment_id: string;
  title: string;
  uri: string;
  status: "stale" | "missing" | "untracked";
  expected_sha256: string | null;
  current_sha256: string | null;
  line_start: number | null;
  line_end: number | null;
}

export interface DriftImpactSummary {
  source_node_ids: string[];
  affected_node_ids: string[];
  affected_edge_ids: string[];
  affected_canvas_ids: string[];
}

export interface DriftReport {
  canvas_id: string;
  working_rev: number;
  repo_bound: boolean;
  has_drift: boolean;
  stale_items: DriftItem[];
  missing_items: DriftItem[];
  untracked_items: DriftItem[];
  impact: DriftImpactSummary;
  tracked_dirty_files: RepoDirtyFile[];
  untracked_repo_changes: RepoDirtyFile[];
  diff_stat: string;
  suggested_sync_prompt: string;
}

export interface SyncDriftRequest {
  action: "analyze" | "refresh_fingerprints";
  node_ids?: string[] | null;
  expected_rev?: number | null;
  mark_verified?: boolean;
  actor_id?: string;
}

export interface RefreshFingerprintsResponse {
  updated_node_ids: string[];
  refreshed_attachment_count: number;
  skipped_missing: DriftItem[];
  working_rev: number;
}

export interface WorkspaceInfo {
  workspace_dir: string;
  name: string;
  canvas_count: number;
  capsule_count: number;
  hierarchy_edges?: HierarchyEdgeItem[];
  canvas_stats?: Record<string, CanvasStatsItem>;
  workspaces_root?: string;
  known_workspaces?: KnownWorkspaceItem[];
  repo?: RepoBindingConfig | null;
  repo_root?: string | null;
}

export interface WorkspaceTreeNodeSummary {
  id: string;
  kind: NodeKind;
  title: string;
  progress?: NodeProgress | null;
  capsule_id?: string | null;
  attachment_count: number;
}

export interface WorkspaceTreeEdgeSummary {
  id: string;
  src_id: string;
  dst_id: string;
  relation: EdgeRelation;
}

export interface WorkspaceTreeCanvas {
  id: string;
  title: string;
  description: string;
  working_rev: number;
  latest_version: number;
  nodes: WorkspaceTreeNodeSummary[];
  edges: WorkspaceTreeEdgeSummary[];
}

export interface WorkspaceTreeResponse {
  workspace: WorkspaceInfo;
  canvases: WorkspaceTreeCanvas[];
}

export interface CanvasModel {
  id: string;
  title: string;
  description: string;
  working_rev: number;
  latest_version: number;
  owner_scope: string;
  created_at: string;
  updated_at: string;
}

export interface NodeModel {
  id: string;
  canvas_id: string;
  kind: NodeKind;
  title: string;
  content: string;
  source_ref: string | null;
  status: "active" | "proposed" | "archived";
  progress?: NodeProgress | null;
  attachments?: AttachmentModel[];
  metadata: Record<string, unknown>;
}

export interface EdgeModel {
  id: string;
  canvas_id: string;
  src_ref: string;
  dst_ref: string;
  relation: EdgeRelation;
  status: "active" | "proposed" | "archived";
  rationale: string;
}

export interface ViewStateModel {
  canvas_id: string;
  node_id: string;
  x: number;
  y: number;
  width: number | null;
  height: number | null;
  collapsed: boolean;
  pinned_by_user: boolean;
  pinned_to_context?: boolean;
  color: string | null;
}

export interface LintWarning {
  code: string;
  severity: "warning" | "error";
  message: string;
  node_ids: string[];
}

export interface CapsuleContract {
  purpose: string;
  key_claims: Array<{ statement: string; evidence_node_ids: string[] }>;
  caveats_and_assumptions: Array<{ condition: string; source_node_ids: string[] }>;
  open_questions: string[];
  exported_node_ids: string[];
}

export interface CapsuleModel {
  id: string;
  source_canvas_id: string;
  source_version: number;
  contract: CapsuleContract;
  lint_warnings: LintWarning[];
  system_caveat_refs: string[];
  node_stats: Record<string, number>;
  created_at: string;
}

export interface CanvasDetailResponse {
  canvas: CanvasModel;
  nodes: NodeModel[];
  edges: EdgeModel[];
  imports: Array<{ target_canvas_id: string; target_node_id: string; capsule_id: string }>;
  imported_capsules: Record<string, CapsuleModel>;
  view_states: ViewStateModel[];
}

export interface ExpansionHint {
  capsule_id: string;
  capsule_node_id: string;
  matched_terms: string[];
  candidate_node_ids: string[];
  reason: string;
}

export interface CompiledContext {
  canvas_id: string;
  token_budget: number;
  estimated_tokens: number;
  text: string;
  included_refs: string[];
  omitted_refs: string[];
  expansion_hints: ExpansionHint[];
  warnings: string[];
}

export interface ExpandResult {
  capsule_id: string;
  source_canvas_id: string;
  source_version: number;
  depth_reached: number;
  token_budget: number;
  estimated_tokens: number;
  nodes: NodeModel[];
  edges: EdgeModel[];
  omitted_node_ids: string[];
  visited_capsules: string[];
  warnings: string[];
}

export type ProviderAdapter = "openai_compat" | "anthropic" | "gemini";

export interface ProviderInfo {
  name: string;
  adapter?: ProviderAdapter;
  base_url: string;
  configured: boolean;
  source: "builtin" | "custom";
  has_override_key: boolean;
}

export interface ProvidersResponse {
  default_provider: string;
  providers: ProviderInfo[];
}

export interface DiscoveredModel {
  id: string;
  display_name: string;
  tool_call: boolean;
  reasoning: boolean;
  reasoning_levels: string[];
}

export interface AgentTraceToolCall {
  call_id?: string;
  name: string;
  ok: boolean;
  status?: "running" | "ok" | "error";
  token_cost: number;
  duration_ms?: number;
  args: Record<string, unknown>;
  error?: string;
  summary?: Record<string, unknown>;
}

export type CodingAgentId = "claude" | "codex" | "agy" | "dsh" | "custom";
export type CodingExecutionMode = "direct" | "worktree";
export type CodingTransport = "auto" | "stream-json" | "acp";
export type WorktreeMergeStrategy = "ff-only" | "merge" | "squash";

export interface CodingAgentInfo {
  id: CodingAgentId;
  name: string;
  available: boolean;
  executable: string | null;
  version: string | null;
  supports_stream_json: boolean;
  supports_resume: boolean;
  supports_acp: boolean;
  description: string;
}

export interface CodingAgentsResponse {
  agents: CodingAgentInfo[];
  preferred_coding_agent: CodingAgentId;
  default_execution_mode: CodingExecutionMode;
}

export interface CodingRunRequest {
  prompt: string;
  coding_agent?: CodingAgentId | null;
  execution_mode?: CodingExecutionMode | null;
  transport?: CodingTransport;
  base_ref?: string | null;
  permission_mode?: "read-only" | "ask" | "auto";
  allow_dangerous_auto?: boolean;
  model?: string | null;
  session_id?: string | null;
  resume_session_id?: string | null;
  focused_node_id?: string | null;
  working_budget?: number;
  auto_sync_drift?: boolean | null;
  actor_id?: string;
}

export interface CodingCaveatItem {
  kind?: string;
  ref?: string;
  summary?: string;
  [key: string]: unknown;
}

export interface CodingSummary {
  coding_agent: CodingAgentId;
  execution_mode: CodingExecutionMode;
  transport?: CodingTransport;
  workdir: string;
  branch: string | null;
  base_ref: string | null;
  changed_files: string[];
  diff_stat: string;
  external_session_id: string | null;
  exit_code: number | null;
  stderr_tail: string;
  injected_caveats: CodingCaveatItem[];
  drift_report: DriftReport | { error: string } | null;
  worktree_run_id: string | null;
}

export interface ManagedWorktreeItem {
  run_id: string;
  execution_mode: CodingExecutionMode;
  repo_root: string;
  workdir: string;
  branch: string | null;
  base_ref: string | null;
  base_head: string | null;
  before_dirty_paths: string[];
  worktree_path: string | null;
  exists: boolean;
  dirty_count: number;
  ahead_count: number;
}

export interface CleanupWorktreeRequest {
  force?: boolean;
  delete_branch?: boolean;
}

export interface WorktreeMergePreview {
  run_id: string;
  source_branch: string | null;
  target_branch: string | null;
  can_merge: boolean;
  can_fast_forward: boolean;
  has_conflicts: boolean;
  conflict_files: string[];
  commits_ahead: number;
  commit_subjects: string[];
  changed_files: string[];
  diff_stat: string;
  uncommitted_in_worktree: boolean;
  worktree_dirty_files: string[];
  main_repo_dirty: boolean;
  main_dirty_files: string[];
  blocking_reasons: string[];
}

export interface WorktreeMergeRequest {
  strategy?: WorktreeMergeStrategy;
  commit_message?: string | null;
  cleanup_after?: boolean;
  delete_branch?: boolean;
  canvas_id?: string | null;
  auto_sync_drift?: boolean;
}

export interface WorktreeMergeResult {
  run_id: string;
  merged: boolean;
  strategy: WorktreeMergeStrategy;
  source_branch: string;
  target_branch: string;
  merge_commit: string | null;
  changed_files: string[];
  cleaned_up: boolean;
  branch_deleted: boolean;
  drift_report?: DriftReport | { error: string } | null;
}

export interface CodeSymbolDef {
  name: string;
  kind: string;
  file_path: string;
  line_start: number;
  line_end: number;
  parent: string | null;
}

export interface CodeSymbolsImpactResponse {
  repo_bound: boolean;
  repo_root: string | null;
  file_path: string | null;
  symbol_name: string | null;
  matched_symbols: CodeSymbolDef[];
  direct_imports: string[];
  direct_importers: string[];
  transitive_importers: string[];
  affected_files: string[];
  total_files_indexed: number;
  total_symbols: number;
  truncated: boolean;
}

export interface CostSummary {
  llm_calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  cache_hit_tokens: number;
  tool_calls: number;
  expand_calls: number;
  estimated_cost_usd: number;
  coding_summary?: CodingSummary | null;
}

export interface AgentRunResult {
  task_id: string;
  backend_name: string;
  final_answer: string;
  steps_taken: number;
  terminated_reason: string;
  cost: CostSummary;
  coding_summary?: CodingSummary | null;
  traces: Array<{
    step: number;
    compiled_tokens: number;
    expansion_hint_count: number;
    assistant_content?: string;
    tool_calls: AgentTraceToolCall[];
  }>;
}

export interface ServerEvent {
  seq?: number;
  event_type: string;
  actor_id?: string;
  canvas_id?: string | null;
  payload?: Record<string, unknown>;
}

export interface DocumentModel {
  id: string;
  title: string;
  authors: string[];
  source_type: "pdf" | "arxiv" | "markdown" | "text";
  source_uri: string;
  file_path: string;
  page_count: number;
  created_at: string;
}

export interface DocChunkModel {
  doc_id: string;
  chunk_id: string;
  page_no: number;
  section: string;
  text: string;
  token_count: number;
}

export interface CorpusSearchHit {
  document: DocumentModel;
  chunk: DocChunkModel;
  source_ref: string;
  score: number;
}

export interface ResolvedSourceRef {
  document: DocumentModel;
  target_chunk: DocChunkModel;
  context_chunks: DocChunkModel[];
}

export interface TraceImpactResult {
  source_canvas_id: string;
  source_node_id: string | null;
  source_node_ids?: string[];
  affected_node_ids: string[];
  affected_edge_ids: string[];
  affected_canvas_ids: string[];
  total_nodes: number;
  dormant_ratio: number;
}

export interface AgentRunRecord {
  id: string;
  createdAt: string;
  prompt: string;
  model: string;
  status?: string;
  mode?: "architect" | "code";
  result: AgentRunResult;
}

export interface AgentStreamEvent {
  run_id: string;
  event_type:
    | "run.started"
    | "step.started"
    | "llm.delta"
    | "llm.completed"
    | "tool.approval_required"
    | "tool.question_required"
    | "tool.called"
    | "tool.completed"
    | "run.completed"
    | "run.cancelled"
    | "run.failed";
  step: number;
  timestamp: string;
  payload: Record<string, unknown>;
}

export interface PendingApprovalItem {
  run_id: string;
  approval_id: string;
  call_id: string;
  name: string;
  args: Record<string, unknown>;
}

export interface AgentQuestionOption {
  label: string;
  description?: string;
  recommended?: boolean;
}

export interface AgentQuestionItem {
  question: string;
  multi_select?: boolean;
  options: AgentQuestionOption[];
}

export interface PendingQuestionItem {
  run_id: string;
  question_id: string;
  call_id: string;
  questions: AgentQuestionItem[];
}

export interface PersistedAgentRun {
  id: string;
  canvas_id: string;
  actor_id: string;
  model: string;
  prompt: string;
  status: string;
  config?: Record<string, unknown>;
  final_answer: string;
  steps_taken: number;
  terminated_reason: string;
  cost: AgentRunResult["cost"];
  traces: AgentRunResult["traces"];
  created_at: string;
  finished_at: string | null;
}

export type ToastTone = "info" | "success" | "error";

export interface ToastItem {
  id: string;
  message: string;
  tone: ToastTone;
}

export interface ConfigureProviderRequest {
  name: string;
  adapter?: ProviderAdapter;
  base_url?: string;
  api_key?: string;
  api_key_env?: string;
  clear_api_key?: boolean;
  persist?: boolean;
}

export interface PingProviderRequest {
  provider: string;
  model?: string;
  test_tool_call?: boolean;
}

export interface ProviderProbe {
  ok: boolean;
  provider: string;
  base_url: string;
  configured: boolean;
  model_count: number;
  sample_models: string[];
  latency_ms: number;
  tool_call_ok: boolean | null;
  resolved_model_id?: string;
  error: string | null;
}

export interface WorkspaceMemory {
  content: string;
  path: string;
  exists: boolean;
}

export interface SaveSkillRequest {
  slug?: string;
  name: string;
  description?: string;
  prompt_guidance: string;
}

export interface CodingPreferences {
  preferred_coding_agent: CodingAgentId;
  default_execution_mode: CodingExecutionMode;
  auto_sync_drift_after_code_run: boolean;
  cli_overrides: Partial<Record<CodingAgentId, string>>;
}

export interface CanvasMarkdownExport {
  canvas_id: string;
  filename: string;
  markdown: string;
  mermaid: string;
  node_count: number;
  edge_count: number;
}

export interface RestoreWorkspaceOptions {
  target_name?: string;
  overwrite_current?: boolean;
}

export interface RestoreWorkspaceResponse extends WorkspaceInfo {
  file_count: number;
  repo_binding_cleared?: boolean;
  cli_overrides_cleared?: boolean;
}
