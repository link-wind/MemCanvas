import type { ServerConnection } from "../platform/bridge";
import type {
  AgentStreamEvent,
  AttachmentModel,
  BindRepoRequest,
  CanvasDetailResponse,
  CanvasLintResponse,
  CanvasModel,
  CanvasSnapshotDetail,
  CanvasSnapshotSummary,
  CanvasMarkdownExport,
  CapsuleContract,
  CapsuleModel,
  CodePreviewResponse,
  CodeSymbolsImpactResponse,
  CodingAgentsResponse,
  CodingPreferences,
  CompileContextRequest,
  CompiledContextResponse,
  ConfigureProviderRequest,
  CodingRunRequest,
  CorpusSearchHit,
  DiscoveredModel,
  DriftReport,
  EdgeModel,
  EdgeRelation,
  ExpandResult,
  ImportRepoRequest,
  ImportRepoResponse,
  InitFromRepoRequest,
  InitFromRepoResponse,
  MemoryMaintenanceReport,
  MemoryProposal,
  NodeKind,
  NodeModel,
  NodeProgress,
  PersistedAgentRun,
  ProvidersResponse,
  PingProviderRequest,
  ProviderInfo,
  ProviderProbe,
  RefreshFingerprintsResponse,
  RepoStatusResponse,
  ResolvedSourceRef,
  RestoreWorkspaceOptions,
  RestoreWorkspaceResponse,
  ServerEvent,
  SyncDriftRequest,
  TraceImpactResult,
  ValidateCompositionRequest,
  ValidateCompositionResponse,
  ViewStateModel,
  WorkspaceArtifactItem,
  WorkspaceInfo,
  WorkspaceMemory,
  WorkspaceTreeResponse,
} from "./types";

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

export class MemCanvasApiClient {
  private conn: ServerConnection;

  constructor(conn: ServerConnection) {
    this.conn = conn;
  }

