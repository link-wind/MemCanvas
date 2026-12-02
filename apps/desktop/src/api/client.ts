import type { ServerConnection } from "../platform/bridge";
import type {
  AgentRunResult,
  CanvasDetailResponse,
  CanvasModel,
  CapsuleContract,
  CapsuleModel,
  CompiledContext,
  CorpusSearchHit,
  DiscoveredModel,
  DocumentModel,
  EdgeRelation,
  ExpandResult,
  NodeKind,
  ResolvedSourceRef,
  ServerEvent,
  WorkspaceInfo,
} from "./types";

export class MemCanvasApiClient {
  private conn: ServerConnection;

  constructor(conn: ServerConnection) {
    this.conn = conn;
  }

  private async request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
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
        const body = (await res.json()) as { message?: string; code?: string };
        detail = body.message ? `[${body.code || res.status}] ${body.message}` : detail;
      } catch {
        // ignore parse error
      }
      throw new Error(detail);
    }
    return (await res.json()) as T;
  }

  getWorkspace(): Promise<WorkspaceInfo> {
    return this.request("/api/workspace");
  }

  openWorkspace(workspaceDir: string): Promise<WorkspaceInfo> {
    return this.request("/api/workspace/open", {
      method: "POST",
      body: JSON.stringify({ workspace_dir: workspaceDir }),
    });
  }

  seedDemo(): Promise<{ status: string; default_canvas_id: string }> {
    return this.request("/api/demo/seed", { method: "POST" });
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

  getCanvasDetail(canvasId: string): Promise<CanvasDetailResponse> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}`);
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
    }
  ): Promise<{ working_rev: number }> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/nodes`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  linkEdge(
    canvasId: string,
    expectedRev: number,
    edge: { src_ref: string; dst_ref: string; relation: EdgeRelation; rationale?: string }
  ): Promise<{ working_rev: number }> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/edges`, {
      method: "POST",
      body: JSON.stringify({ expected_rev: expectedRev, edges: [edge] }),
    });
  }

  saveViewStates(
    canvasId: string,
    items: Array<{ node_id: string; x: number; y: number; pinned_by_user: boolean }>
  ): Promise<{ saved: number }> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/view-state`, {
      method: "PUT",
      body: JSON.stringify({ items }),
    });
  }

  listCapsules(): Promise<CapsuleModel[]> {
    return this.request("/api/capsules");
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

  importCapsule(
    canvasId: string,
    expectedRev: number,
    capsuleId: string
  ): Promise<{ working_rev: number }> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/import`, {
      method: "POST",
      body: JSON.stringify({ expected_rev: expectedRev, capsule_id: capsuleId }),
    });
  }

  compileContext(
    canvasId: string,
    query: string,
    tokenBudget: number
  ): Promise<CompiledContext> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/compile`, {
      method: "POST",
      body: JSON.stringify({ query, token_budget: tokenBudget }),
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

  listModels(provider = "magpie"): Promise<{ provider: string; models: DiscoveredModel[] }> {
    return this.request(`/api/models?provider=${encodeURIComponent(provider)}`);
  }

  listDocuments(): Promise<DocumentModel[]> {
    return this.request("/api/corpus/documents");
  }

  async uploadDocument(file: File): Promise<{ document: DocumentModel; chunk_count: number }> {
    const form = new FormData();
    form.append("file", file);
    const headers: Record<string, string> = {};
    if (this.conn.token) {
      headers.Authorization = `Bearer ${this.conn.token}`;
    }
    const res = await fetch(`${this.conn.baseUrl}/api/corpus/upload`, {
      method: "POST",
      headers,
      body: form,
    });
    if (!res.ok) {
      throw new Error(`上传失败 (HTTP ${res.status})`);
    }
    return (await res.json()) as { document: DocumentModel; chunk_count: number };
  }

  ingestArxiv(arxivId: string): Promise<{ document: DocumentModel; chunk_count: number }> {
    return this.request("/api/corpus/arxiv", {
      method: "POST",
      body: JSON.stringify({ arxiv_id: arxivId }),
    });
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

  runAgent(
    canvasId: string,
    payload: {
      prompt: string;
      model: string;
      provider?: string;
      reasoning_effort?: string | null;
      working_budget?: number;
      max_steps?: number;
    }
  ): Promise<AgentRunResult> {
    return this.request(`/api/canvases/${encodeURIComponent(canvasId)}/agent/run`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  connectEvents(onEvent: (ev: ServerEvent) => void, onStatus: (connected: boolean) => void): () => void {
    const wsBase = this.conn.baseUrl.replace(/^http/, "ws");
    const q = this.conn.token ? `?token=${encodeURIComponent(this.conn.token)}` : "";
    const ws = new WebSocket(`${wsBase}/ws/events${q}`);
    ws.onopen = () => onStatus(true);
    ws.onclose = () => onStatus(false);
    ws.onerror = () => onStatus(false);
    ws.onmessage = (evt) => {
      try {
        onEvent(JSON.parse(String(evt.data)) as ServerEvent);
      } catch {
        // ignore malformed frame
      }
    };
    return () => ws.close();
  }
}
