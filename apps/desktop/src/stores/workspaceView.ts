import type { StoreApi } from "zustand";
import type { WorkspaceState, WorkspaceView } from "./workspaceState";
import {
  applyThemeToDocument,
  computeTwoStateToggleNext,
  getSystemTheme,
  readStoredThemePreference,
  transitionThemeChange,
} from "../components/ui/theme";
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
export function restoredEntry(dir: string, hasCanvas: boolean): Pick<WorkspaceState, "activePage" | "deskTool" | "sessionDirectoryOpen" | "memoryViewMode"> {
  const fallback = readDefaultEntryPage();
  let saved: string | null = null;
  try { saved = localStorage.getItem("mc:page:" + dir); } catch { /* Private browsing */ }
  const page = saved === "bots" || saved === "canvas" || saved === "agents" || saved === "files" ? saved : fallback;
  const linked = hasCanvas && fallback === "bots";
  return {
    activePage: linked ? "bots" : page,
    deskTool: linked && (page === "files" || page === "canvas") ? page : null,
    sessionDirectoryOpen: linked && page === "agents",
    memoryViewMode: linked && page === "canvas" ? "graph" : "list",
  };
}

const toastTimers = new Map<string, number>();

export function workspaceView(
  set: StoreApi<WorkspaceState>["setState"], get: () => WorkspaceState,
): WorkspaceView {
  return {
    activePage: readDefaultEntryPage(),
    deskTool: null,
    memoryViewMode: "list",
    memoryHighlight: null,
    setMemoryViewMode(memoryViewMode) {
      set({ memoryViewMode, memoryHighlight: null, memoryPanelOpen: false,
        canvasDirectoryOpen: false, canvasInspectorOpen: false });
    },
    openProjectMemoryList(highlightNodeId) {
      if (get().activePage !== "bots") get().setActivePage("bots");
      set({
        deskTool: "canvas", memoryViewMode: "list", memoryHighlight: highlightNodeId ?? null,
        canvasOriginId: get().canvasOriginId ?? useCanvasStore.getState().activeCanvasId,
        memoryPanelOpen: false, canvasDirectoryOpen: false, canvasInspectorOpen: false,
      });
    },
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
          ...(tool === "canvas" && { memoryViewMode: "graph" as const, memoryHighlight: null }),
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
      set({ memoryViewMode: "graph", memoryHighlight: null });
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

    setLeftSidebarOpen: (leftSidebarOpen) => set(get().deskTool === "canvas" ? { canvasDirectoryOpen: get().memoryViewMode === "graph" && leftSidebarOpen } : {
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

    setRightSidebarOpen: (rightSidebarOpen) => set(get().deskTool === "canvas" ? { canvasInspectorOpen: get().memoryViewMode === "graph" && rightSidebarOpen } : {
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
  };
}
