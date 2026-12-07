import { Box, Sparkles } from "lucide-react";
import { useEffect, useRef } from "react";

import { ErrorBoundary } from "./components/ErrorBoundary";
import { LeftSidebar } from "./components/LeftSidebar";
import { ToastStack } from "./components/ToastStack";
import { TopBar } from "./components/TopBar";
import { Button, EmptyState } from "./components/ui";
import { CanvasBoard } from "./features/canvas/CanvasBoard";
import { RightInspector } from "./features/inspector/RightInspector";
import { CapsuleDiffModal } from "./features/modals/CapsuleDiffModal";
import { CommandPalette } from "./features/modals/CommandPalette";
import { CreateCanvasModal } from "./features/modals/CreateCanvasModal";
import { PackCapsuleModal } from "./features/modals/PackCapsuleModal";
import { QuickAddNodeModal } from "./features/modals/QuickAddNodeModal";
import { SettingsModal } from "./features/modals/SettingsModal";
import { WorkspaceModal } from "./features/modals/WorkspaceModal";
import { WorkspaceTreeModal } from "./features/modals/WorkspaceTreeModal";
import { TRANSLATIONS } from "./i18n/translations";
import { useCanvasStore } from "./stores/useCanvasStore";
import { useInspectorStore } from "./stores/useInspectorStore";
import { useModalStore } from "./stores/useModalStore";
import { useWorkspaceStore } from "./stores/useWorkspaceStore";

export function App() {
  const locale = useWorkspaceStore((s) => s.locale);
  const workspaceDir = useWorkspaceStore((s) => s.workspace?.workspace_dir ?? null);
  const bootstrap = useWorkspaceStore((s) => s.bootstrap);
  const setWsConnected = useWorkspaceStore((s) => s.setWsConnected);
  const seedDemo = useWorkspaceStore((s) => s.seedDemo);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const detail = useCanvasStore((s) => s.detail);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);
  const handleServerEvent = useCanvasStore((s) => s.handleServerEvent);
  const resyncMissedEvents = useCanvasStore((s) => s.resyncMissedEvents);
  const resetEventSeq = useCanvasStore((s) => s.resetEventSeq);
  const clearImpact = useCanvasStore((s) => s.clearImpact);
  const clearExpandedResult = useCanvasStore((s) => s.clearExpandedResult);
  const cancelLinkMode = useCanvasStore((s) => s.cancelLinkMode);

  const resetForContextSwitch = useInspectorStore((s) => s.resetForContextSwitch);
  const openCommandPalette = useModalStore((s) => s.openCommandPalette);

  const prevWorkspaceDirRef = useRef<string | null>(null);
  const prevCanvasIdRef = useRef<string | null>(null);

  useEffect(() => {
    if (prevWorkspaceDirRef.current && workspaceDir && prevWorkspaceDirRef.current !== workspaceDir) {
      resetEventSeq();
      resetForContextSwitch({ clearCorpus: true });
    }
    prevWorkspaceDirRef.current = workspaceDir;
  }, [workspaceDir, resetEventSeq, resetForContextSwitch]);

  useEffect(() => {
    if (prevCanvasIdRef.current && activeCanvasId && prevCanvasIdRef.current !== activeCanvasId) {
      resetForContextSwitch({ clearCorpus: false });
    }
    prevCanvasIdRef.current = activeCanvasId;
  }, [activeCanvasId, resetForContextSwitch]);

  const t = TRANSLATIONS[locale];

  // Bootstrap API client + initial canvas + resilient WebSocket EventBus.
  useEffect(() => {
    let cleanupWs: (() => void) | undefined;
    let active = true;

    const start = async () => {
      const api = await bootstrap();
      if (!api || !active) return;

      const canvases = useWorkspaceStore.getState().canvases;
      const defaultId =
        canvases.find((c) => c.id === "media_app_arch")?.id ||
        canvases.find((c) => c.id === "comp_retrieval_proposal")?.id ||
        canvases[0]?.id ||
        null;
      if (defaultId) {
        await selectCanvas(defaultId);
      }

      cleanupWs = api.connectEvents(
        (ev) => handleServerEvent(ev),
        (ok) => setWsConnected(ok),
        () => void resyncMissedEvents()
      );
    };

    void start();
    return () => {
      active = false;
      cleanupWs?.();
    };
  }, [bootstrap, selectCanvas, handleServerEvent, setWsConnected, resyncMissedEvents]);

  // Global keyboard shortcuts (Cmd/Ctrl+K command palette, Esc clears overlays).
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const key = e.key.toLowerCase();
      const undo = (e.metaKey || e.ctrlKey) && key === "z" && !e.shiftKey;
      const redo = ((e.metaKey || e.ctrlKey) && key === "z" && e.shiftKey) ||
        (e.ctrlKey && !e.metaKey && key === "y" && !e.shiftKey);
      if (undo || redo) {
        const focused = document.activeElement;
        if (e.defaultPrevented || e.altKey || e.isComposing ||
          focused?.matches("input, textarea, select") ||
          (focused instanceof HTMLElement && focused.isContentEditable) ||
          document.querySelector("dialog[open]")) return;
        const history = useCanvasStore.getState();
        if (history.isApplyingHistory || !(undo ? history.canUndo : history.canRedo)) return;
        e.preventDefault();
        void (undo ? history.undo() : history.redo());
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        openCommandPalette();
      } else if (e.key === "Escape") {
        cancelLinkMode();
        clearImpact();
        clearExpandedResult();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [openCommandPalette, cancelLinkMode, clearImpact, clearExpandedResult]);

  return (
    <div className="flex h-screen w-full flex-col overflow-hidden bg-surface text-ink-primary">
      <TopBar />

      <div className="flex min-h-0 flex-1 overflow-hidden">
        <LeftSidebar />

        <main className="relative min-w-0 flex-1 bg-surface-subtle">
          <ErrorBoundary fallbackTitle="Canvas Error">
            {detail ? (
              <CanvasBoard />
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
                        onClick={async () => {
                          try {
                            const defaultId = await seedDemo("media_app");
                            if (defaultId) await selectCanvas(defaultId);
                          } catch (err) {
                            pushToast(err instanceof Error ? err.message : String(err), "error");
                          }
                        }}
                      >
                        <Sparkles size={14} aria-hidden="true" />
                        {locale === "zh" ? "加载音视频 App 架构示例" : "Load Media App Demo"}
                      </Button>
                      <Button
                        variant="secondary"
                        size="md"
                        onClick={async () => {
                          try {
                            const defaultId = await seedDemo("scientific");
                            if (defaultId) await selectCanvas(defaultId);
                          } catch (err) {
                            pushToast(err instanceof Error ? err.message : String(err), "error");
                          }
                        }}
                      >
                        {locale === "zh" ? "加载科研实验示例" : "Load Research Demo"}
                      </Button>
                    </div>
                  }
                />
              </div>
            )}
          </ErrorBoundary>
        </main>

        <ErrorBoundary fallbackTitle="Inspector Error">
          <RightInspector />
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

      <ToastStack />
    </div>
  );
}
