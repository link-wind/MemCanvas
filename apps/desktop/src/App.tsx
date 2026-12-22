import { CanvasSlot, CanvasSurface } from "./components/CanvasSurface";
import { SwitchGuard } from "./components/SwitchGuard";
import { useWorkspaceRuntime } from "./runtime/useWorkspaceRuntime";
import { AlertCircle, Box, LoaderCircle } from "lucide-react";
import { lazy, Suspense, useState, useEffect, useLayoutEffect, useRef } from "react";

import { ActivityRail } from "./components/ActivityRail";
import { useRepoStore } from "./stores/useRepoStore";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { LeftSidebar } from "./components/LeftSidebar";
import { ToastStack } from "./components/ToastStack";
import { TopBar } from "./components/TopBar";
import {
  Button,
  EmptyState,
  hasOpenModalOrMenu,
  isEditableTarget,
  isImeComposing,
  THEME_STORAGE_KEY,
} from "./components/ui";
import { CapsuleDiffModal } from "./features/modals/CapsuleDiffModal";
import { CommandPalette } from "./features/modals/CommandPalette";
import { CreateCanvasModal } from "./features/modals/CreateCanvasModal";
import { KeyboardShortcutsModal } from "./features/modals/KeyboardShortcutsModal";
import { PackCapsuleModal } from "./features/modals/PackCapsuleModal";
import { QuickAddNodeModal } from "./features/modals/QuickAddNodeModal";
import { SettingsPage } from "./features/settings/SettingsPage";
import { WorkspaceModal } from "./features/modals/WorkspaceModal";
import { WorkspaceTreeModal } from "./features/modals/WorkspaceTreeModal";
import { TRANSLATIONS } from "./i18n/translations";
import { isCanvasReadOnly, useCanvasStore } from "./stores/useCanvasStore";
import { useModalStore } from "./stores/useModalStore";
import { isCanvasVisible, useWorkspaceStore } from "./stores/useWorkspaceStore";


const AgentsPage = lazy(() => import("./features/agents/AgentsPage").then(m => ({ default: m.AgentsPage })));
const RepoPage = lazy(() => import("./features/repo/RepoPage").then(m => ({ default: m.RepoPage })));
const RightInspector = lazy(() => import("./features/inspector/RightInspector").then(m => ({ default: m.RightInspector })));
const loadBotHome = () => import("./features/bots/BotHome");
const BotHome = lazy(() => loadBotHome().then(m => ({ default: m.BotHome })));
const FOCUS_DRIFT_COOLDOWN_MS = 10_000;

