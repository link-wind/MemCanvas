import { requestSwitch } from "../runtime/switchGuard";
import { create } from "zustand";

import { MemCanvasApiClient } from "../api/client";
import type {
  BindRepoRequest,
  CanvasMarkdownExport,
  CanvasModel,
  CapsuleModel,
  CodingAgentId,
  CodingAgentInfo,
  ImportRepoRequest,
  ImportRepoResponse,
  InitFromRepoRequest,
  InitFromRepoResponse,
  RepoStatusResponse,
  RestoreWorkspaceOptions,
  RestoreWorkspaceResponse,
  ToastItem,
  ToastTone,
  WorkspaceArtifactItem,
  WorkspaceInfo,
} from "../api/types";
import type { Locale } from "../i18n/translations";
import { buildCanvasHierarchyTree } from "../components/canvasHierarchy";
import {
  applyThemeToDocument,
  computeTwoStateToggleNext,
  getSystemTheme,
  readStoredThemePreference,
  transitionThemeChange,
  type ResolvedTheme,
  type ThemePreference,
} from "../components/ui/theme";
import { getServerConnection, restartSidecar } from "../platform/bridge";
import { useRepoStore } from "./useRepoStore";
import { useCanvasStore } from "./useCanvasStore";

export const SINGLE_SIDEBAR_WIDTH = 1180;
export const DEFAULT_LEFT_SIDEBAR_WIDTH = 264;
export const MIN_LEFT_SIDEBAR_WIDTH = 216;
export const MAX_LEFT_SIDEBAR_WIDTH = 420;
export const DEFAULT_RIGHT_SIDEBAR_WIDTH = 396;
export const MIN_RIGHT_SIDEBAR_WIDTH = 320;
export const MAX_RIGHT_SIDEBAR_WIDTH = 640;

const LEFT_WIDTH_KEY = "mc:leftSidebarWidth";
const RIGHT_WIDTH_KEY = "mc:rightSidebarWidth";

function readStoredWidth(key: string, fallback: number, min: number, max: number): number {
  if (typeof window === "undefined") return fallback;
  try {
    const raw = window.localStorage?.getItem(key);
    if (!raw) return fallback;
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) return fallback;
    return Math.max(min, Math.min(max, Math.round(parsed)));
  } catch {
    return fallback;
  }
}

function writeStoredWidth(key: string, width: number): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage?.setItem(key, String(width));
  } catch {
    // Ignore storage quota or private-mode restrictions.
  }
}

function readPreference(key: string) {
  try { return localStorage.getItem(key); } catch { return null; }
}

function savePreference(key: string, value: string) {
  try { localStorage.setItem(key, value); } catch { /* Session only. */ }
}

const narrowWindow = () => typeof window !== "undefined" && window.innerWidth < SINGLE_SIDEBAR_WIDTH;

export type WorkbenchPage = "bots" | "canvas" | "agents" | "files";
export type DefaultEntryPage = "bots" | "canvas";

export const DEFAULT_ENTRY_STORAGE_KEY = "mc:defaultEntry";

export function readDefaultEntryPage(): DefaultEntryPage {
  try {
    const value = localStorage.getItem(DEFAULT_ENTRY_STORAGE_KEY);
    if (value === "canvas" || value === "bots") return value;
  } catch { /* Private browsing */ }
  return "bots";
}

function rememberPage(dir: string | undefined, page: WorkbenchPage) {
  if (!dir) return;
  try { localStorage.setItem("mc:page:" + dir, page); } catch { /* Private browsing */ }
}

