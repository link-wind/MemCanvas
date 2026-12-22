import { vi } from "vitest";
import type { MemCanvasApiClient } from "../../../api/client";
import type {
  AgentModelCatalogEntry,
  AgentSession,
  CodingAgentInfo,
  RepoStatusResponse,
} from "../../../api/types";
import { useAgentThreadsStore } from "../../../stores/useAgentThreadsStore";
import { useCanvasStore } from "../../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";

export const baseSession: AgentSession = {
  id: "sess-1",
  canvas_id: "cvs-1",
  executor: "codex",
  title: "Coordinator",
  model: "gpt-5.4",
  reasoning_effort: "medium",
  archived: false,
  turn_count: 1,
  bound_node_ids: [],
  updated_at: "2026-12-21T00:00:00Z",
};

export const catalogEntries: AgentModelCatalogEntry[] = [
  {
    agent_id: "codex",
    available: true,
    source: "live",
    status: "ready",
    catalog_epoch: 1, revision: 1,
    supports_custom_model: true,
    updated_at: "2026-12-21T00:00:00Z",
    error: null,
    models: [
      {
        id: "gpt-5.4",
        label: "GPT-5.4",
        description: "Flagship reasoning",
        is_default: true,
        efforts: ["low", "medium", "high", "xhigh"],
        default_effort: "medium",
      },
      {
        id: "gpt-5.3-codex",
        label: "GPT-5.3 Codex",
        description: "Fast coding",
        is_default: false,
        efforts: ["low", "medium", "high"],
        default_effort: "medium",
      },
    ],
  },
  {
    agent_id: "claude",
    available: true,
    source: "live",
    status: "ready",
    catalog_epoch: 1, revision: 1,
    supports_custom_model: true,
    updated_at: "2026-12-21T00:00:00Z",
    error: null,
    models: [
      {
        id: "sonnet",
        label: "Claude Sonnet",
        description: "Balanced",
        is_default: true,
        efforts: ["low", "medium", "high"],
        default_effort: "medium",
      },
      {
        id: "opus",
        label: "Claude Opus",
        description: "Deep reasoning",
        is_default: false,
        efforts: ["low", "medium", "high", "max"],
        default_effort: "high",
      },
    ],
  },
];

export function setupWorkspace(overrides: Partial<MemCanvasApiClient> = {}) {
  const client = {
    getCodingCatalog: vi.fn().mockResolvedValue(catalogEntries),
    refreshCodingCatalog: vi.fn().mockResolvedValue([catalogEntries[0]]),
    getRepoFiles: vi.fn().mockResolvedValue({
      files: [
        { path: "src/app.py", size: 100 },
        { path: "src/queue.py", size: 200 },
      ],
    }),
    listQueuedTurns: vi.fn().mockResolvedValue([]),
    enqueueTurn: vi.fn().mockResolvedValue({ id: "q1", state: "queued" }),
    steerTurn: vi.fn().mockResolvedValue({ run_id: "run-1", turn_id: "turn-1", accepted: true }),
    cancelAgentRun: vi.fn().mockResolvedValue({ run_id: "run-1", cancelled: true }),
    updateSession: vi.fn().mockImplementation(async (_id, patch) => ({
      ...baseSession,
      ...patch,
    })),
    uploadComposerAttachment: vi.fn().mockImplementation(async (_cid: string, file: File) => ({
      id: `att_${Math.random().toString(16).slice(2, 18).padEnd(16, "0")}`,
      name: file.name,
      media_type: file.type || "application/octet-stream",
      size_bytes: file.size,
      kind: file.type.startsWith("image/") ? "image" : file.type.startsWith("text/") ? "text" : "file",
      line_count: file.type.startsWith("text/") ? 200 : null,
      preview_text: file.type.startsWith("text/") ? "line 1\nline 2" : null,
    })),
    deleteComposerAttachment: vi.fn().mockResolvedValue({ deleted: true }),
    composerAttachmentUrl: vi.fn().mockImplementation((cid: string, aid: string) => `/api/canvases/${cid}/composer-attachments/${aid}`),
    getRepoStatus: vi.fn().mockResolvedValue({ bound: true, is_git_repo: true, branch: "feat/composer", dirty_files: [] }),
    getCanvasDetail: vi.fn().mockResolvedValue({
      canvas: { id: baseSession.canvas_id, title: "Main", working_rev: 1, latest_version: 1 },
      nodes: [],
      edges: [],
      imports: [],
      imported_capsules: {},
      view_states: [],
    }),
    lintCanvas: vi.fn().mockResolvedValue({ issues: [] }),
    listSnapshots: vi.fn().mockResolvedValue({ snapshots: [] }),
    ...overrides,
  } as unknown as MemCanvasApiClient;

  useWorkspaceStore.setState({
    client,
    locale: "zh",
    repoStatus: {
      bound: true,
      is_git_repo: true,
      branch: "feat/composer",
      dirty_files: [{ path: "a.ts", status: "M", staged: false }],
    } as unknown as RepoStatusResponse,
    codingAgents: [
      {
        id: "codex",
        name: "Codex",
        available: true,
        supports_app_server: true,
        supports_model_override: true,
        supported_permissions: ["read-only", "ask", "auto"],
      } as CodingAgentInfo,
      {
        id: "claude",
        name: "Claude Code",
        available: true,
        supports_stream_json: true,
        supports_model_override: true,
        supported_permissions: ["read-only", "ask", "auto"],
      } as CodingAgentInfo,
    ],
  });
  useAgentThreadsStore.setState({
    sessionsById: { [baseSession.id]: baseSession },
    draftsBySession: {},
    queueBySession: {},
  });
  useCanvasStore.setState({
    activeCanvasId: baseSession.canvas_id,
    detail: {
      canvas: { id: baseSession.canvas_id, title: "Main", working_rev: 1, latest_version: 1 },
      nodes: [
        { id: "n1", title: "认证约束", kind: "decision", status: "active" },
        { id: "n2", title: "已归档旧节点", kind: "decision", status: "archived" },
      ],
      edges: [],
      imports: [],
      imported_capsules: {},
      view_states: [],
    } as unknown as ReturnType<typeof useCanvasStore.getState>["detail"],
  });
  return client;
}
