import { requestSwitch } from "../runtime/switchGuard";
import { create } from "zustand";

import { MemCanvasApiClient } from "../api/client";
import type { CanvasModel, RepoStatusResponse, WorkspaceInfo } from "../api/types";
import type { WorkspaceState } from "./workspaceState";
import { restoredEntry, workspaceView } from "./workspaceView";
import { loadPreferences, mergeMemory, readMemory, rememberChoice } from "./modelMemory";
import { buildCanvasHierarchyTree } from "../components/canvasHierarchy";
import { getServerConnection, restartSidecar } from "../platform/bridge";
import { useRepoStore } from "./useRepoStore";
import { useCanvasStore } from "./useCanvasStore";

export {
  SINGLE_SIDEBAR_WIDTH, DEFAULT_LEFT_SIDEBAR_WIDTH, MIN_LEFT_SIDEBAR_WIDTH, MAX_LEFT_SIDEBAR_WIDTH,
  DEFAULT_RIGHT_SIDEBAR_WIDTH, MIN_RIGHT_SIDEBAR_WIDTH, MAX_RIGHT_SIDEBAR_WIDTH,
  DEFAULT_ENTRY_STORAGE_KEY, readDefaultEntryPage, type WorkbenchPage, type DefaultEntryPage,
} from "./workspaceView";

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
  ...workspaceView(set, get),
  ...readMemory(),
  rememberModelChoice(choice) {
    set(rememberChoice(get(), choice));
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
    const before = get();
    const loadingWorkspace = !before.workspace || !!apiOverride || !!options?.initialWorkspace;
    const [workspace, canvases, capsules, artifacts, preferences] = await Promise.all([
      options?.initialWorkspace ?? api.getWorkspace(),
      api.listCanvases(),
      api.listCapsules(),
      api.listArtifacts().catch(() => []),
      loadingWorkspace ? loadPreferences(api) : undefined,
    ]);
    if (requestSeq !== workspaceListsRequestSeq || get().client !== api) return canvases;
    const previous = get().workspace;
    const sameWorkspace = workspace.workspace_dir === previous?.workspace_dir &&
      workspace.project_id === previous?.project_id;
    const prefs = !loadingWorkspace && !sameWorkspace ? await loadPreferences(api) : preferences;
    if (requestSeq !== workspaceListsRequestSeq || get().client !== api) return canvases;
    if (previous && (!sameWorkspace || previous.repo_root !== workspace.repo_root)) {
      useRepoStore.getState().reset();
    }
    if (previous && !sameWorkspace) {
      void useCanvasStore.getState().reset();
    }
    set({
      ...((loadingWorkspace || !sameWorkspace) && mergeMemory(workspace, prefs, before, get())),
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
  const { activePage, deskTool, memoryViewMode } = useWorkspaceStore.getState();
  return activePage === "canvas" || (activePage === "bots" && deskTool === "canvas" && memoryViewMode === "graph");
}
