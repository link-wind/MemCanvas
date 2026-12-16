import { AlertCircle, Box, LoaderCircle } from "lucide-react";
import { useEffect, useLayoutEffect } from "react";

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
import { CanvasBoard } from "./features/canvas/CanvasBoard";
import { RightInspector } from "./features/inspector/RightInspector";
import { CapsuleDiffModal } from "./features/modals/CapsuleDiffModal";
import { CommandPalette } from "./features/modals/CommandPalette";
import { CreateCanvasModal } from "./features/modals/CreateCanvasModal";
import { KeyboardShortcutsModal } from "./features/modals/KeyboardShortcutsModal";
import { PackCapsuleModal } from "./features/modals/PackCapsuleModal";
import { QuickAddNodeModal } from "./features/modals/QuickAddNodeModal";
import { SettingsModal } from "./features/modals/SettingsModal";
import { WorkspaceModal } from "./features/modals/WorkspaceModal";
import { WorkspaceTreeModal } from "./features/modals/WorkspaceTreeModal";
import { TRANSLATIONS } from "./i18n/translations";
import { isCanvasReplayReadOnly, useCanvasStore } from "./stores/useCanvasStore";
import { useModalStore } from "./stores/useModalStore";
import { useWorkspaceStore } from "./stores/useWorkspaceStore";

const FOCUS_DRIFT_COOLDOWN_MS = 10_000;

export function App() {
  const locale = useWorkspaceStore((s) => s.locale);
  const client = useWorkspaceStore((s) => s.client);
  const connectionState = useWorkspaceStore((s) => s.connectionState);
  const connectionError = useWorkspaceStore((s) => s.connectionError);
  const bootstrap = useWorkspaceStore((s) => s.bootstrap);
  const setWsConnected = useWorkspaceStore((s) => s.setWsConnected);
  const syncSidebarWidth = useWorkspaceStore((s) => s.syncSidebarWidth);
  const syncThemeFromEnvironment = useWorkspaceStore((s) => s.syncThemeFromEnvironment);
  const gitBound = useWorkspaceStore((s) => Boolean(s.repoStatus?.bound && s.repoStatus.is_git_repo !== false));

  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const detail = useCanvasStore((s) => s.detail);
  const loadingCanvas = useCanvasStore((s) => s.loadingCanvas);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);
  const handleServerEvent = useCanvasStore((s) => s.handleServerEvent);
  const resyncMissedEvents = useCanvasStore((s) => s.resyncMissedEvents);
  const clearImpact = useCanvasStore((s) => s.clearImpact);
  const clearExpandedResult = useCanvasStore((s) => s.clearExpandedResult);
  const cancelLinkMode = useCanvasStore((s) => s.cancelLinkMode);

  const openCommandPalette = useModalStore((s) => s.openCommandPalette);
  const openWorkspaceModal = useModalStore((s) => s.openWorkspaceModal);
  const openCreateCanvasModal = useModalStore((s) => s.openCreateCanvasModal);
  const toggleShortcutsModal = useModalStore((s) => s.toggleShortcutsModal);

  const t = TRANSLATIONS[locale];
  const zh = locale === "zh";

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

  useEffect(() => {
    void bootstrap();
  }, [bootstrap]);

  useEffect(() => {
    if (!client || connectionState !== "ready") return;
    return client.connectEvents(
      handleServerEvent,
      (ok) => setWsConnected(ok, client),
      () => void resyncMissedEvents()
    );
  }, [client, connectionState, handleServerEvent, setWsConnected, resyncMissedEvents]);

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
        if (history.isApplyingHistory || isCanvasReplayReadOnly(history) || !(undo ? history.canUndo : history.canRedo)) return;
        e.preventDefault();
        void (undo ? history.undo() : history.redo());
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        openCommandPalette();
      } else if (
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
    <div className="flex h-screen w-full flex-col overflow-hidden bg-surface text-ink-primary">
      <TopBar />

      <div className="flex min-h-0 flex-1 overflow-hidden">
        {connectionState === "ready" && <LeftSidebar />}

        <main className="relative min-w-0 flex-1 bg-surface-canvas">
          <ErrorBoundary fallbackTitle="Canvas Error">
            {connectionState === "connecting" || (connectionState === "ready" && loadingCanvas) ? (
              <div role="status" className="flex h-full items-center justify-center gap-2 text-sm text-ink-secondary">
                <LoaderCircle size={16} className="motion-safe:animate-spin" aria-hidden="true" />
                {connectionState === "connecting"
                  ? (zh ? "正在连接引擎…" : "Connecting to engine…")
                  : (zh ? "正在打开画布…" : "Opening canvas…")}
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
              <CanvasBoard />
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
          {connectionState === "ready" && <RightInspector />}
        </ErrorBoundary>
      </div>

      {/* Native <dialog> Modals */}
      <PackCapsuleModal />
      <CreateCanvasModal />
      <QuickAddNodeModal />
      <WorkspaceModal />
      <SettingsModal />
      <WorkspaceTreeModal />
      <CapsuleDiffModal />
      <CommandPalette />
      <KeyboardShortcutsModal />

      <ToastStack />
    </div>
  );
}