function StartupStatus({ zh }: { zh: boolean }) {
  const hasEngine = useWorkspaceStore(s => !!s.client);
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const start = performance.now();
    const timer = window.setInterval(() => setSeconds(Math.floor((performance.now() - start) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, []);
  return <div className="flex h-full items-center justify-center gap-2 text-sm text-ink-secondary" data-tauri-drag-region="">
    <LoaderCircle size={16} className="motion-safe:animate-spin" aria-hidden="true" />
    <span role="status">{hasEngine ? (zh ? "正在打开项目…" : "Opening project…")
      : (zh ? "正在连接引擎…" : "Connecting to engine…")}</span>
    {seconds >= 3 && <span className="text-ink-muted tabular-nums">{seconds} {zh ? "秒" : "s"}</span>}
  </div>;
}

export function App() {
  const settings = useModalStore(s => s.settingsModalOpen);
  const returnFocus = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => useModalStore.subscribe((next, prev) => {
    if (next.settingsModalOpen && !prev.settingsModalOpen) {
      returnFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    }
  }), []);
  useLayoutEffect(() => {
    if (!settings) {
      returnFocus.current?.focus({ preventScroll: true });
      returnFocus.current = null;
    }
  }, [settings]);
  const page = useWorkspaceStore(s => s.activePage);
  const locale = useWorkspaceStore((s) => s.locale);
  const workspaceDir = useWorkspaceStore((s) => s.workspace?.workspace_dir);
  const connectionState = useWorkspaceStore((s) => s.connectionState);
  const connectionError = useWorkspaceStore((s) => s.connectionError);
  const bootstrap = useWorkspaceStore((s) => s.bootstrap);
  const syncSidebarWidth = useWorkspaceStore((s) => s.syncSidebarWidth);
  const syncThemeFromEnvironment = useWorkspaceStore((s) => s.syncThemeFromEnvironment);
  const gitBound = useWorkspaceStore((s) => Boolean(s.repoStatus?.bound && s.repoStatus.is_git_repo !== false));

  const hideCanvas = connectionState === "ready" && page !== "canvas";
  const botVisible = hideCanvas && page === "bots";
  const deskCanvas = useWorkspaceStore(s => s.deskTool === "canvas") && botVisible;
  const deskGraph = useWorkspaceStore(s => s.memoryViewMode === "graph") && deskCanvas;
  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const originId = useWorkspaceStore(s => s.canvasOriginId && s.canvases.some(c => c.id === s.canvasOriginId)
    ? s.canvasOriginId : null);
  const conversationCanvas = deskCanvas && originId ? originId : activeCanvasId;
  const deskKey = JSON.stringify([workspaceDir, conversationCanvas]);
  useLayoutEffect(() => {
    // A restored canvas has no explicit opening gesture. Capture its home
    // before a directory selection can switch the active board.
    if (deskCanvas && activeCanvasId && !originId)
      useWorkspaceStore.setState({ canvasOriginId: activeCanvasId });
  }, [deskCanvas, activeCanvasId, originId]);
  const [visited, setVisited] = useState<{ canvas?: string; bots?: string; board?: string }>({});
  useEffect(() => {
    if (connectionState !== "ready" || (page !== "canvas" && page !== "bots")) return;
    // Retain views on navigation, but never create a home on an unvisited canvas.
    const target = page === "bots" ? deskKey : workspaceDir;
    setVisited(v => ({ ...v, [page]: target, board: deskGraph || page === "canvas" ? deskKey : v.board }));
  }, [connectionState, page, workspaceDir, deskKey, deskGraph]);
  const detail = useCanvasStore((s) => s.detail);
  const loadingCanvas = useCanvasStore((s) => s.loadingCanvas);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);
  const clearImpact = useCanvasStore((s) => s.clearImpact);
  const clearExpandedResult = useCanvasStore((s) => s.clearExpandedResult);
  const cancelLinkMode = useCanvasStore((s) => s.cancelLinkMode);

  const openCommandPalette = useModalStore((s) => s.openCommandPalette);
  const openWorkspaceModal = useModalStore((s) => s.openWorkspaceModal);
  const openCreateCanvasModal = useModalStore((s) => s.openCreateCanvasModal);
  const toggleShortcutsModal = useModalStore((s) => s.toggleShortcutsModal);

  const t = TRANSLATIONS[locale];
  const zh = locale === "zh";

  useEffect(() => useCanvasStore.subscribe((next, prev) => {
    if (next.activeCanvasId !== prev.activeCanvasId) useRepoStore.getState().reset();
  }), []);

  useEffect(() => {
    document.documentElement.lang = locale === "zh" ? "zh-CN" : "en";
  }, [locale]);

  // Keep OS color-scheme changes & cross-tab localStorage overrides synchronized (Modern Web Guidance).
  useEffect(() => {
    syncThemeFromEnvironment();
    const media =
      typeof window.matchMedia === "function"
        ? window.matchMedia("(prefers-color-scheme: dark)")
        : null;
    const onMediaChange = () => syncThemeFromEnvironment();
    const onStorage = (ev: StorageEvent) => {
      if (ev.key === null || ev.key === THEME_STORAGE_KEY) {
        syncThemeFromEnvironment();
      }
    };
    media?.addEventListener?.("change", onMediaChange);
    window.addEventListener("storage", onStorage);
    return () => {
      media?.removeEventListener?.("change", onMediaChange);
      window.removeEventListener("storage", onStorage);
    };
  }, [syncThemeFromEnvironment]);

  useLayoutEffect(() => {
    void bootstrap();
    // Fetch the default desk while the native connection is opening. The
    // rendering boundary handles a failed import if this page is selected.
    if (useWorkspaceStore.getState().activePage === "bots") void loadBotHome().catch(() => {});
  }, [bootstrap]);

  useWorkspaceRuntime();

  useEffect(() => {
    if (!gitBound || connectionState !== "ready") return;
    let lastRefresh = -Infinity;
    let refreshing = false;
    const refreshOnReturn = () => {
      const now = Date.now();
      if (document.visibilityState === "hidden" || refreshing || now - lastRefresh < FOCUS_DRIFT_COOLDOWN_MS) return;
      const { refreshRepoStatus } = useWorkspaceStore.getState();
      lastRefresh = now;
      refreshing = true;
      void refreshRepoStatus(useCanvasStore.getState().activeCanvasId ?? undefined).finally(() => {
        refreshing = false;
      });
    };
    window.addEventListener("focus", refreshOnReturn);
    document.addEventListener("visibilitychange", refreshOnReturn);
    return () => {
      window.removeEventListener("focus", refreshOnReturn);
      document.removeEventListener("visibilitychange", refreshOnReturn);
    };
  }, [connectionState, gitBound]);

  useLayoutEffect(() => {
    syncSidebarWidth();
    window.addEventListener("resize", syncSidebarWidth);
    return () => window.removeEventListener("resize", syncSidebarWidth);
  }, [syncSidebarWidth]);

  // Global keyboard shortcuts (Cmd/Ctrl+K command palette, Esc clears overlays).
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const key = e.key.toLowerCase();
      const page = useWorkspaceStore.getState().activePage;
      if (e.defaultPrevented || isImeComposing(e) || hasOpenModalOrMenu() || e.altKey) return;
      if (e.metaKey || e.ctrlKey) {
        if (key === "," && !e.shiftKey) {
          e.preventDefault();
          useModalStore.getState().openSettingsModal();
          return;
        }
        if (key === "k" && e.shiftKey) {
          e.preventDefault();
          openCommandPalette();
          return;
        }
      }
      const inBoard = isCanvasVisible();
      if (!inBoard && (page === "bots" || key !== "k")) return;
      if (page === "bots" && key === "k") return;
      const undo = (e.metaKey || e.ctrlKey) && key === "z" && !e.shiftKey;
      const redo = ((e.metaKey || e.ctrlKey) && key === "z" && e.shiftKey) ||
        (e.ctrlKey && !e.metaKey && key === "y" && !e.shiftKey);
      if (undo || redo) {
        const focused = document.activeElement;
        if (e.defaultPrevented || e.altKey || isImeComposing(e) ||
          focused?.matches("input, textarea, select") ||
          (focused instanceof HTMLElement && focused.isContentEditable) ||
          document.querySelector("dialog[open]")) return;
        const history = useCanvasStore.getState();
        if (history.isApplyingHistory || isCanvasReadOnly(history) || !(undo ? history.canUndo : history.canRedo)) return;
        e.preventDefault();
        void (undo ? history.undo() : history.redo());
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        if (e.defaultPrevented || isImeComposing(e) || hasOpenModalOrMenu()) return;
        e.preventDefault();
        openCommandPalette();
      } else if (
        page === "canvas" &&
        !e.metaKey &&
        !e.ctrlKey &&
        !e.altKey &&
        !e.defaultPrevented &&
        !isImeComposing(e) &&
        !isEditableTarget(e.target) &&
        !hasOpenModalOrMenu() &&
        !document.querySelector("[data-mc-overlay='true']") &&
        (e.key === "[" || e.key === "]" || e.key === "?")
      ) {
        e.preventDefault();
        if (e.key === "[") useWorkspaceStore.getState().toggleLeftSidebar();
        else if (e.key === "]") useWorkspaceStore.getState().toggleRightSidebar();
        else if (e.key === "?") toggleShortcutsModal();
      } else if (e.key === "Escape") {
        if (
          e.defaultPrevented ||
          isImeComposing(e) ||
          hasOpenModalOrMenu() ||
          document.querySelector("[data-mc-overlay='true']")
        ) {
          return;
        }
        const canvas = useCanvasStore.getState();
        if (canvas.linkSourceNodeId) {
          e.preventDefault();
          cancelLinkMode();
        } else if (canvas.expandedResult) {
          e.preventDefault();
          clearExpandedResult();
        } else if (canvas.impactResult) {
          e.preventDefault();
          clearImpact();
        } else if (canvas.replaySnapshot !== null) {
          e.preventDefault();
          void canvas.enterSnapshotReplay(null);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [openCommandPalette, toggleShortcutsModal, cancelLinkMode, clearImpact, clearExpandedResult]);

  return (
    <>
    {/* Preserve editor geometry, scroll, streams and unsent drafts while on the settings page. */}
    <div data-workbench={page} inert={settings} aria-hidden={settings}
      style={settings ? { position: "absolute", inset: 0, visibility: "hidden" } : undefined}
      className="flex h-screen w-full flex-col overflow-hidden bg-surface text-ink-primary">
      {!botVisible && connectionState === "ready" && <TopBar />}

      <CanvasSurface mounted={!!detail && connectionState === "ready" && !loadingCanvas &&
        (page === "canvas" || deskGraph || visited.board === deskKey)}>
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {connectionState === "ready" && !botVisible && <ActivityRail />}
        <div className="relative min-w-0 flex-1">
          {(!hideCanvas || (workspaceDir && visited.canvas === workspaceDir)) && <div className="absolute inset-0 flex" inert={hideCanvas} aria-hidden={hideCanvas}
            style={{ display: hideCanvas ? "none" : "flex" }}>
            {connectionState === "ready" && !deskCanvas && <LeftSidebar />}

            <main className="relative min-w-0 flex-1 bg-surface-canvas">
              <ErrorBoundary fallbackTitle="Canvas Error">
                {connectionState === "connecting" ? <StartupStatus zh={zh} /> : connectionState === "ready" && loadingCanvas ? (
                  <div role="status" className="flex h-full items-center justify-center gap-2 text-sm text-ink-secondary">
                    <LoaderCircle size={16} className="motion-safe:animate-spin" aria-hidden="true" />
                    {zh ? "正在打开画布…" : "Opening canvas…"}
                  </div>
                ) : connectionState === "connectionError" ? (
                  <div role="alert" className="flex h-full items-center justify-center px-6">
                    <EmptyState
                      icon={<AlertCircle size={16} aria-hidden="true" />}
                      title={zh ? "引擎连接失败" : "Engine connection failed"}
                      description={connectionError ?? undefined}
                      action={<Button variant="primary" onClick={() => void bootstrap(true)}>
                        {zh ? "重试连接 / 重启引擎" : "Retry / Restart Engine"}
                      </Button>}
                    />
                  </div>
                ) : detail ? (
                  <CanvasSlot active={!hideCanvas} />
                ) : activeCanvasId ? (
                  <div role="alert" className="flex h-full items-center justify-center">
                    <EmptyState
                      icon={<AlertCircle size={16} aria-hidden="true" />}
                      title={zh ? "无法打开画布" : "Could not open canvas"}
                      action={<Button onClick={() => void selectCanvas(activeCanvasId)}>{zh ? "重试" : "Retry"}</Button>}
                    />
                  </div>
                ) : (
                  <div className="flex h-full items-center justify-center">
                    <EmptyState
                      icon={<Box size={16} aria-hidden="true" />}
                      title="MemCanvas"
                      description={t.emptyStage}
                      action={
                        <div className="flex flex-wrap items-center justify-center gap-2">
                          <Button
                            variant="primary"
                            size="md"
                            onClick={() => openWorkspaceModal()}
                          >
                            {zh ? "打开项目" : "Open Project"}
                          </Button>
                          <Button
                            variant="secondary"
                            size="md"
                            onClick={openCreateCanvasModal}
                          >
                            {zh ? "新建空白画布" : "New Blank Canvas"}
                          </Button>
                        </div>
                      }
                    />
                  </div>
                )}
              </ErrorBoundary>
            </main>

            <ErrorBoundary fallbackTitle="Inspector Error">
              {connectionState === "ready" && !deskCanvas && <Suspense fallback={null}><RightInspector /></Suspense>}
            </ErrorBoundary>
          </div>}
          {(botVisible || visited.bots === deskKey) && connectionState === "ready" && (
            <div hidden={!botVisible} className="h-full" inert={!botVisible}>
              <ErrorBoundary key={workspaceDir} fallbackTitle="Bot">
                <Suspense fallback={<StartupStatus zh={zh} />}>
                  <BotHome key={deskKey} conversationCanvas={conversationCanvas} />
                </Suspense>
              </ErrorBoundary>
            </div>
          )}
          {hideCanvas && !botVisible && <ErrorBoundary key={page} fallbackTitle={page}>
            <Suspense fallback={null}>{page === "agents" ? <AgentsPage /> : <RepoPage />}</Suspense>
          </ErrorBoundary>}
        </div>
      </div>

      </CanvasSurface>

      {/* Native <dialog> Modals */}
      <PackCapsuleModal />
      <CreateCanvasModal />
      <QuickAddNodeModal />
      <WorkspaceModal />
      <WorkspaceTreeModal />
      <CapsuleDiffModal />
      <CommandPalette />
      <KeyboardShortcutsModal />

    </div>
    {settings && <SettingsPage />}
    <SwitchGuard />
    <ToastStack />
    </>
  );
}
