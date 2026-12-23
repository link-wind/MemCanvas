import type { MemCanvasApiClient } from "../api/client";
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
import type { ResolvedTheme, ThemePreference } from "../components/ui/theme";
import type { DefaultEntryPage, WorkbenchPage } from "./workspaceView";
import type { ModelMemory, ModelChoice } from "./modelMemory";

export interface WorkspaceState extends ModelMemory, WorkspaceView {
  rememberModelChoice: (choice: ModelChoice) => void;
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
  setWsConnected: (connected: boolean, api: MemCanvasApiClient) => void;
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

export interface WorkspaceView {
  activePage: WorkbenchPage;
  memoryViewMode: "list" | "graph";
  memoryHighlight: string | null;
  setMemoryViewMode: (mode: "list" | "graph") => void;
  openProjectMemoryList: (highlightNodeId?: string) => void;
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
  pendingDeskSession: { id: string; canvasId: string; botId?: string } | null;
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
}
