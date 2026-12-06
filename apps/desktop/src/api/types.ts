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
  attachment_id?: string;
  uri?: string;
  message: string;
}

export interface CanvasLintResponse {
  canvas_id: string;
  active_node_count: number;
  active_edge_count: number;
  risk_edge_count: number;
  grounded_evidence_count: number;
  stale_artifact_node_ids: string[];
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

export interface WorkspaceInfo {
  workspace_dir: string;
  name: string;
  canvas_count: number;
  capsule_count: number;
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
  status: "active" | "proposed";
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

export interface DiscoveredModel {
  id: string;
  display_name: string;
  tool_call: boolean;
  reasoning: boolean;
  reasoning_levels: string[];
}

export interface AgentRunResult {
  task_id: string;
  backend_name: string;
  final_answer: string;
  steps_taken: number;
  terminated_reason: string;
  cost: {
    llm_calls: number;
    prompt_tokens: number;
    completion_tokens: number;
    cache_hit_tokens: number;
    tool_calls: number;
    expand_calls: number;
    estimated_cost_usd: number;
  };
  traces: Array<{
    step: number;
    compiled_tokens: number;
    expansion_hint_count: number;
    tool_calls: Array<{ name: string; ok: boolean; token_cost: number; args: Record<string, unknown> }>;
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

export interface PersistedAgentRun {
  id: string;
  canvas_id: string;
  actor_id: string;
  model: string;
  prompt: string;
  status: string;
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