// A saved legacy page is a navigation hint, never an instruction to restart work.
function restoredEntry(dir: string, hasCanvas: boolean): Pick<WorkspaceState, "activePage" | "deskTool" | "sessionDirectoryOpen"> {
  const fallback = readDefaultEntryPage();
  let saved: string | null = null;
  try { saved = localStorage.getItem("mc:page:" + dir); } catch { /* Private browsing */ }
  const page = saved === "bots" || saved === "canvas" || saved === "agents" || saved === "files" ? saved : fallback;
  const linked = hasCanvas && fallback === "bots";
  return {
    activePage: linked ? "bots" : page,
    deskTool: linked && (page === "files" || page === "canvas") ? page : null,
    sessionDirectoryOpen: linked && page === "agents",
  };
}

interface WorkspaceState {
  activePage: WorkbenchPage;
  deskTool: "canvas" | "files" | null;
  canvasDirectoryOpen: boolean;
  canvasInspectorOpen: boolean;
  canvasOriginId: string | null;
  memoryPanelOpen: boolean;
  setMemoryPanelOpen: (open: boolean) => void;
  showDeskTool: (tool: "canvas" | "files" | null) => void;
  defaultEntryPage: DefaultEntryPage;
  sessionDirectoryOpen: boolean;
  setSessionDirectoryOpen: (open: boolean) => void;
  pendingDeskSession: { id: string; canvasId: string } | null;
  activeSessionId: string | null;
  pendingDraftNodeIds: string[] | null;
  pendingTaskId: string | null;
  setActivePage: (page: WorkbenchPage) => void;
  setDefaultEntryPage: (page: DefaultEntryPage) => void;
  openAgentsSession: (id?: string, canvasId?: string) => void;
  focusCanvasNode: (nodeId: string, canvasId?: string) => void;
  startDraftFromNodes: (nodeIds: string[]) => void;
  openCoordinationTask: (taskId: string) => void;
  consumePendingDraftNodes: () => string[] | null;
  consumePendingTaskId: () => string | null;
  openRepoFile: (path: string) => Promise<void>;
  openRepoDiff: (path?: string, staged?: boolean, checkoutId?: string) => Promise<void>;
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
  codingAgents: CodingAgentInfo[];
  discoveringCodingAgents: boolean;
  preferredCodingAgent: CodingAgentId;
  locale: Locale;
  themePreference: ThemePreference;
  systemTheme: ResolvedTheme;
  leftSidebarOpen: boolean;
  leftSidebarWidth: number;
  leftTab: "canvases" | "assets";
  rightSidebarOpen: boolean;
  rightSidebarWidth: number;
  showMiniMap: boolean;
  inspectOnSelect: boolean;
  toggleInspectOnSelect: () => void;
  toasts: ToastItem[];

  setWsConnected: (connected: boolean, api: MemCanvasApiClient) => void;
  syncSidebarWidth: () => void;
  toggleLocale: () => void;
  setThemePreference: (pref: ThemePreference, origin?: { x: number; y: number }) => void;
  toggleThemeQuick: (origin?: { x: number; y: number }) => void;
  syncThemeFromEnvironment: () => void;
  toggleLeftSidebar: () => void;
  setLeftSidebarOpen: (open: boolean) => void;
  setLeftSidebarWidth: (width: number) => void;
  resetLeftSidebarWidth: () => void;
  setLeftTab: (tab: "canvases" | "assets") => void;
  toggleRightSidebar: () => void;
  setRightSidebarOpen: (open: boolean) => void;
  setRightSidebarWidth: (width: number) => void;
  resetRightSidebarWidth: () => void;
  toggleMiniMap: () => void;
  pushToast: (message: string, tone?: ToastTone) => void;
  dismissToast: (id: string) => void;
  bootstrap: (restart?: boolean) => Promise<MemCanvasApiClient | null>;
  refreshWorkspaceLists: (
    apiOverride?: MemCanvasApiClient,
    options?: { skipRepoStatus?: boolean; initialWorkspace?: WorkspaceInfo },
  ) => Promise<CanvasModel[]>;
  refreshRepoStatus: (canvasId?: string) => Promise<void>;
  exportActiveCanvasMarkdown: (canvasId: string) => Promise<CanvasMarkdownExport>;
  backupWorkspace: () => Promise<void>;
  restoreWorkspace: (file: File, opts?: RestoreWorkspaceOptions) => Promise<RestoreWorkspaceResponse>;
  refreshCodingAgents: (force?: boolean) => Promise<void>;
  bindRepo: (body: BindRepoRequest) => Promise<void>;
  importRepo: (body: ImportRepoRequest) => Promise<ImportRepoResponse | null>;
  initFromRepo: (body: InitFromRepoRequest) => Promise<InitFromRepoResponse | null>;
  openWorkspaceDir: (dir: string) => Promise<CanvasModel[]>;
  createCanvas: (title: string, description?: string) => Promise<CanvasModel | null>;
}

