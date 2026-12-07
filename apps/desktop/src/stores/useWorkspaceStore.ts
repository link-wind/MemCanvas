import { create } from "zustand";

import { MemCanvasApiClient } from "../api/client";
import type {
  BindRepoRequest,
  CanvasMarkdownExport,
  CanvasModel,
  CapsuleModel,
  CleanupWorktreeRequest,
  CodingAgentId,
  CodingAgentInfo,
  CodingExecutionMode,
  DiscoveredModel,
  ImportRepoRequest,
  ImportRepoResponse,
  InitFromRepoRequest,
  InitFromRepoResponse,
  ManagedWorktreeItem,
  ProviderInfo,
  RepoStatusResponse,
  RestoreWorkspaceOptions,
  RestoreWorkspaceResponse,
  ToastItem,
  ToastTone,
  WorkspaceArtifactItem,
  WorkspaceInfo,
  WorktreeMergeRequest,
  WorktreeMergeResult,
} from "../api/types";
import type { Locale } from "../i18n/translations";
import { buildCanvasHierarchyTree } from "../components/canvasHierarchy";
import { getSecret, getServerConnection, isTauriRuntime, restartSidecar } from "../platform/bridge";
import { useCanvasStore } from "./useCanvasStore";

export const SINGLE_SIDEBAR_WIDTH = 1180;
const narrowWindow = () => typeof window !== "undefined" && window.innerWidth < SINGLE_SIDEBAR_WIDTH;

interface WorkspaceState {
  client: MemCanvasApiClient | null;
  runtimeMode: "tauri" | "web";
  wsConnected: boolean;
  connectionState: "connecting" | "ready" | "connectionError";
  connectionError: string | null;
  workspace: WorkspaceInfo | null;
  repoStatus: RepoStatusResponse | null;
  canvases: CanvasModel[];
  capsules: CapsuleModel[];
  artifacts: WorkspaceArtifactItem[];
  providers: ProviderInfo[];
  selectedProvider: string;
  models: DiscoveredModel[];
  codingAgents: CodingAgentInfo[];
  discoveringCodingAgents: boolean;
  preferredCodingAgent: CodingAgentId;
  defaultExecutionMode: CodingExecutionMode;
  worktrees: ManagedWorktreeItem[];
  locale: Locale;
  leftSidebarOpen: boolean;
  leftTab: "canvases" | "assets";
  rightSidebarOpen: boolean;
  showMiniMap: boolean;
  toasts: ToastItem[];

  setWsConnected: (connected: boolean, api: MemCanvasApiClient) => void;
  syncSidebarWidth: () => void;
  toggleLocale: () => void;
  toggleLeftSidebar: () => void;
  setLeftSidebarOpen: (open: boolean) => void;
  setLeftTab: (tab: "canvases" | "assets") => void;
  toggleRightSidebar: () => void;
  setRightSidebarOpen: (open: boolean) => void;
  toggleMiniMap: () => void;
  pushToast: (message: string, tone?: ToastTone) => void;
  dismissToast: (id: string) => void;
  selectProvider: (provider: string) => Promise<void>;
  bootstrap: (restart?: boolean) => Promise<MemCanvasApiClient | null>;
  refreshWorkspaceLists: (apiOverride?: MemCanvasApiClient) => Promise<CanvasModel[]>;
  refreshRepoStatus: (canvasId?: string) => Promise<void>;
  refreshProviders: () => Promise<void>;
  exportActiveCanvasMarkdown: (canvasId: string) => Promise<CanvasMarkdownExport>;
  backupWorkspace: () => Promise<void>;
  restoreWorkspace: (file: File, opts?: RestoreWorkspaceOptions) => Promise<RestoreWorkspaceResponse>;
  refreshCodingAgents: (force?: boolean) => Promise<void>;
  refreshWorktrees: () => Promise<void>;
  cleanupWorktree: (runId: string, opts?: CleanupWorktreeRequest) => Promise<void>;
  mergeWorktree: (runId: string, opts?: WorktreeMergeRequest) => Promise<WorktreeMergeResult | null>;
  bindRepo: (body: BindRepoRequest) => Promise<void>;
  importRepo: (body: ImportRepoRequest) => Promise<ImportRepoResponse | null>;
  initFromRepo: (body: InitFromRepoRequest) => Promise<InitFromRepoResponse | null>;
  openWorkspaceDir: (dir: string) => Promise<CanvasModel[]>;
  createCanvas: (title: string, description?: string) => Promise<CanvasModel | null>;
}

