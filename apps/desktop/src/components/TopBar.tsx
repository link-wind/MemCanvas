import {
  AlertTriangle,
  Box,
  Check,
  ChevronRight,
  FolderOpen,
  FolderPlus,
  GitBranch,
  GitFork,
  Languages,
  Map as MapIcon,
  PanelLeft,
  PanelRight,
  Search,
  Settings,
  Sparkles,
  WifiOff,
} from "lucide-react";

import { useEffect, useRef, useState } from "react";

import { DriftSyncPanel, driftSyncPanelId } from "../features/canvas/DriftSyncPanel";
import { TRANSLATIONS } from "../i18n/translations";
import { isTauriRuntime, pickWorkspaceFolder } from "../platform/bridge";
import { useCanvasStore } from "../stores/useCanvasStore";
import { useInspectorStore } from "../stores/useInspectorStore";
import { useModalStore } from "../stores/useModalStore";
import { useWorkspaceStore } from "../stores/useWorkspaceStore";
import { buildCanvasHierarchyTree } from "./canvasHierarchy";
import { Badge, Button, IconButton, SelectMenu, type SelectMenuOption } from "./ui";

export function TopBar() {
  const locale = useWorkspaceStore((s) => s.locale);
  const workspace = useWorkspaceStore((s) => s.workspace);
  const repoStatus = useWorkspaceStore((s) => s.repoStatus);
  const wsConnected = useWorkspaceStore((s) => s.wsConnected);
  const leftSidebarOpen = useWorkspaceStore((s) => s.leftSidebarOpen);
  const rightSidebarOpen = useWorkspaceStore((s) => s.rightSidebarOpen);
  const showMiniMap = useWorkspaceStore((s) => s.showMiniMap);
  const toggleLeftSidebar = useWorkspaceStore((s) => s.toggleLeftSidebar);
  const toggleRightSidebar = useWorkspaceStore((s) => s.toggleRightSidebar);
  const toggleMiniMap = useWorkspaceStore((s) => s.toggleMiniMap);
  const toggleLocale = useWorkspaceStore((s) => s.toggleLocale);
  const openWorkspaceDir = useWorkspaceStore((s) => s.openWorkspaceDir);
  const seedDemo = useWorkspaceStore((s) => s.seedDemo);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const detail = useCanvasStore((s) => s.detail);
  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const breadcrumbs = useCanvasStore((s) => s.breadcrumbs);
  const lintResult = useCanvasStore((s) => s.lintResult);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);
  const setSelectedNodeId = useCanvasStore((s) => s.setSelectedNodeId);
  const navigateBreadcrumb = useCanvasStore((s) => s.navigateBreadcrumb);
  const runTraceImpact = useCanvasStore((s) => s.runTraceImpact);
  const setRightSidebarOpen = useWorkspaceStore((s) => s.setRightSidebarOpen);
  const setRightPanelMode = useInspectorStore((s) => s.setRightPanelMode);

  const openCommandPalette = useModalStore((s) => s.openCommandPalette);
  const openSettings = useModalStore((s) => s.openSettingsModal);
  const settingsLabel = locale === "zh" ? "设置" : "Settings";
  const openWorkspaceModal = useModalStore((s) => s.openWorkspaceModal);
  const openWorkspaceTreeModal = useModalStore((s) => s.openWorkspaceTreeModal);
  const driftSyncCanvasId = useModalStore((s) => s.driftSyncCanvasId);
  const openDriftSyncPanel = useModalStore((s) => s.openDriftSyncPanel);
  const closeDriftSyncPanel = useModalStore((s) => s.closeDriftSyncPanel);

  const t = TRANSLATIONS[locale];
  const [lintOpen, setLintOpen] = useState(false);
  const lintPopoverRef = useRef<HTMLDivElement | null>(null);
  const driftRef = useRef<HTMLDivElement>(null);
  const lintFindings = lintResult?.findings ?? [];
  const warningFindings = lintFindings.filter(
    (f) => f.severity === "warning" || f.severity === "error"
  );
  const staleNodes = lintResult?.stale_artifact_node_ids ?? [];
  const driftCanvasId = detail?.canvas.id === activeCanvasId && (workspace?.repo_root || staleNodes.length)
    ? activeCanvasId
    : null;
  const driftOpen = Boolean(driftCanvasId && driftSyncCanvasId === driftCanvasId);
  const driftWarningCount = (repoStatus?.stale_code_ref_count ?? 0) + (repoStatus?.missing_code_ref_count ?? 0);
  const driftCount = driftWarningCount + (repoStatus?.dirty_files.length ?? 0);
  const driftLabel = locale === "zh" ? "同步漂移" : "Drift Sync";

  useEffect(() => {
    if (driftSyncCanvasId && driftSyncCanvasId !== activeCanvasId) closeDriftSyncPanel();
  }, [activeCanvasId, driftSyncCanvasId, closeDriftSyncPanel]);

  useEffect(() => {
    if (!driftOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!driftRef.current?.contains(event.target as Node)) closeDriftSyncPanel();
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || !driftRef.current?.contains(document.activeElement)) return;
      event.stopPropagation();
      closeDriftSyncPanel();
      driftRef.current?.querySelector("button")?.focus();
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [driftOpen, closeDriftSyncPanel]);

  useEffect(() => {
    if (!lintOpen) return;
    const onDocClick = (ev: MouseEvent) => {
      if (lintPopoverRef.current && !lintPopoverRef.current.contains(ev.target as Node)) {
        setLintOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [lintOpen]);

  const handleOpenWorkspace = async () => {
    if (isTauriRuntime()) {
      const folder = await pickWorkspaceFolder();
      if (!folder) return;
      try {
        const canvases = await openWorkspaceDir(folder);
        const edges = useWorkspaceStore.getState().workspace?.hierarchy_edges ?? [];
        const firstRootId = buildCanvasHierarchyTree(canvases, edges)[0]?.canvas.id ?? canvases[0]?.id ?? null;
        await selectCanvas(firstRootId);
      } catch (err) {
        pushToast(err instanceof Error ? err.message : String(err), "error");
      }
      return;
    }
    openWorkspaceModal("open");
  };

  const handleSeedDemo = async (template: "media_app" | "scientific") => {
    try {
      const defaultId = await seedDemo(template);
      if (defaultId) {
        await selectCanvas(defaultId);
      }
      pushToast(
        template === "media_app"
          ? locale === "zh"
            ? "已加载音视频 App 示例"
            : "Loaded Media App demo"
          : locale === "zh"
            ? "已加载科研实验示例"
            : "Loaded Research demo",
        "success"
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  };

  const knownWorkspaces = workspace?.known_workspaces ?? [];
  const workspaceMenuOptions: Array<SelectMenuOption<string>> = [
    ...knownWorkspaces.map((wsItem) => {
      const isCur = wsItem.workspace_dir === workspace?.workspace_dir;
      return {
        value: `ws:${wsItem.workspace_dir}`,
        label: wsItem.name,
        description: isCur
          ? locale === "zh"
            ? "当前工作区"
            : "Current workspace"
          : wsItem.workspace_dir,
        icon: isCur ? (
          <Check size={13} className="text-accent-link" aria-hidden="true" />
        ) : (
          <FolderOpen size={13} aria-hidden="true" />
        ),
      };
    }),
    {
      value: "import_repo",
      label: locale === "zh" ? "导入已有项目 (.memcanvas/)…" : "Import Existing Repo (.memcanvas/)…",
      description: locale === "zh" ? "一步初始化并接入代码库" : "One-step mid-project onboarding",
      icon: <GitBranch size={13} aria-hidden="true" />,
      dividerBefore: knownWorkspaces.length > 0,
    },
    {
      value: "new_project_workspace",
      label: locale === "zh" ? "新建项目工作区…" : "New Project Workspace…",
      description: workspace?.workspaces_root,
      icon: <FolderPlus size={13} aria-hidden="true" />,
    },
    {
      value: "open_workspace",
      label: locale === "zh" ? "打开其他工作区目录…" : "Open Workspace Folder…",
      description: workspace?.workspace_dir,
      icon: <FolderOpen size={13} aria-hidden="true" />,
    },
    {
      value: "bind_repo",
      label: locale === "zh" ? "绑定代码仓库 / 初始化项目…" : "Bind Code Repo / Init Project…",
      icon: <GitBranch size={13} aria-hidden="true" />,
    },
    {
      value: "demo_media",
      label: locale === "zh" ? "加载音视频 App 示例" : "Load Media App Demo",
      icon: <Sparkles size={13} aria-hidden="true" />,
      dividerBefore: true,
    },
    {
      value: "demo_research",
      label: locale === "zh" ? "加载科研实验示例" : "Load Research Demo",
      icon: <Sparkles size={13} aria-hidden="true" />,
    },
    {
      value: "toggle_minimap",
      label: showMiniMap
        ? locale === "zh"
          ? "隐藏小地图"
          : "Hide MiniMap"
        : locale === "zh"
          ? "显示小地图"
          : "Show MiniMap",
      icon: <MapIcon size={13} aria-hidden="true" />,
      dividerBefore: true,
    },
    {
      value: "settings",
      label: settingsLabel,
      icon: <Settings size={13} aria-hidden="true" />,
    },
    {
      value: "toggle_locale",
      label: locale === "zh" ? "Switch to English" : "切换为中文",
      icon: <Languages size={13} aria-hidden="true" />,
    },
  ];

  const handleWorkspaceAction = (action: string) => {
    if (action.startsWith("ws:")) {
      const targetDir = action.slice(3);
      if (targetDir && targetDir !== workspace?.workspace_dir) {
        void openWorkspaceDir(targetDir)
          .then((canvases) => {
            const edges = useWorkspaceStore.getState().workspace?.hierarchy_edges ?? [];
            const firstRootId =
              buildCanvasHierarchyTree(canvases, edges)[0]?.canvas.id ?? canvases[0]?.id ?? null;
            return selectCanvas(firstRootId);
          })
          .catch((err) => pushToast(err instanceof Error ? err.message : String(err), "error"));
      }
    } else if (action === "import_repo") openWorkspaceModal("import");
    else if (action === "new_project_workspace") openWorkspaceModal();
    else if (action === "open_workspace") void handleOpenWorkspace();
    else if (action === "bind_repo") openWorkspaceModal("repo");
    else if (action === "demo_media") void handleSeedDemo("media_app");
    else if (action === "demo_research") void handleSeedDemo("scientific");
    else if (action === "toggle_minimap") toggleMiniMap();
    else if (action === "settings") openSettings();
    else if (action === "toggle_locale") toggleLocale();
  };

  return (
    <header className="flex h-12 shrink-0 items-center justify-between gap-3 border-b border-border-subtle bg-surface px-3">
      {/* Left: sidebar toggle + workspace menu + interactive drill-down breadcrumbs */}
      <div className="flex min-w-0 items-center gap-1.5">
        <IconButton
          aria-label="Toggle left sidebar"
          size="sm"
          active={leftSidebarOpen}
          onClick={toggleLeftSidebar}
        >
          <PanelLeft size={16} aria-hidden="true" />
        </IconButton>

        <SelectMenu
          ariaLabel="Workspace menu"
          options={workspaceMenuOptions}
          onSelect={handleWorkspaceAction}
          showCheckmark={false}
          variant="ghost"
          size="sm"
          className="px-2 text-ink-primary"
          menuClassName="w-64"
          triggerLabel={
            <span className="inline-flex min-w-0 items-center gap-2" title={workspace?.workspace_dir}>
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-[6px] bg-accent-primary text-white">
                <Box size={13} aria-hidden="true" />
              </span>
              <span className="hidden text-xs font-medium text-ink-muted sm:inline">
                MemCanvas
              </span>
              <span className="max-w-[160px] truncate rounded-sm border border-border-subtle bg-surface-subtle px-2 py-0.5 text-xs font-semibold text-ink-primary">
                {workspace?.name ?? "default_workspace"}
              </span>
            </span>
          }
        />

        {detail && (
          <nav aria-label="Canvas breadcrumb" className="flex min-w-0 items-center gap-1">
            <ChevronRight size={14} className="shrink-0 text-ink-faint" aria-hidden="true" />
            {breadcrumbs.map((crumb) => (
              <span key={crumb.id} className="flex min-w-0 items-center gap-1">
                <button
                  type="button"
                  onClick={() => void navigateBreadcrumb(crumb.id)}
                  className="max-w-[180px] truncate rounded-sm px-2 py-1 text-[13.5px] font-medium text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
                >
                  {crumb.title}
                </button>
                <ChevronRight size={14} className="shrink-0 text-ink-faint" aria-hidden="true" />
              </span>
            ))}
            <span className="truncate px-1 text-[13.5px] font-semibold text-ink-primary">
              {detail.canvas.title}
            </span>
          </nav>
        )}
      </div>

      {/* Right: full lint diagnostics, Command Palette, right panel toggle */}
      <div className="flex shrink-0 items-center gap-2">
        {lintFindings.length > 0 && (
          <div ref={lintPopoverRef} className="relative">
            <button
              type="button"
              onClick={() => setLintOpen((o) => !o)}
              className={
                warningFindings.length > 0
                  ? "inline-flex h-8 items-center gap-1.5 rounded-sm border border-warning-border bg-warning-bg px-2.5 text-[13px] font-medium text-warning-ink transition-colors hover:border-warning-ink cursor-pointer"
                  : "inline-flex h-8 items-center gap-1.5 rounded-sm border border-border-subtle bg-surface-subtle px-2.5 text-[13px] font-medium text-ink-secondary transition-colors hover:border-border-default hover:text-ink-primary cursor-pointer"
              }
              title={
                locale === "zh"
                  ? "查看当前画布结构与语义体检诊断"
                  : "Inspect canvas structural & semantic diagnostics"
              }
            >
              <AlertTriangle size={14} aria-hidden="true" />
              <span>
                {warningFindings.length > 0
                  ? locale === "zh"
                    ? `体检警告 (${warningFindings.length})`
                    : `Lint (${warningFindings.length})`
                  : locale === "zh"
                    ? `建议 (${lintFindings.length})`
                    : `Hints (${lintFindings.length})`}
              </span>
            </button>

            {lintOpen && (
              <div className="absolute right-0 top-10 z-40 w-[390px] max-w-[90vw] rounded-md border border-border-default bg-surface p-3 shadow-lg">
                <div className="mb-2 flex items-center justify-between gap-2 border-b border-border-subtle pb-2">
                  <span className="text-[13px] font-semibold text-ink-primary">
                    {locale === "zh" ? "画布结构与语义体检" : "Canvas Lint Diagnostics"}
                  </span>
                  <div className="flex items-center gap-1.5">
                    {staleNodes.length > 0 && (
                      <button
                        type="button"
                        onClick={() => {
                          setLintOpen(false);
                          void runTraceImpact(staleNodes[0]);
                        }}
                        className="rounded-sm border border-danger-border bg-danger-bg px-2 py-0.5 text-xs font-medium text-danger-ink hover:opacity-90 cursor-pointer"
                      >
                        {locale === "zh" ? "追踪漂移影响" : "Trace Drift"}
                      </button>
                    )}
                    <Badge tone={warningFindings.length > 0 ? "warning" : "neutral"}>
                      {lintFindings.length}
                    </Badge>
                  </div>
                </div>

                <ul className="m-0 max-h-72 list-none space-y-1.5 overflow-y-auto p-0">
                  {lintFindings.map((f, idx) => (
                    <li
                      key={`${f.code}-${f.node_id ?? idx}-${idx}`}
                      className="rounded-sm border border-border-subtle bg-surface-subtle p-2 text-xs"
                    >
                      <div className="mb-1 flex items-center justify-between gap-2">
                        <Badge
                          tone={
                            f.severity === "error"
                              ? "danger"
                              : f.severity === "warning"
                                ? "warning"
                                : "neutral"
                          }
                          className="font-mono text-[11px]"
                        >
                          {f.code}
                        </Badge>
                        {f.node_id && (
                          <button
                            type="button"
                            onClick={() => {
                              setSelectedNodeId(f.node_id);
                              setRightPanelMode("auto");
                              setRightSidebarOpen(true);
                              setLintOpen(false);
                            }}
                            className="font-medium text-accent-link hover:underline cursor-pointer"
                          >
                            {locale === "zh" ? "定位节点 →" : "Focus →"}
                          </button>
                        )}
                      </div>
                      <p className="m-0 leading-relaxed text-ink-secondary">{f.message}</p>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {!wsConnected && (
          <span
            className="inline-flex h-8 items-center gap-1.5 rounded-sm border border-danger-border bg-danger-bg px-2.5 text-[13px] font-medium text-danger-ink"
            title={t.wsOffline}
          >
            <WifiOff size={14} aria-hidden="true" />
            <span>{t.wsOffline}</span>
          </span>
        )}

        {driftCanvasId && (
          <div ref={driftRef}>
            <Button
              size="sm"
              aria-label={driftLabel}
              aria-haspopup="dialog"
              aria-expanded={driftOpen}
              aria-controls={driftOpen ? driftSyncPanelId : undefined}
              title={driftLabel}
              className="px-2.5"
              onClick={() => {
                if (driftOpen) closeDriftSyncPanel();
                else {
                  setLintOpen(false);
                  openDriftSyncPanel(driftCanvasId);
                }
              }}
            >
              <GitBranch size={14} aria-hidden="true" />
              <span className="hidden max-w-24 truncate md:inline">{repoStatus?.branch || driftLabel}</span>
              {driftCount > 0 && (
                <Badge tone={driftWarningCount > 0 ? "warning" : "neutral"} className="px-1.5 py-0">
                  {driftCount}
                </Badge>
              )}
            </Button>
            {driftOpen && (
              <DriftSyncPanel
                key={JSON.stringify([workspace?.workspace_dir, workspace?.repo_root, driftCanvasId])}
                canvasId={driftCanvasId}
                onClose={() => {
                  closeDriftSyncPanel();
                  driftRef.current?.querySelector("button")?.focus();
                }}
              />
            )}
          </div>
        )}

        <button
          type="button"
          onClick={openWorkspaceTreeModal}
          className="inline-flex h-8 items-center gap-1.5 rounded-sm border border-border-subtle bg-surface-subtle px-2.5 text-[13px] font-medium text-ink-secondary transition-colors hover:border-border-default hover:text-ink-primary cursor-pointer"
          title={locale === "zh" ? "查看项目全局架构树" : "Open Project Architecture Tree"}
        >
          <GitFork size={14} aria-hidden="true" />
          <span className="hidden md:inline">{locale === "zh" ? "架构树" : "Tree"}</span>
        </button>

        <button
          type="button"
          onClick={openCommandPalette}
          aria-label={t.commandPaletteHint}
          className="inline-flex h-8 items-center gap-2 rounded-sm border border-border-subtle bg-surface-subtle px-3 text-[13px] text-ink-muted transition-colors hover:border-border-default hover:text-ink-primary cursor-pointer"
        >
          <Search size={14} aria-hidden="true" />
          <kbd className="font-mono text-xs text-ink-muted">⌘K</kbd>
        </button>

        <IconButton aria-label={settingsLabel} title={settingsLabel} size="sm" onClick={() => openSettings()}>
          <Settings size={16} aria-hidden="true" />
        </IconButton>

        <IconButton
          aria-label="Toggle right panel"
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