const toastTimers = new Map<string, number>();
let workspaceListsRequestSeq = 0;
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

export const useWorkspaceStore = create<WorkspaceState>((set, get) => ({
  activePage: readDefaultEntryPage(),
  deskTool: null,
  canvasDirectoryOpen: false,
  canvasInspectorOpen: false,
  canvasOriginId: null,
  memoryPanelOpen: false,
  setMemoryPanelOpen(memoryPanelOpen) { set({ memoryPanelOpen }); },
  showDeskTool(tool) {
    const state = get();
    if (state.activePage === "bots") {
      if (!tool && state.deskTool) rememberPage(state.workspace?.workspace_dir, "bots");
      const canvas = useCanvasStore.getState();
      const origin = state.canvasOriginId;
      // Browsing another map must never retarget the conversation that opened it.
      if (tool !== "canvas" && origin && origin !== canvas.activeCanvasId &&
          state.canvases.some(c => c.id === origin)) void canvas.selectCanvas(origin);
      set({
        deskTool: tool, memoryPanelOpen: false,
        canvasOriginId: tool === "canvas" ? origin ?? canvas.activeCanvasId : null,
        ...(tool !== "canvas" && { canvasDirectoryOpen: false, canvasInspectorOpen: false }),
      });
    } else if (tool) state.setActivePage(tool);
  },
  defaultEntryPage: readDefaultEntryPage(),
  sessionDirectoryOpen: false,
  setSessionDirectoryOpen(sessionDirectoryOpen) {
    const state = get();
    if (!sessionDirectoryOpen && state.sessionDirectoryOpen && state.activePage === "bots" && !state.deskTool) {
      rememberPage(state.workspace?.workspace_dir, "bots");
    }
    set({ sessionDirectoryOpen });
  },
  pendingDeskSession: null,
  activeSessionId: null,
  pendingDraftNodeIds: null,
  pendingTaskId: null,
  setActivePage(activePage) {
    rememberPage(get().workspace?.workspace_dir, activePage);
    set({ activePage, deskTool: null, memoryPanelOpen: false, pendingDeskSession: null, sessionDirectoryOpen: false,
      canvasOriginId: null, canvasDirectoryOpen: false, canvasInspectorOpen: false });
  },
  setDefaultEntryPage(defaultEntryPage) {
    try {
      localStorage.setItem(DEFAULT_ENTRY_STORAGE_KEY, defaultEntryPage);
    } catch { /* Private browsing */ }
    set({ defaultEntryPage });
  },
  openAgentsSession(id, canvasId) {
    const current = useCanvasStore.getState().activeCanvasId;
    if (get().activePage === "bots" && current && (!canvasId || canvasId === current)) {
      // A session created on another map belongs to that map's Bot home.
      if (id && get().canvasOriginId && get().canvasOriginId !== current) get().setActivePage("bots");
      if (id) set({ pendingDeskSession: { id, canvasId: current }, activeSessionId: id });
      else set({ sessionDirectoryOpen: true });
      return;
    }
    if (canvasId && canvasId !== useCanvasStore.getState().activeCanvasId) {
      void useCanvasStore.getState().selectCanvas(canvasId);
    }
    if (id) set({ activeSessionId: id });
    get().setActivePage("agents");
  },
  focusCanvasNode(nodeId, canvasId) {
    get().showDeskTool("canvas");
    const canvas = useCanvasStore.getState();
    const replay = canvas.replaySnapshot;
    if (canvas.loadingReplay || (replay && !replay.nodes.some(n => n.id === nodeId && n.status !== "archived")))
      void canvas.enterSnapshotReplay(null);
    canvas.focusCanvasNode(nodeId, canvasId);
  },
  startDraftFromNodes(nodeIds) {
    set({ pendingDraftNodeIds: nodeIds.length ? [...nodeIds] : null });
    get().setActivePage("bots");
  },
  openCoordinationTask(taskId) {
    set({ pendingTaskId: taskId });
    get().setActivePage("bots");
  },
  consumePendingDraftNodes() {
    const current = get().pendingDraftNodeIds;
    if (current) set({ pendingDraftNodeIds: null });
    return current;
  },
  consumePendingTaskId() {
    const current = get().pendingTaskId;
    if (current) set({ pendingTaskId: null });
    return current;
  },
  openRepoFile(path) {
    get().showDeskTool("files");
    useRepoStore.getState().selectCheckout();
    return useRepoStore.getState().openFile(path);
  },
  openRepoDiff(path, staged, checkoutId) {
    get().showDeskTool("files");
    useRepoStore.getState().selectCheckout(checkoutId);
    return useRepoStore.getState().openDiff(path, staged);
  },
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
  codingAgents: [],
  discoveringCodingAgents: false,
  preferredCodingAgent: "codex",
  locale: readPreference("mc:locale") === "en" ? "en" : "zh",
  themePreference: readStoredThemePreference(),
  systemTheme: getSystemTheme(),
  leftSidebarOpen: true,
  leftSidebarWidth: readStoredWidth(
    LEFT_WIDTH_KEY,
    DEFAULT_LEFT_SIDEBAR_WIDTH,
    MIN_LEFT_SIDEBAR_WIDTH,
    MAX_LEFT_SIDEBAR_WIDTH
  ),
  leftTab: "canvases",
  rightSidebarOpen: true,
  rightSidebarWidth: readStoredWidth(
    RIGHT_WIDTH_KEY,
    DEFAULT_RIGHT_SIDEBAR_WIDTH,
    MIN_RIGHT_SIDEBAR_WIDTH,
    MAX_RIGHT_SIDEBAR_WIDTH
  ),
  showMiniMap: readPreference("mc:miniMap") === "true",
  inspectOnSelect: readPreference("mc:inspectOnSelect") === "true",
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

  toggleLocale: () => {
    const locale = get().locale === "zh" ? "en" : "zh";
    savePreference("mc:locale", locale);
    set({ locale });
  },

  setThemePreference: (themePreference, origin) => {
    const apply = () => {
      applyThemeToDocument(themePreference);
      set({ themePreference, systemTheme: getSystemTheme() });
    };
    transitionThemeChange(apply, origin);
  },

  toggleThemeQuick: (origin) => {
    const systemTheme = getSystemTheme();
    const next = computeTwoStateToggleNext(get().themePreference, systemTheme);
    get().setThemePreference(next, origin);
  },

  syncThemeFromEnvironment: () => {
    const pref = readStoredThemePreference();
    const systemTheme = getSystemTheme();
    applyThemeToDocument(pref, { persist: false });
    set({ themePreference: pref, systemTheme });
  },

  toggleLeftSidebar: () => get().setLeftSidebarOpen(!(get().deskTool === "canvas" ? get().canvasDirectoryOpen : get().leftSidebarOpen)),

  setLeftSidebarOpen: (leftSidebarOpen) => set(get().deskTool === "canvas" ? { canvasDirectoryOpen: leftSidebarOpen } : {
    leftSidebarOpen,
    ...(leftSidebarOpen && narrowWindow() ? { rightSidebarOpen: false } : {}),
  }),

  setLeftSidebarWidth: (width) => {
    const clamped = Math.max(MIN_LEFT_SIDEBAR_WIDTH, Math.min(MAX_LEFT_SIDEBAR_WIDTH, Math.round(width)));
    writeStoredWidth(LEFT_WIDTH_KEY, clamped);
    set({ leftSidebarWidth: clamped });
  },

  resetLeftSidebarWidth: () => {
    writeStoredWidth(LEFT_WIDTH_KEY, DEFAULT_LEFT_SIDEBAR_WIDTH);
    set({ leftSidebarWidth: DEFAULT_LEFT_SIDEBAR_WIDTH });
  },

  setLeftTab: (leftTab) => set({ leftTab }),

  toggleRightSidebar: () => get().setRightSidebarOpen(!(get().deskTool === "canvas" ? get().canvasInspectorOpen : get().rightSidebarOpen)),

  setRightSidebarOpen: (rightSidebarOpen) => set(get().deskTool === "canvas" ? { canvasInspectorOpen: rightSidebarOpen } : {
    rightSidebarOpen,
    ...(rightSidebarOpen && narrowWindow() ? { leftSidebarOpen: false } : {}),
  }),

  setRightSidebarWidth: (width) => {
    const clamped = Math.max(MIN_RIGHT_SIDEBAR_WIDTH, Math.min(MAX_RIGHT_SIDEBAR_WIDTH, Math.round(width)));
    writeStoredWidth(RIGHT_WIDTH_KEY, clamped);
    set({ rightSidebarWidth: clamped });
  },

  resetRightSidebarWidth: () => {
    writeStoredWidth(RIGHT_WIDTH_KEY, DEFAULT_RIGHT_SIDEBAR_WIDTH);
    set({ rightSidebarWidth: DEFAULT_RIGHT_SIDEBAR_WIDTH });
  },

  toggleMiniMap: () => {
    const showMiniMap = !get().showMiniMap;
    savePreference("mc:miniMap", String(showMiniMap));
    set({ showMiniMap });
  },
  toggleInspectOnSelect: () => {
    const inspectOnSelect = !get().inspectOnSelect;
    savePreference("mc:inspectOnSelect", String(inspectOnSelect));
    set({ inspectOnSelect });
  },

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

  bootstrap: (restart = false) => {
    if (pendingConnection) return pendingConnection;
    const { workspace } = get();
    const lastCanvasId = useCanvasStore.getState().activeCanvasId;
    set({ client: null, wsConnected: false, connectionState: "connecting", connectionError: null, codingAgents: [] });
    const connect = async () => {
      try {
        const conn = await (restart ? restartSidecar() : getServerConnection());
        const api = new MemCanvasApiClient(conn);
        let initialWorkspace = await api.checkConnection(8000);
        if (restart && workspace && initialWorkspace.workspace_dir !== workspace.workspace_dir) {
          initialWorkspace = await api.openWorkspace(workspace.workspace_dir);
        }
        set({ client: api, runtimeMode: conn.mode });
        // selectCanvas refreshes Git status in the background, even for an empty workspace.
        const canvases = await get().refreshWorkspaceLists(api, { skipRepoStatus: true, initialWorkspace });
        const currentWorkspace = get().workspace;
        const canvasId = currentWorkspace?.workspace_dir === workspace?.workspace_dir &&
          canvases.some((canvas) => canvas.id === lastCanvasId)
          ? lastCanvasId
          : rootCanvasId(canvases, currentWorkspace);
        const canvas = useCanvasStore.getState();
        canvas.resetEventSeq();
        const repoSeq = repoStatusRequestSeq;
        // selectCanvas sets the active ID synchronously. The desk can resolve
        // its recipient while the board fetches details, events and snapshots.
        const selection = canvas.selectCanvas(canvasId).then(() => {
          // Failed detail reads skip the normal background refresh.
          const selected = useCanvasStore.getState();
          if (
            canvasId && repoSeq === repoStatusRequestSeq &&
            get().client === api && get().workspace === currentWorkspace &&
            selected.activeCanvasId === canvasId && !selected.loadingCanvas
          ) {
            void get().refreshRepoStatus(canvasId);
          }
        });
        if (get().activePage !== "bots") await selection;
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

  refreshWorkspaceLists: async (apiOverride, options) => {
    const api = apiOverride || get().client;
    if (!api) return [];
    const requestSeq = ++workspaceListsRequestSeq;
    const [workspace, canvases, capsules, artifacts] = await Promise.all([
      options?.initialWorkspace ?? api.getWorkspace(),
      api.listCanvases(),
      api.listCapsules(),
      api.listArtifacts().catch(() => []),
    ]);
    if (requestSeq !== workspaceListsRequestSeq || get().client !== api) return canvases;
    const previous = get().workspace;
    const sameWorkspace = workspace.workspace_dir === previous?.workspace_dir;
    if (previous && (!sameWorkspace || previous.repo_root !== workspace.repo_root)) {
      useRepoStore.getState().reset();
    }
    if (previous && !sameWorkspace) {
      void useCanvasStore.getState().reset();
    }
    set({
      workspace,
      canvases,
      capsules,
      artifacts,
      ...(sameWorkspace ? {} : { codingAgents: [], pendingTaskId: null, pendingDraftNodeIds: null,
        ...restoredEntry(workspace.workspace_dir, canvases.length > 0), memoryPanelOpen: false,
        canvasOriginId: null, canvasDirectoryOpen: false, canvasInspectorOpen: false,
        activeSessionId: null, pendingDeskSession: null }),
      repoStatus: sameWorkspace && workspace.repo_root === previous?.repo_root
        ? get().repoStatus
        : null,
    });
    const activeCanvasId = useCanvasStore.getState().activeCanvasId;
    const scopedCanvasId = sameWorkspace && canvases.some((canvas) => canvas.id === activeCanvasId)
      ? activeCanvasId ?? undefined
      : undefined;
    void get().refreshCodingAgents();
    if (!options?.skipRepoStatus) await get().refreshRepoStatus(scopedCanvasId);
    return canvases;
  },

  refreshRepoStatus: async (canvasId) => {
    const { client, workspace } = get();
    if (!client) return;
    const requestSeq = ++repoStatusRequestSeq;
    let repoStatus: RepoStatusResponse;
    try {
      repoStatus = await client.getRepoStatus(canvasId);
    } catch {
      // Keep the last status so a transient failure can be retried on the next focus.
      return;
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
    const confirmed = await requestSwitch(api, get().locale);
    if (get().client !== api) return null;
    const res = await api.importRepo(confirmed.length ? {...body, confirmed_activity: confirmed} : body);
    if (get().client === api) {
      await get().refreshWorkspaceLists(api);
    }
    return res;
  },

  openWorkspaceDir: async (dir) => {
    const api = get().client;
    if (!api) return [];
    const confirmed = await requestSwitch(api, get().locale);
    if (get().client !== api) throw new Error("Workspace changed");
    if (confirmed.length) await api.openWorkspace(dir, confirmed);
    else await api.openWorkspace(dir);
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

useWorkspaceStore.subscribe((next, prev) => {
  if (next.client !== prev.client || next.workspace?.workspace_dir !== prev.workspace?.workspace_dir ||
      next.workspace?.repo_root !== prev.workspace?.repo_root) {
    useRepoStore.getState().reset();
  }
});


export function isCanvasVisible() {
  const { activePage, deskTool } = useWorkspaceStore.getState();
  return activePage === "canvas" || (activePage === "bots" && deskTool === "canvas");
}