const toastTimers = new Map<string, number>();
let workspaceListsRequestSeq = 0;
let providerRequestSeq = 0;
let modelRequestSeq = 0;
let pendingConnection: Promise<MemCanvasApiClient | null> | null = null;
let pendingProbe: MemCanvasApiClient | null = null;
let automaticRecoveryAvailable = true;

export function rootCanvasId(canvases: CanvasModel[], workspace: WorkspaceInfo | null): string | null {
  return buildCanvasHierarchyTree(canvases, workspace?.hierarchy_edges)[0]?.canvas.id ?? null;
}
let repoStatusRequestSeq = 0;
let codingAgentsRequestSeq = 0;
let pendingCodingAgents: {
  client: MemCanvasApiClient;
  workspaceDir?: string;
  repoRoot?: string | null;
  promise: Promise<void>;
} | null = null;
let worktreesRequestSeq = 0;

export const useWorkspaceStore = create<WorkspaceState>((set, get) => ({
  client: null,
  runtimeMode: "web",
  wsConnected: false,
  connectionState: "connecting",
  connectionError: null,
  workspace: null,
  repoStatus: null,
  canvases: [],
  capsules: [],
  artifacts: [],
  providers: [],
  selectedProvider: "magpie",
  models: [],
  codingAgents: [],
  discoveringCodingAgents: false,
  preferredCodingAgent: "claude",
  defaultExecutionMode: "direct",
  worktrees: [],
  locale: "zh",
  leftSidebarOpen: true,
  leftTab: "canvases",
  rightSidebarOpen: true,
  showMiniMap: false,
  toasts: [],

  setWsConnected: (wsConnected, api) => {
    if (get().client !== api) return;
    set({ wsConnected });
    if (wsConnected) {
      automaticRecoveryAvailable = true;
      return;
    }
    if (pendingProbe === api) return;
    pendingProbe = api;
    void api.checkConnection(2000).catch((err: unknown) => {
      const state = get();
      if (state.client !== api || state.wsConnected || state.connectionState !== "ready") return;
      if (state.runtimeMode === "tauri" && automaticRecoveryAvailable) {
        automaticRecoveryAvailable = false;
        void state.bootstrap(true);
      } else {
        set({
          client: null,
          connectionState: "connectionError",
          connectionError: err instanceof Error ? err.message : String(err),
        });
      }
    }).finally(() => {
      if (pendingProbe === api) pendingProbe = null;
    });
  },

  syncSidebarWidth: () => {
    if (narrowWindow() && get().leftSidebarOpen && get().rightSidebarOpen) {
      set({ leftSidebarOpen: false });
    }
  },

  toggleLocale: () =>
    set((state) => ({
      locale: state.locale === "zh" ? "en" : "zh",
    })),

  toggleLeftSidebar: () => get().setLeftSidebarOpen(!get().leftSidebarOpen),

  setLeftSidebarOpen: (leftSidebarOpen) => set({
    leftSidebarOpen,
    ...(leftSidebarOpen && narrowWindow() ? { rightSidebarOpen: false } : {}),
  }),

  setLeftTab: (leftTab) => set({ leftTab }),

  toggleRightSidebar: () => get().setRightSidebarOpen(!get().rightSidebarOpen),

  setRightSidebarOpen: (rightSidebarOpen) => set({
    rightSidebarOpen,
    ...(rightSidebarOpen && narrowWindow() ? { leftSidebarOpen: false } : {}),
  }),

  toggleMiniMap: () => set((state) => ({ showMiniMap: !state.showMiniMap })),

  pushToast: (message, tone = "info") => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    set((state) => ({
      toasts: [...state.toasts.slice(-3), { id, message, tone }],
    }));
    const timer = window.setTimeout(() => {
      toastTimers.delete(id);
      set((state) => ({
        toasts: state.toasts.filter((t) => t.id !== id),
      }));
    }, tone === "error" ? 5000 : 2800);
    toastTimers.set(id, timer);
  },

  dismissToast: (id) => {
    const timer = toastTimers.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      toastTimers.delete(id);
    }
    set((state) => ({
      toasts: state.toasts.filter((t) => t.id !== id),
    }));
  },

  selectProvider: async (provider) => {
    set({ selectedProvider: provider, models: [] });
    const api = get().client;
    const seq = ++modelRequestSeq;
    if (!api) return;
    try {
      const res = await api.listModels(provider);
      if (get().client === api && seq === modelRequestSeq) {
        set({ models: res.models });
      }
    } catch {
      // Provider may be offline or require API key; keep empty model list gracefully.
    }
  },

  bootstrap: (restart = false) => {
    if (pendingConnection) return pendingConnection;
    const { workspace } = get();
    const lastCanvasId = useCanvasStore.getState().activeCanvasId;
    set({ client: null, wsConnected: false, connectionState: "connecting", connectionError: null });
    const connect = async () => {
      try {
        const conn = await (restart ? restartSidecar() : getServerConnection());
        const api = new MemCanvasApiClient(conn);
        const initialWorkspace = await api.checkConnection(8000);
        if (restart && workspace && initialWorkspace.workspace_dir !== workspace.workspace_dir) {
          await api.openWorkspace(workspace.workspace_dir);
        }
        set({ client: api, runtimeMode: conn.mode });
        const canvases = await get().refreshWorkspaceLists(api);
        const currentWorkspace = get().workspace;
        const canvasId = currentWorkspace?.workspace_dir === workspace?.workspace_dir &&
          canvases.some((canvas) => canvas.id === lastCanvasId)
          ? lastCanvasId
          : rootCanvasId(canvases, currentWorkspace);
        const canvas = useCanvasStore.getState();
        canvas.resetEventSeq();
        await canvas.selectCanvas(canvasId);
        try {
          const initial = await api.listProviders();
          const synced = isTauriRuntime() && (await Promise.all(initial.providers.map(async (provider) => {
            if (provider.has_override_key) return false;
            try {
              const secret = await getSecret(`provider_api_key:${provider.name}`);
              if (!secret?.trim() || get().client !== api) return false;
              await api.configureProvider({ name: provider.name, api_key: secret, persist: false });
              return true;
            } catch {
              return false;
            }
          }))).some(Boolean);
          const result = synced ? await api.listProviders().catch(() => initial) : initial;
          if (get().client === api) {
            set({ providers: result.providers });
            void get().selectProvider(result.default_provider || "magpie");
          }
        } catch {
          if (get().client === api) void get().selectProvider("magpie");
        }
        set({ connectionState: "ready" });
        return api;
      } catch (err) {
        set({
          client: null,
          connectionState: "connectionError",
          connectionError: err instanceof Error ? err.message : String(err),
        });
        return null;
      }
    };
    pendingConnection = connect().finally(() => { pendingConnection = null; });
    return pendingConnection;
  },

  refreshWorkspaceLists: async (apiOverride) => {
    const api = apiOverride || get().client;
    if (!api) return [];
    const requestSeq = ++workspaceListsRequestSeq;
    const [workspace, canvases, capsules, artifacts] = await Promise.all([
      api.getWorkspace(),
      api.listCanvases(),
      api.listCapsules(),
      api.listArtifacts().catch(() => []),
    ]);
    if (requestSeq !== workspaceListsRequestSeq || get().client !== api) return canvases;
    const previous = get().workspace;
    const sameWorkspace = workspace.workspace_dir === previous?.workspace_dir;
    if (previous && !sameWorkspace) {
      void useCanvasStore.getState().reset();
    }
    set({
      workspace,
      canvases,
      capsules,
      artifacts,
      ...(sameWorkspace ? {} : { worktrees: [], codingAgents: [] }),
      repoStatus: sameWorkspace && workspace.repo_root === previous?.repo_root
        ? get().repoStatus
        : null,
    });
    const activeCanvasId = useCanvasStore.getState().activeCanvasId;
    const scopedCanvasId = sameWorkspace && canvases.some((canvas) => canvas.id === activeCanvasId)
      ? activeCanvasId ?? undefined
      : undefined;
    void get().refreshCodingAgents();
    void get().refreshWorktrees();
    await get().refreshRepoStatus(scopedCanvasId);
    return canvases;
  },

  refreshRepoStatus: async (canvasId) => {
    const { client, workspace } = get();
    if (!client) return;
    const requestSeq = ++repoStatusRequestSeq;
    let repoStatus: RepoStatusResponse | null = null;
    try {
      repoStatus = await client.getRepoStatus(canvasId);
    } catch {
      // Workspace lists can still load when repo status is unavailable.
    }
    const current = get();
    if (
      requestSeq === repoStatusRequestSeq &&
      client === current.client &&
      workspace?.workspace_dir === current.workspace?.workspace_dir &&
      workspace?.repo_root === current.workspace?.repo_root &&
      (!canvasId || canvasId === useCanvasStore.getState().activeCanvasId)
    ) {
      set({ repoStatus });
    }
  },

  refreshProviders: async () => {
    const { client } = get();
    if (!client) return;
    const seq = ++providerRequestSeq;
    const result = await client.listProviders();
    if (get().client !== client || seq !== providerRequestSeq) return;
    const current = get().selectedProvider;
    set({ providers: result.providers });
    void get().selectProvider(result.providers.some((p) => p.name === current)
      ? current
      : result.default_provider);
  },

  exportActiveCanvasMarkdown: async (canvasId) => {
    const { client } = get();
    if (!client) throw new Error(get().locale === "zh" ? "服务尚未连接" : "Server unavailable");
    return client.exportCanvas(canvasId);
  },

  backupWorkspace: async () => {
    const { client } = get();
    if (!client) throw new Error(get().locale === "zh" ? "服务尚未连接" : "Server unavailable");
    await client.downloadWorkspaceBackup();
  },

  restoreWorkspace: async (file, opts) => {
    const { client } = get();
    if (!client) throw new Error(get().locale === "zh" ? "服务尚未连接" : "Server unavailable");
    const restored = await client.restoreWorkspaceBackup(file, opts);
    if (get().client === client) {
      const canvas = useCanvasStore.getState();
      await canvas.reset();
      const canvases = await get().refreshWorkspaceLists(client);
      const workspace = get().workspace;
      if (workspace?.workspace_dir === restored.workspace_dir) {
        await canvas.selectCanvas(rootCanvasId(canvases, workspace));
        void get().refreshCodingAgents(true);
      }
    }
    return restored;
  },

  refreshCodingAgents: async (force = false) => {
    const { client, workspace } = get();
    if (!client) return;
    const workspaceDir = workspace?.workspace_dir;
    const repoRoot = workspace?.repo_root;
    if (
      !force && pendingCodingAgents?.client === client &&
      pendingCodingAgents.workspaceDir === workspaceDir &&
      pendingCodingAgents.repoRoot === repoRoot
    ) return pendingCodingAgents.promise;

    const seq = ++codingAgentsRequestSeq;
    set({ discoveringCodingAgents: true });
    const promise = Promise.resolve()
      .then(() => client.listCodingAgents())
      .then((response) => {
        const current = get();
        if (
          seq === codingAgentsRequestSeq &&
          current.client === client &&
          current.workspace?.workspace_dir === workspaceDir &&
          current.workspace?.repo_root === repoRoot
        ) {
          set({
            codingAgents: response.agents,
            preferredCodingAgent: response.preferred_coding_agent,
            defaultExecutionMode: response.default_execution_mode,
          });
        }
      })
      .catch(() => {
        // Older servers may not expose Coding Agent discovery.
      })
      .finally(() => {
        if (seq === codingAgentsRequestSeq) {
          pendingCodingAgents = null;
          set({ discoveringCodingAgents: false });
        }
      });
    pendingCodingAgents = { client, workspaceDir, repoRoot, promise };
    return promise;
  },

  refreshWorktrees: async () => {
    const { client, workspace } = get();
    if (!client) return;
    const seq = ++worktreesRequestSeq;
    try {
      const { worktrees } = await client.listWorktrees();
      const current = get();
      if (
        seq === worktreesRequestSeq &&
        current.client === client &&
        current.workspace?.workspace_dir === workspace?.workspace_dir
      ) {
        set({ worktrees });
      }
    } catch {
      // Keep the last known registry if the endpoint is unavailable.
    }
  },

  cleanupWorktree: async (runId, opts) => {
    const { client, workspace } = get();
    if (!client) return;
    await client.cleanupWorktree(runId, opts);
    if (get().client !== client || get().workspace?.workspace_dir !== workspace?.workspace_dir) return;
    set((state) => ({ worktrees: state.worktrees.filter((item) => item.run_id !== runId) }));
    await get().refreshWorktrees();
  },

  mergeWorktree: async (runId, opts) => {
    const { client, workspace } = get();
    if (!client) return null;
    const activeCanvasId = useCanvasStore.getState().activeCanvasId;
    const result = await client.mergeWorktree(runId, {
      canvas_id: opts?.canvas_id ?? activeCanvasId,
      auto_sync_drift: opts?.auto_sync_drift ?? true,
      ...opts,
    });
    if (get().client !== client || get().workspace?.workspace_dir !== workspace?.workspace_dir) {
      return result;
    }
    if (result.cleaned_up) {
      set((state) => ({ worktrees: state.worktrees.filter((item) => item.run_id !== runId) }));
    }
    await Promise.all([
      get().refreshWorktrees(),
      get().refreshRepoStatus(activeCanvasId ?? undefined),
      useCanvasStore.getState().refreshLint(),
    ]);
    return result;
  },

  bindRepo: async (body) => {
    const { client, workspace: previous } = get();
    if (!client) return;
    const workspace = await client.bindRepo(body);
    const current = get().workspace;
    if (
      (current && current.workspace_dir !== workspace.workspace_dir) ||
      (previous && previous.workspace_dir !== workspace.workspace_dir)
    ) return;
    workspaceListsRequestSeq += 1;
    set({ workspace, repoStatus: null });
    const { activeCanvasId, refreshLint } = useCanvasStore.getState();
    void get().refreshCodingAgents();
    await Promise.all([get().refreshRepoStatus(activeCanvasId ?? undefined), refreshLint()]);
  },

  initFromRepo: async (body) => {
    const api = get().client;
    return api ? api.initFromRepo(body) : null;
  },

  importRepo: async (body) => {
    const api = get().client;
    if (!api) return null;
    const res = await api.importRepo(body);
    if (get().client === api) {
      await get().refreshWorkspaceLists(api);
    }
    return res;
  },

  openWorkspaceDir: async (dir) => {
    const api = get().client;
    if (!api) return [];
    await api.openWorkspace(dir);
    return get().refreshWorkspaceLists(api);
  },

  createCanvas: async (title, description = "") => {
    const api = get().client;
    if (!api) return null;
    const created = await api.createCanvas(title, description);
    await get().refreshWorkspaceLists(api);
    return created;
  },
}));
