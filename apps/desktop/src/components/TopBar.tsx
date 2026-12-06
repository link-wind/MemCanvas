import {
  Box,
  FolderOpen,
  Languages,
  PanelLeft,
  PanelRight,
  Search,
  Sparkles,
} from "lucide-react";

import { TRANSLATIONS } from "../i18n/translations";
import { isTauriRuntime, pickWorkspaceFolder } from "../platform/bridge";
import { useCanvasStore } from "../stores/useCanvasStore";
import { useModalStore } from "../stores/useModalStore";
import { useWorkspaceStore } from "../stores/useWorkspaceStore";
import { Badge, Button, cn, IconButton } from "./ui";

export function TopBar() {
  const locale = useWorkspaceStore((s) => s.locale);
  const workspace = useWorkspaceStore((s) => s.workspace);
  const wsConnected = useWorkspaceStore((s) => s.wsConnected);
  const leftSidebarOpen = useWorkspaceStore((s) => s.leftSidebarOpen);
  const rightSidebarOpen = useWorkspaceStore((s) => s.rightSidebarOpen);
  const toggleLeftSidebar = useWorkspaceStore((s) => s.toggleLeftSidebar);
  const toggleRightSidebar = useWorkspaceStore((s) => s.toggleRightSidebar);
  const toggleLocale = useWorkspaceStore((s) => s.toggleLocale);
  const openWorkspaceDir = useWorkspaceStore((s) => s.openWorkspaceDir);
  const seedDemo = useWorkspaceStore((s) => s.seedDemo);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const detail = useCanvasStore((s) => s.detail);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);
  const openCommandPalette = useModalStore((s) => s.openCommandPalette);
  const openWorkspaceModal = useModalStore((s) => s.openWorkspaceModal);

  const t = TRANSLATIONS[locale];

  const handleOpenWorkspace = async () => {
    if (isTauriRuntime()) {
      const folder = await pickWorkspaceFolder();
      if (!folder) return;
      try {
        const canvases = await openWorkspaceDir(folder);
        await selectCanvas(canvases[0]?.id ?? null);
      } catch (err) {
        pushToast(err instanceof Error ? err.message : String(err), "error");
      }
      return;
    }
    openWorkspaceModal();
  };

  const handleSeedDemo = async (template: "media_app" | "scientific" = "media_app") => {
    try {
      const defaultId = await seedDemo(template);
      if (defaultId) {
        await selectCanvas(defaultId);
      }
      pushToast(t.loadDemo, "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  };

  return (
    <header className="flex h-12 shrink-0 items-center justify-between gap-3 border-b border-border-subtle bg-surface px-3">
      {/* Left: sidebar toggle + brand breadcrumb */}
      <div className="flex min-w-0 items-center gap-1.5">
        <IconButton
          aria-label="Toggle left sidebar"
          size="sm"
          active={leftSidebarOpen}
          onClick={toggleLeftSidebar}
        >
          <PanelLeft size={16} aria-hidden="true" />
        </IconButton>

        <div className="ml-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-sm bg-accent-primary text-white">
          <Box size={14} aria-hidden="true" />
        </div>
        <span className="text-[13px] font-semibold tracking-tight text-ink-primary">
          MemCanvas
        </span>

        {workspace && (
          <>
            <span className="text-xs text-ink-faint" aria-hidden="true">
              /
            </span>
            <Button
              variant="ghost"
              size="sm"
              title={workspace.workspace_dir}
              onClick={() => void handleOpenWorkspace()}
              className="max-w-[160px] px-1.5 text-ink-secondary"
            >
              <FolderOpen size={14} className="shrink-0 text-ink-muted" aria-hidden="true" />
              <span className="truncate">{workspace.name || workspace.workspace_dir}</span>
            </Button>
          </>
        )}

        {detail && (
          <>
            <span className="text-xs text-ink-faint" aria-hidden="true">
              /
            </span>
            <span className="truncate text-xs font-medium text-ink-primary">
              {detail.canvas.title}
            </span>
            <Badge tone="neutral" className="mc-tabular font-mono font-medium">
              v{detail.canvas.latest_version} · rev {detail.canvas.working_rev}
            </Badge>
          </>
        )}
      </div>

      {/* Right: command palette, demo, i18n, WS status, right panel toggle */}
      <div className="flex shrink-0 items-center gap-1.5">
        <Button
          variant="secondary"
          size="sm"
          onClick={openCommandPalette}
          className="bg-surface-subtle text-ink-muted hover:text-ink-primary"
        >
          <Search size={14} aria-hidden="true" />
          <span className="hidden sm:inline">{t.commandPaletteHint}</span>
          <kbd className="ml-1 rounded-sm border border-border-subtle bg-surface px-1 font-mono text-[11px] text-ink-muted">
            ⌘K
          </kbd>
        </Button>

        <Button variant="ghost" size="sm" onClick={() => void handleSeedDemo("media_app")}>
          <Sparkles size={14} aria-hidden="true" />
          <span className="hidden md:inline">{t.loadDemo}</span>
        </Button>

        <Button
          variant="ghost"
          size="sm"
          aria-label="Switch language"
          onClick={toggleLocale}
        >
          <Languages size={14} aria-hidden="true" />
          <span>{locale === "zh" ? "中文" : "EN"}</span>
        </Button>

        <div
          className={cn(
            "inline-flex h-7 items-center gap-1.5 rounded-full border px-2 text-xs font-medium",
            wsConnected
              ? "border-success-border bg-success-bg text-success-ink"
              : "border-danger-border bg-danger-bg text-danger-ink"
          )}
          title={wsConnected ? t.wsLive : t.wsOffline}
        >
          <span
            className={cn(
              "h-1.5 w-1.5 rounded-full",
              wsConnected ? "bg-claim-accent" : "bg-danger-ink"
            )}
            aria-hidden="true"
          />
          <span className="hidden sm:inline">{wsConnected ? t.wsLive : t.wsOffline}</span>
        </div>

        <IconButton
          aria-label="Toggle right inspector"
          size="sm"
          active={rightSidebarOpen}
          onClick={toggleRightSidebar}
        >
          <PanelRight size={16} aria-hidden="true" />
        </IconButton>
      </div>
    </header>
  );
}
