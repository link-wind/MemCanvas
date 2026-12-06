import { create } from "zustand";

import { MemCanvasApiClient } from "../api/client";
import type {
  CanvasModel,
  CapsuleModel,
  DiscoveredModel,
  DocumentModel,
  SkillTemplateModel,
  ToastItem,
  ToastTone,
  WorkspaceArtifactItem,
  WorkspaceInfo,
} from "../api/types";
import type { Locale } from "../i18n/translations";
import { getServerConnection } from "../platform/bridge";

interface WorkspaceState {
  client: MemCanvasApiClient | null;
  runtimeMode: "tauri" | "web";
  wsConnected: boolean;
  initializing: boolean;
  workspace: WorkspaceInfo | null;
  canvases: CanvasModel[];
  capsules: CapsuleModel[];
  documents: DocumentModel[];
  artifacts: WorkspaceArtifactItem[];
  skills: SkillTemplateModel[];
  models: DiscoveredModel[];
  locale: Locale;
  leftSidebarOpen: boolean;
  rightSidebarOpen: boolean;
  toasts: ToastItem[];

  setWsConnected: (connected: boolean) => void;
  toggleLocale: () => void;
  toggleLeftSidebar: () => void;
  toggleRightSidebar: () => void;
  setRightSidebarOpen: (open: boolean) => void;
  pushToast: (message: string, tone?: ToastTone) => void;
  dismissToast: (id: string) => void;
  bootstrap: () => Promise<MemCanvasApiClient | null>;
  refreshWorkspaceLists: (apiOverride?: MemCanvasApiClient) => Promise<CanvasModel[]>;
  openWorkspaceDir: (dir: string) => Promise<CanvasModel[]>;
  seedDemo: (template?: "scientific" | "media_app") => Promise<string | null>;
  createCanvas: (title: string, description?: string) => Promise<CanvasModel | null>;
}

const toastTimers = new Map<string, number>();

export const useWorkspaceStore = create<WorkspaceState>((set, get) => ({
  client: null,
  runtimeMode: "web",
  wsConnected: false,
  initializing: true,
  workspace: null,
  canvases: [],
  capsules: [],
  documents: [],
  artifacts: [],
  skills: [],
  models: [],
  locale: "zh",
  leftSidebarOpen: true,
  rightSidebarOpen: true,
  toasts: [],

  setWsConnected: (wsConnected) => set({ wsConnected }),

  toggleLocale: () =>
    set((state) => ({
      locale: state.locale === "zh" ? "en" : "zh",
    })),

  toggleLeftSidebar: () => set((state) => ({ leftSidebarOpen: !state.leftSidebarOpen })),

  toggleRightSidebar: () => set((state) => ({ rightSidebarOpen: !state.rightSidebarOpen })),

  setRightSidebarOpen: (rightSidebarOpen) => set({ rightSidebarOpen }),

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

  bootstrap: async () => {
    set({ initializing: true });
    try {
      const conn = await getServerConnection();
      const api = new MemCanvasApiClient(conn);
      set({ client: api, runtimeMode: conn.mode });
      await get().refreshWorkspaceLists(api);
      api
        .listModels("magpie")
        .then((res) => set({ models: res.models }))
        .catch(() => {
          // Gateway may be offline in pure local mode; fail quietly.
        });
      set({ initializing: false });
      return api;
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      get().pushToast(msg, "error");
      set({ initializing: false });
      return null;
    }
  },

  refreshWorkspaceLists: async (apiOverride) => {
    const api = apiOverride || get().client;
    if (!api) return [];
    const [workspace, canvases, capsules, documents, artifacts, skills] = await Promise.all([
      api.getWorkspace(),
      api.listCanvases(),
      api.listCapsules(),
      api.listDocuments(),
      api.listArtifacts().catch(() => []),
      api.listSkills().catch(() => []),
    ]);
    set({ workspace, canvases, capsules, documents, artifacts, skills });
    return canvases;
  },

  openWorkspaceDir: async (dir) => {
    const api = get().client;
    if (!api) return [];
    await api.openWorkspace(dir);
    return get().refreshWorkspaceLists(api);
  },

  seedDemo: async (template = "media_app") => {
    const api = get().client;
    if (!api) return null;
    const res = await api.seedDemo(template);
    await get().refreshWorkspaceLists(api);
    return res.default_canvas_id;
  },

  createCanvas: async (title, description = "") => {
    const api = get().client;
    if (!api) return null;
    const created = await api.createCanvas(title, description);
    await get().refreshWorkspaceLists(api);
    return created;
  },
}));