  private async fetchResponse(path: string, init: RequestInit = {}): Promise<Response> {
    const headers: Record<string, string> = {
      ...(typeof init.body === "string" ? { "Content-Type": "application/json" } : {}),
      ...((init.headers as Record<string, string>) || {}),
    };
    if (this.conn.token) {
      headers.Authorization = `Bearer ${this.conn.token}`;
    }
    const res = await fetch(`${this.conn.baseUrl}${path}`, {
      ...init,
      headers,
    });
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const body = (await res.json()) as { message?: string; code?: string; detail?: string };
        detail = body.message
          ? `[${body.code || res.status}] ${body.message}`
          : typeof body.detail === "string" ? body.detail : detail;
      } catch {
        // ignore parse error
      }
      throw new ApiError(detail, res.status);
    }
    return res;
  }

  private async request<T>(path: string, init: RequestInit = {}): Promise<T> {
    return (await (await this.fetchResponse(path, init)).json()) as T;
  }

  getWorkspace(signal?: AbortSignal): Promise<WorkspaceInfo> {
    return this.request("/api/workspace", { signal });
  }

  async checkConnection(timeoutMs: number): Promise<WorkspaceInfo> {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), timeoutMs);
    try {
      return await this.getWorkspace(controller.signal);
    } finally {
      window.clearTimeout(timer);
    }
  }

  getWorkspaceTree(includeSearch = false): Promise<WorkspaceTreeResponse> {
    return this.request(`/api/workspace/tree${includeSearch ? "?include_search=true" : ""}`);
  }

  openWorkspace(workspaceDir: string): Promise<WorkspaceInfo> {
    return this.request("/api/workspace/open", {
      method: "POST",
      body: JSON.stringify({ workspace_dir: workspaceDir }),
    });
  }

  bindRepo(
    body: BindRepoRequest
  ): Promise<WorkspaceInfo & ({ bound: true; is_git_repo: boolean } | { bound: false })> {
    return this.request("/api/workspace/bind-repo", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  importRepo(body: ImportRepoRequest): Promise<ImportRepoResponse> {
    return this.request("/api/workspace/import-repo", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  listCodingAgents(): Promise<CodingAgentsResponse> {
    return this.request("/api/coding-agents");
  }

  getCodeSymbols(params?: {
    file_path?: string;
    symbol?: string;
    max_depth?: number;
  }): Promise<CodeSymbolsImpactResponse> {
    const query = new URLSearchParams();
    if (params?.file_path) query.set("file_path", params.file_path);
    if (params?.symbol) query.set("symbol", params.symbol);
    if (params?.max_depth !== undefined) query.set("max_depth", String(params.max_depth));
    const qs = query.toString();
    return this.request(`/api/workspace/code-symbols${qs ? `?${qs}` : ""}`);
  }

  getRepoStatus(canvasId?: string): Promise<RepoStatusResponse> {
    const query = canvasId ? `?canvas_id=${encodeURIComponent(canvasId)}` : "";
    return this.request(`/api/workspace/repo-status${query}`);
  }

  private artifactRawPath(uri: string): string {
    const cleaned = uri.replace(/^artifacts\//, "");
    return `/api/artifacts/raw/${cleaned.split("/").map(encodeURIComponent).join("/")}`;
  }

  artifactRawUrl(uri: string): string {
    const isImage = /\.(png|jpe?g|webp|gif|bmp|ico|svg)$/i.test(uri);
    const q = isImage && this.conn.token ? `?token=${encodeURIComponent(this.conn.token)}` : "";
    return `${this.conn.baseUrl}${this.artifactRawPath(uri)}${q}`;
  }

  async fetchArtifactText(uri: string): Promise<string> {
    return (await this.fetchResponse(this.artifactRawPath(uri))).text();
  }

  async fetchArtifactBlob(uri: string): Promise<Blob> {
    return (await this.fetchResponse(this.artifactRawPath(uri))).blob();
  }

  listArtifacts(): Promise<WorkspaceArtifactItem[]> {
    return this.request("/api/artifacts");
  }

  async uploadArtifact(file: File): Promise<
    WorkspaceArtifactItem & { title: string; sha256: string }
  > {
    const form = new FormData();
    form.append("file", file);
    const headers: Record<string, string> = {};
    if (this.conn.token) {
      headers.Authorization = `Bearer ${this.conn.token}`;
    }
    const res = await fetch(`${this.conn.baseUrl}/api/artifacts/upload`, {
      method: "POST",
      headers,
      body: form,
    });
    if (!res.ok) {
      throw new Error(`Artifact upload failed (HTTP ${res.status})`);
    }
    return (await res.json()) as WorkspaceArtifactItem & { title: string; sha256: string };
  }

  attachNodeArtifact(
    canvasId: string,
    nodeId: string,
    expectedRev: number,
    attachment: Omit<AttachmentModel, "id"> & { id?: string }
  ): Promise<{ node: NodeModel; attachment: AttachmentModel; working_rev: number }> {
    return this.request(
      `/api/canvases/${encodeURIComponent(canvasId)}/nodes/${encodeURIComponent(nodeId)}/attachments`,
      {
        method: "POST",
        body: JSON.stringify({ expected_rev: expectedRev, attachment }),
      }
    );
  }

  detachNodeArtifact(
    canvasId: string,
    nodeId: string,
    attachmentId: string,
    expectedRev: number
  ): Promise<{ node: NodeModel; working_rev: number }> {
    return this.request(
      `/api/canvases/${encodeURIComponent(canvasId)}/nodes/${encodeURIComponent(nodeId)}/attachments/${encodeURIComponent(attachmentId)}?expected_rev=${encodeURIComponent(String(expectedRev))}`,
      { method: "DELETE" }
    );
  }

  previewCodeAttachment(payload: {
    uri: string;
    line_start?: number | null;
    line_end?: number | null;
    expected_sha256?: string | null;
  }): Promise<CodePreviewResponse> {
    return this.request("/api/attachments/code-preview", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  lintCanvas(canvasId: string): Promise<CanvasLintResponse> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/lint`);
  }

  listCanvases(): Promise<CanvasModel[]> {
    return this.request("/api/canvases");
  }

  createCanvas(title: string, description = ""): Promise<CanvasModel> {
    return this.request("/api/canvases", {
      method: "POST",
      body: JSON.stringify({ title, description }),
    });
  }

  initFromRepo(body: InitFromRepoRequest): Promise<InitFromRepoResponse> {
    return this.request("/api/canvases/init-from-repo", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  syncDrift(canvasId: string, body: SyncDriftRequest & { action: "analyze" }): Promise<DriftReport>;
  syncDrift(
    canvasId: string,
    body: SyncDriftRequest & { action: "refresh_fingerprints" }
  ): Promise<RefreshFingerprintsResponse>;
  syncDrift(canvasId: string, body: SyncDriftRequest): Promise<DriftReport | RefreshFingerprintsResponse>;
  syncDrift(canvasId: string, body: SyncDriftRequest): Promise<DriftReport | RefreshFingerprintsResponse> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/sync-drift`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  deleteCanvas(
    canvasId: string
  ): Promise<{ deleted: boolean; canvas_id: string; title: string }> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}`, {
      method: "DELETE",
    });
  }

  getCanvasDetail(canvasId: string): Promise<CanvasDetailResponse> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}`);
  }

  listCanvasEvents(canvasId: string, sinceSeq = 0): Promise<ServerEvent[]> {
    return this.request(
      `/api/canvases/${encodeURIComponent(canvasId)}/events?since_seq=${encodeURIComponent(
        String(sinceSeq)
      )}`
    );
  }

  upsertNode(
    canvasId: string,
    payload: {
      expected_rev: number;
      node_id?: string;
      kind: NodeKind;
      title: string;
      content: string;
      source_ref?: string | null;
      status?: "active" | "proposed" | "archived";
      progress?: NodeProgress | null;
      attachments?: AttachmentModel[];
      metadata?: NodeModel["metadata"];
    }
  ): Promise<{ node: NodeModel; working_rev: number }> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/nodes`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  linkEdge(
    canvasId: string,
    expectedRev: number,
    edge: { src_ref: string; dst_ref: string; relation: EdgeRelation; rationale?: string; status?: EdgeModel["status"] }
  ): Promise<{ edges: EdgeModel[]; working_rev: number }> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/edges`, {
      method: "POST",
      body: JSON.stringify({ expected_rev: expectedRev, edges: [edge] }),
    });
  }

  updateEdge(
    canvasId: string,
    edgeId: string,
    payload: {
      expected_rev: number;
      relation?: EdgeRelation;
      rationale?: string;
      status?: "active" | "proposed" | "archived";
    }
  ): Promise<{ edge: EdgeModel; working_rev: number }> {
    return this.request(
      `/api/canvases/${encodeURIComponent(canvasId)}/edges/${encodeURIComponent(edgeId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      }
    );
  }

  deleteEdge(
    canvasId: string,
    edgeId: string,
    expectedRev: number
  ): Promise<{ edge: EdgeModel; working_rev: number }> {
    return this.request(
      `/api/canvases/${encodeURIComponent(canvasId)}/edges/${encodeURIComponent(edgeId)}?expected_rev=${encodeURIComponent(String(expectedRev))}`,
      { method: "DELETE" }
    );
  }

  saveViewStates(
    canvasId: string,
    items: Array<Pick<ViewStateModel, "node_id" | "x" | "y" | "pinned_by_user" | "pinned_to_context"> &
      Partial<Pick<ViewStateModel, "width" | "height" | "collapsed" | "color">>>
  ): Promise<{ saved: number }> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/view-state`, {
      method: "PUT",
      body: JSON.stringify({ items }),
    });
  }

  listCapsules(): Promise<CapsuleModel[]> {
    return this.request("/api/capsules");
  }

  listSnapshots(canvasId: string): Promise<CanvasSnapshotSummary[]> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/snapshots`);
  }

  getSnapshotDetail(canvasId: string, version: number): Promise<CanvasSnapshotDetail> {
    return this.request(
      `/api/canvases/${encodeURIComponent(canvasId)}/snapshots/${encodeURIComponent(String(version))}`
    );
  }

  createSnapshot(
    canvasId: string,
    commitMsg: string,
    expectedRev?: number
  ): Promise<{ snapshot: CanvasSnapshotSummary; working_rev: number }> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/snapshots`, {
      method: "POST",
      body: JSON.stringify({
        commit_msg: commitMsg,
        ...(expectedRev !== undefined ? { expected_rev: expectedRev } : {}),
      }),
    });
  }

  getCapsule(capsuleId: string): Promise<{
    capsule: CapsuleModel;
    snapshot: { nodes: NodeModel[] };
    caveat_titles?: Record<string, string>;
  }> {
    return this.request(`/api/capsules/${encodeURIComponent(capsuleId)}`);
  }

  packCanvas(
    canvasId: string,
    expectedRev: number,
    contract: CapsuleContract
  ): Promise<{ capsule: CapsuleModel; working_rev: number }> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/pack`, {
      method: "POST",
      body: JSON.stringify({ expected_rev: expectedRev, contract }),
    });
  }

  compactSubcanvas(
    canvasId: string,
    payload: {
      node_ids: string[];
      subcanvas_title?: string;
      purpose?: string;
      caveats?: string[];
      expected_rev?: number;
    }
  ): Promise<{
    source_canvas_id: string;
    working_rev: number;
    sub_canvas_id: string;
    sub_canvas_title: string;
    capsule_id: string;
    mount_node_id: string;
    mount_node_title: string;
    archived_node_ids: string[];
    internal_edge_count: number;
    rewired_edge_count: number;
  }> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/compact`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  importCapsule(
    canvasId: string,
    expectedRev: number,
    capsuleId: string,
    nodeId?: string
  ): Promise<{ node: NodeModel; working_rev: number }> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/import`, {
      method: "POST",
      body: JSON.stringify({
        expected_rev: expectedRev,
        capsule_id: capsuleId,
        ...(nodeId ? { node_id: nodeId } : {}),
      }),
    });
  }

  traceImpact(canvasId: string, nodeId?: string): Promise<TraceImpactResult> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/trace-impact`, {
      method: "POST",
      body: JSON.stringify({ node_id: nodeId ?? null }),
    });
  }

  expandCapsule(
    capsuleId: string,
    payload: { query?: string; token_budget?: number; max_depth?: number; via_canvas_id?: string }
  ): Promise<ExpandResult> {
    return this.request(`/api/capsules/${encodeURIComponent(capsuleId)}/expand`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  listProviders(): Promise<ProvidersResponse> {
    return this.request("/api/providers");
  }

  configureProvider(body: ConfigureProviderRequest): Promise<ProviderInfo> {
    return this.request("/api/providers/config", { method: "POST", body: JSON.stringify(body) });
  }

  pingProvider(body: PingProviderRequest): Promise<ProviderProbe> {
    return this.request("/api/providers/ping", { method: "POST", body: JSON.stringify(body) });
  }

  getWorkspaceMemory(): Promise<WorkspaceMemory> {
    return this.request("/api/workspace/memory");
  }

  updateWorkspaceMemory(content: string): Promise<Omit<WorkspaceMemory, "exists"> & { bytes: number }> {
    return this.request("/api/workspace/memory", { method: "PUT", body: JSON.stringify({ content }) });
  }

  getCodingPreferences(): Promise<CodingPreferences> {
    return this.request("/api/workspace/coding-preferences");
  }

  updateCodingPreferences(body: Partial<CodingPreferences>): Promise<CodingPreferences> {
    return this.request("/api/workspace/coding-preferences", { method: "PUT", body: JSON.stringify(body) });
  }

  exportCanvas(canvasId: string): Promise<CanvasMarkdownExport> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/export?format=markdown&download=false`);
  }

  async downloadWorkspaceBackup(): Promise<void> {
    const response = await this.fetchResponse("/api/workspace/backup");
    const filename = response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/i)?.[1];
    downloadBlob(await response.blob(), filename ?? "memcanvas_backup.zip");
  }

  restoreWorkspaceBackup(file: File, options: RestoreWorkspaceOptions = {}): Promise<RestoreWorkspaceResponse> {
    const body = new FormData();
    body.append("file", file);
    if (options.target_name) body.append("target_name", options.target_name);
    if (options.overwrite_current) body.append("overwrite_current", "true");
    return this.request("/api/workspace/restore", { method: "POST", body });
  }

  listModels(provider?: string): Promise<{ provider: string; models: DiscoveredModel[] }> {
    const query = provider ? `?provider=${encodeURIComponent(provider)}` : "";
    return this.request(`/api/models${query}`);
  }

  searchCorpus(query: string, limit = 10): Promise<{ hits: CorpusSearchHit[] }> {
    return this.request("/api/corpus/search", {
      method: "POST",
      body: JSON.stringify({ query, limit }),
    });
  }

  resolveSourceRef(sourceRef: string): Promise<ResolvedSourceRef> {
    return this.request(`/api/corpus/resolve?source_ref=${encodeURIComponent(sourceRef)}`);
  }

  async fetchCorpusDocument(docId: string): Promise<Blob> {
    const res = await this.fetchResponse(`/api/corpus/documents/${encodeURIComponent(docId)}/file`);
    return res.blob();
  }

  streamAgent(
    canvasId: string,
    payload: {
      prompt: string;
      model: string;
      provider?: string;
      reasoning_effort?: string | null;
      working_budget?: number;
      max_steps?: number;
      permission_mode?: "read-only" | "ask" | "auto";
      require_approval_for?: string[];
      include_history?: boolean;
      history_since?: string | null;
      session_id?: string | null;
      focused_node_id?: string | null;
    },
    onEvent: (ev: AgentStreamEvent) => void,
    signal?: AbortSignal
  ): Promise<void> {
    return this.streamRun(`/api/canvases/${encodeURIComponent(canvasId)}/agent/stream`, payload, onEvent, signal);
  }

  streamCodingAgent(
    canvasId: string,
    body: CodingRunRequest,
    onEvent: (ev: AgentStreamEvent) => void,
    signal?: AbortSignal
  ): Promise<void> {
    return this.streamRun(`/api/canvases/${encodeURIComponent(canvasId)}/coding/stream`, body, onEvent, signal);
  }

  private async streamRun(
    path: string,
    payload: object,
    onEvent: (ev: AgentStreamEvent) => void,
    signal?: AbortSignal
  ): Promise<void> {
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (this.conn.token) {
      headers.Authorization = `Bearer ${this.conn.token}`;
    }
    const res = await fetch(`${this.conn.baseUrl}${path}`, {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
      signal,
    });
    if (!res.ok || !res.body) {
      const error = await res.json().catch(() => null);
      const detail = error?.message ?? error?.detail;
      throw new Error(typeof detail === "string" ? detail : `Agent stream failed (HTTP ${res.status})`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const rawLine of lines) {
        const line = rawLine.trim();
        if (!line.startsWith("data:")) continue;
        const jsonStr = line.slice(5).trim();
        if (!jsonStr) continue;
        try {
          onEvent(JSON.parse(jsonStr) as AgentStreamEvent);
        } catch {
          // ignore malformed SSE frame
        }
      }
    }
  }

  listAgentRuns(canvasId: string, limit = 15): Promise<PersistedAgentRun[]> {
    return this.request(
      `/api/canvases/${encodeURIComponent(canvasId)}/agent/runs?limit=${encodeURIComponent(
        String(limit)
      )}`
    );
  }

  cancelAgentRun(runId: string): Promise<{ run_id: string; cancelled: boolean }> {
    return this.request(`/api/agent/runs/${encodeURIComponent(runId)}/cancel`, {
      method: "POST",
    });
  }

  approveAgentTool(
    runId: string,
    payload: {
      approval_id: string;
      approved: boolean;
      reason?: string;
      approve_all_in_run?: boolean;
    }
  ): Promise<{
    run_id: string;
    approval_id: string;
    approved: boolean;
    approve_all_in_run?: boolean;
  }> {
    return this.request(`/api/agent/runs/${encodeURIComponent(runId)}/approve`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  answerAgentQuestion(
    runId: string,
    payload: {
      question_id: string;
      answers: Array<{ question: string; selected: string[]; other_text?: string }>;
      skipped?: boolean;
    }
  ): Promise<{ run_id: string; question_id: string; skipped: boolean }> {
    return this.request(`/api/agent/runs/${encodeURIComponent(runId)}/answer`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  compileCanvasContext(
    canvasId: string,
    payload: CompileContextRequest
  ): Promise<CompiledContextResponse> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/compile`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  routeCompileWorkspace(
    payload: CompileContextRequest & { max_canvases?: number }
  ): Promise<CompiledContextResponse> {
    return this.request("/api/workspace/route-compile", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  validateCanvasComposition(
    canvasId: string,
    payload: ValidateCompositionRequest = {}
  ): Promise<ValidateCompositionResponse> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/validate-composition`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  listCanvasProposals(canvasId: string): Promise<{ canvas_id: string; proposals: MemoryProposal[] }> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/proposals`);
  }

  reviewCanvasProposal(
    canvasId: string,
    proposalId: string,
    payload: { decision: "accept" | "reject"; expected_rev: number; actor_id?: string }
  ): Promise<Record<string, unknown>> {
    return this.request(
      `/api/canvases/${encodeURIComponent(canvasId)}/proposals/${encodeURIComponent(proposalId)}/review`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  }

  getCanvasMaintenance(canvasId: string): Promise<MemoryMaintenanceReport> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/maintenance`);
  }

  /**
   * Connect to real-time WebSocket EventBus with exponential backoff reconnect
   * (1s -> 2s -> 4s -> 8s -> max 15s), since_seq resumption, and clean teardown.
   */
  connectEvents(
    onEvent: (ev: ServerEvent) => void,
    onStatus: (connected: boolean) => void,
    onReconnect?: () => void
  ): () => void {
    const wsBase = this.conn.baseUrl.replace(/^http/, "ws");

    let ws: WebSocket | null = null;
    let disposed = false;
    let hasConnectedOnce = false;
    let lastSeenSeq: number | null = null;
    let backoffMs = 1000;
    let reconnectTimer: number | null = null;
    let pingTimer: number | null = null;

    const buildWsUrl = (includeSinceSeq: boolean): string => {
      const params: string[] = [];
      if (this.conn.token) {
        params.push(`token=${encodeURIComponent(this.conn.token)}`);
      }
      if (includeSinceSeq && lastSeenSeq !== null) {
        params.push(`since_seq=${lastSeenSeq}`);
      }
      return `${wsBase}/ws/events${params.length ? `?${params.join("&")}` : ""}`;
    };

    const clearTimers = () => {
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      if (pingTimer !== null) {
        window.clearInterval(pingTimer);
        pingTimer = null;
      }
    };

    const connect = () => {
      if (disposed) return;
      ws = new WebSocket(buildWsUrl(hasConnectedOnce));

      ws.onopen = () => {
        if (disposed) return;
        const isReconnect = hasConnectedOnce;
        hasConnectedOnce = true;
        backoffMs = 1000;
        onStatus(true);
        if (isReconnect) {
          onReconnect?.();
        }
        pingTimer = window.setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send("ping");
          }
        }, 25000);
      };

      ws.onmessage = (evt) => {
        if (disposed) return;
        try {
          const parsed = JSON.parse(String(evt.data)) as ServerEvent;
          if (typeof parsed.seq === "number" && (lastSeenSeq === null || parsed.seq > lastSeenSeq)) {
            lastSeenSeq = parsed.seq;
          }
          if (parsed.event_type !== "pong") {
            onEvent(parsed);
          }
        } catch {
          // ignore malformed frame
        }
      };

      ws.onerror = () => {
        if (!disposed) onStatus(false);
      };

      ws.onclose = () => {
        clearTimers();
        if (!disposed) {
          onStatus(false);
          const delay = backoffMs;
          backoffMs = Math.min(15000, backoffMs * 2);
          reconnectTimer = window.setTimeout(connect, delay);
        }
      };
    };

    connect();

    return () => {
      disposed = true;
      clearTimers();
      ws?.close();
    };
  }
}

export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  try {
    link.click();
  } finally {
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
