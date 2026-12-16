import {
  Check,
  ChevronRight,
  FolderOpen,
  GitBranch,
  GitFork,
  Languages,
  Map as MapIcon,
  Moon,
  PanelLeft,
  PanelRight,
  Search,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Sun,
  WifiOff,
} from "lucide-react";

import { useEffect, useRef, useState } from "react";

import type { CanvasLintFinding } from "../api/types";
import { DriftSyncPanel, driftSyncPanelId } from "../features/canvas/DriftSyncPanel";
import { TRANSLATIONS } from "../i18n/translations";
import { isMacTauri } from "../platform/bridge";
import { useCanvasStore } from "../stores/useCanvasStore";
import { useInspectorStore } from "../stores/useInspectorStore";
import { useModalStore } from "../stores/useModalStore";
import { useWorkspaceStore } from "../stores/useWorkspaceStore";
import { buildCanvasHierarchyTree } from "./canvasHierarchy";
import {
  Badge,
  Button,
  cn,
  hasOpenModalOrMenu,
  IconButton,
  isImeComposing,
  resolveTheme,
  runCanvasViewTransition,
  SelectMenu,
  type SelectMenuOption,
} from "./ui";

const CRITICAL_LINT_CODES = new Set([
  "STALE_CODE_REF",
  "MISSING_CODE_REF",
  "DEPENDENCY_CYCLE",
  "DANGLING_EDGE",
  "STALE_CAPSULE_IMPORT",
  "UNREPORTED_CONTRADICTION",
  "DIAMOND_VERSION_SKEW",
  "CONSTRAINT_KEY_CONFLICT",
  "UNSATISFIED_ASSUMPTION",
  "SEMANTIC_CONTRACT_CONFLICT",
]);

const LINT_CODE_LABELS: Record<string, { zh: string; en: string }> = {
  STALE_CODE_REF: { zh: "源码指纹漂移", en: "Code drift" },
  MISSING_CODE_REF: { zh: "源码文件缺失", en: "Missing code file" },
  DEPENDENCY_CYCLE: { zh: "循环依赖", en: "Dependency cycle" },
  DANGLING_EDGE: { zh: "悬空连线", en: "Dangling edge" },
  STALE_CAPSULE_IMPORT: { zh: "胶囊版本过期", en: "Outdated capsule" },
  UNREPORTED_CONTRADICTION: { zh: "未披露冲突", en: "Unreported conflict" },
  DIAMOND_VERSION_SKEW: { zh: "菱形依赖版本冲突", en: "Diamond version skew" },
  CONSTRAINT_KEY_CONFLICT: { zh: "跨胶囊约束冲突", en: "Constraint conflict" },
  UNSATISFIED_ASSUMPTION: { zh: "前置假设未满足", en: "Unsatisfied assumption" },
  SEMANTIC_CONTRACT_CONFLICT: { zh: "语义契约冲突", en: "Semantic conflict" },
  DUPLICATE_EDGE: { zh: "重复连线", en: "Duplicate edge" },
  SELF_LOOP_EDGE: { zh: "自环连线", en: "Self-loop edge" },
  SEMANTIC_RELATION_MISMATCH: { zh: "关系类型建议", en: "Relation mismatch" },
  ISOLATED_NODE: { zh: "孤立节点", en: "Isolated node" },
  STALE_NODE_CITATION: { zh: "节点引用过期", en: "Stale citation" },
  OVERLOADED_MODULE: { zh: "模块信息偏密", en: "Dense module" },
  UNGROUNDED_EVIDENCE: { zh: "证据缺少出处", en: "Ungrounded evidence" },
  UNSUPPORTED_CLAIM: { zh: "主张缺少支撑", en: "Unsupported claim" },
  NO_CAVEAT_OR_COUNTEREVIDENCE: { zh: "缺少边界或反例", en: "Missing caveat" },
  CANVAS_NEEDS_COMPACT: { zh: "建议折叠为胶囊", en: "Consider compacting" },
  UNREPORTED_QUALIFIER: { zh: "未披露限定条件", en: "Unreported qualifier" },
  SUPERSEDED_NODE_EXPORTED: { zh: "导出了已替代节点", en: "Superseded export" },
};

function isCriticalFinding(f: CanvasLintFinding): boolean {
  return f.severity === "error" || CRITICAL_LINT_CODES.has(f.code);
}

function formatLintLabel(code: string, locale: "zh" | "en"): string {
  return LINT_CODE_LABELS[code]?.[locale] ?? code;
}

export function TopBar() {
  const locale = useWorkspaceStore((s) => s.locale);
  const connectionState = useWorkspaceStore((s) => s.connectionState);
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
  const themePreference = useWorkspaceStore((s) => s.themePreference);
  const systemTheme = useWorkspaceStore((s) => s.systemTheme);
  const toggleThemeQuick = useWorkspaceStore((s) => s.toggleThemeQuick);
  const resolvedTheme = resolveTheme(themePreference, systemTheme);
  const openWorkspaceDir = useWorkspaceStore((s) => s.openWorkspaceDir);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const detail = useCanvasStore((s) => s.detail);
  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const breadcrumbs = useCanvasStore((s) => s.breadcrumbs);
  const lintResult = useCanvasStore((s) => s.lintResult);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);
  const focusCanvasNode = useCanvasStore((s) => s.focusCanvasNode);
  const setHoveredNodeId = useCanvasStore((s) => s.setHoveredNodeId);
  const navigateBreadcrumb = useCanvasStore((s) => s.navigateBreadcrumb);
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
  const criticalFindings = lintFindings.filter(isCriticalFinding);
  const hintFindings = lintFindings.filter((f) => !isCriticalFinding(f));
  const warningFindings = lintFindings.filter(
    (f) => f.severity === "warning" || f.severity === "error"
  );
  const lintBadgeCount = lintFindings.length > 99 ? "99+" : String(lintFindings.length);
  const lintSummaryLabel =
    locale === "zh"
      ? criticalFindings.length > 0
        ? `画布诊断：${criticalFindings.length} 项风险，${hintFindings.length} 条建议`
        : `画布诊断：${lintFindings.length} 条结构建议`
      : criticalFindings.length > 0
        ? `Canvas diagnostics: ${criticalFindings.length} risks, ${hintFindings.length} hints`
        : `Canvas diagnostics: ${lintFindings.length} hints`;
  const driftCanvasId = detail?.canvas.id === activeCanvasId && repoStatus?.bound && repoStatus.is_git_repo !== false
    ? activeCanvasId
    : null;
  const driftOpen = Boolean(driftCanvasId && driftSyncCanvasId === driftCanvasId);
  const driftWarningCount = (repoStatus?.stale_code_ref_count ?? 0) + (repoStatus?.missing_code_ref_count ?? 0);
  const driftCount = driftWarningCount + (repoStatus?.dirty_files?.length ?? 0);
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
      if (
        event.key !== "Escape" ||
        event.defaultPrevented ||
        isImeComposing(event) ||
        hasOpenModalOrMenu()
      ) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      closeDriftSyncPanel();
      driftRef.current?.querySelector("button")?.focus();
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown, true);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown, true);
    };
  }, [driftOpen, closeDriftSyncPanel]);

  useEffect(() => {
    if (!lintOpen) return;
    const onDocClick = (ev: MouseEvent) => {
      if (lintPopoverRef.current && !lintPopoverRef.current.contains(ev.target as Node)) {
        setLintOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (
        event.key !== "Escape" ||
        event.defaultPrevented ||
        isImeComposing(event) ||
        hasOpenModalOrMenu()
      ) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      setLintOpen(false);
      lintPopoverRef.current?.querySelector("button")?.focus();
    };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKeyDown, true);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKeyDown, true);
    };
  }, [lintOpen]);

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
      value: "open_project",
      label: locale === "zh" ? "打开项目…" : "Open Project…",
      icon: <FolderOpen size={13} aria-hidden="true" />,
      dividerBefore: knownWorkspaces.length > 0,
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
    } else if (action === "open_project") openWorkspaceModal();
    else if (action === "toggle_minimap") toggleMiniMap();
    else if (action === "toggle_locale") toggleLocale();
  };

  const macOverlay = isMacTauri();

  return (
    <header
      data-tauri-drag-region={macOverlay ? "" : undefined}
      className={cn(
        "flex h-12 shrink-0 items-center justify-between gap-3 border-b border-border-subtle bg-surface pr-3",
        macOverlay ? "pl-[76px]" : "pl-3"
      )}
    >
      {/* Left: sidebar toggle + workspace menu + interactive drill-down breadcrumbs */}
      <div className="flex min-w-0 items-center gap-1.5">
        <IconButton
          aria-label={locale === "zh" ? "切换左侧边栏" : "Toggle left sidebar"}
          size="sm"
          active={leftSidebarOpen}
          onClick={toggleLeftSidebar}
        >
          <PanelLeft size={16} aria-hidden="true" />
        </IconButton>

        <SelectMenu
          ariaLabel={locale === "zh" ? "工作区菜单" : "Workspace menu"}
          options={workspaceMenuOptions}
          onSelect={handleWorkspaceAction}
          showCheckmark={false}
          variant="ghost"
          size="sm"
          className="px-2 text-ink-primary"
          menuClassName="w-64"
          triggerLabel={
            <span className="inline-flex min-w-0 items-center gap-2" title={workspace?.workspace_dir}>
              <img
                src="/favicon.png"
                alt=""
                aria-hidden="true"
                className="h-6 w-6 shrink-0 rounded-[6px]"
              />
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
          <nav
            data-tauri-drag-region={macOverlay ? "" : undefined}
            aria-label={locale === "zh" ? "画布层级导航" : "Canvas breadcrumb"}
            className="flex min-w-0 items-center gap-1"
          >
            <ChevronRight size={14} className="shrink-0 text-icon-muted" aria-hidden="true" />
            {breadcrumbs.map((crumb) => (
              <span key={crumb.id} className="flex min-w-0 items-center gap-1">
                <button
                  type="button"
                  onClick={() => void runCanvasViewTransition("out", () => navigateBreadcrumb(crumb.id))}
                  className="max-w-[180px] truncate rounded-sm px-2 py-1 text-[13.5px] font-medium text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
                >
                  {crumb.title}
                </button>
                <ChevronRight size={14} className="shrink-0 text-icon-muted" aria-hidden="true" />
              </span>
            ))}
            <span
              data-tauri-drag-region={macOverlay ? "" : undefined}
              aria-current="page"
              className="truncate px-1 text-[13.5px] font-semibold text-ink-primary"
            >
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
              onClick={() => {
                if (!lintOpen && driftOpen) closeDriftSyncPanel();
                setLintOpen((o) => !o);
              }}
              aria-label={lintSummaryLabel}
              aria-haspopup="dialog"
              aria-expanded={lintOpen}
              title={lintSummaryLabel}
              className={cn(
                "relative inline-flex h-8 w-8 items-center justify-center rounded-sm border transition-colors cursor-pointer",
                lintOpen
                  ? "border-border-strong bg-surface-muted text-ink-primary"
                  : "border-border-subtle bg-surface-subtle text-ink-secondary hover:border-border-default hover:text-ink-primary"
              )}
            >
              {criticalFindings.length > 0 ? (
                <ShieldAlert size={15} className="text-danger-ink" aria-hidden="true" />
              ) : (
                <ShieldCheck size={15} aria-hidden="true" />
              )}
              <span
                aria-hidden="true"
                className={cn(
                  "mc-tabular absolute -right-1 -top-1 inline-flex h-4 min-w-4 items-center justify-center rounded-full px-1 text-[10px] font-semibold leading-none text-accent-primary-ink ring-2 ring-surface",
                  criticalFindings.length > 0
                    ? "bg-danger-accent"
                    : warningFindings.length > 0
                      ? "bg-warning-accent"
                      : "bg-ink-muted"
                )}
              >
                {lintBadgeCount}
              </span>
            </button>

            {lintOpen && (
              <div
                role="dialog"
                data-mc-overlay="true"
                aria-label={locale === "zh" ? "画布结构与语义诊断" : "Canvas Diagnostics"}
                className="absolute right-0 top-10 z-40 w-[396px] max-w-[90vw] rounded-md border border-border-default bg-surface p-3 shadow-md"
              >
                <div className="mb-2.5 flex items-center justify-between gap-2 border-b border-border-subtle pb-2">
                  <span className="text-[13px] font-semibold text-ink-primary">
                    {locale === "zh" ? "画布诊断" : "Canvas Diagnostics"}
                  </span>
                  <div className="flex items-center gap-1.5">
                    {criticalFindings.length > 0 && (
                      <Badge tone="danger">
                        {locale === "zh"
                          ? `${criticalFindings.length} 风险`
                          : `${criticalFindings.length} risks`}
                      </Badge>
                    )}
                    {hintFindings.length > 0 && (
                      <Badge tone="neutral">
                        {locale === "zh"
                          ? `${hintFindings.length} 建议`
                          : `${hintFindings.length} hints`}
                      </Badge>
                    )}
                  </div>
                </div>

                <div className="max-h-72 space-y-3 overflow-y-auto pr-0.5">
                  {[
                    {
                      key: "critical",
                      title: locale === "zh" ? "需关注风险" : "Action Required",
                      items: criticalFindings,
                    },
                    {
                      key: "hints",
                      title: locale === "zh" ? "结构建议" : "Structure Hints",
                      items: hintFindings,
                    },
                  ]
                    .filter((group) => group.items.length > 0)
                    .map((group) => (
                      <div key={group.key} className="space-y-1.5">
                        {criticalFindings.length > 0 && hintFindings.length > 0 && (
                          <div className="px-0.5 text-[11px] font-semibold text-ink-muted">
                            {group.title}
                          </div>
                        )}
                        <ul className="m-0 list-none space-y-1.5 p-0">
                          {group.items.map((f, idx) => (
                            <li
                              key={`${f.code}-${f.node_id ?? idx}-${idx}`}
                              onMouseEnter={() => {
                                if (f.node_id) setHoveredNodeId(f.node_id);
                              }}
                              onMouseLeave={() => {
                                if (f.node_id) setHoveredNodeId(null);
                              }}
                              className="rounded-sm border border-border-subtle bg-surface-subtle p-2.5 text-xs transition-colors hover:border-border-default"
                            >
                              <div className="mb-1 flex items-center justify-between gap-2">
                                <Badge
                                  tone={
                                    isCriticalFinding(f)
                                      ? "danger"
                                      : f.severity === "warning"
                                        ? "warning"
                                        : "neutral"
                                  }
                                  title={f.code}
                                >
                                  {formatLintLabel(f.code, locale)}
                                </Badge>
                                {f.node_id && (
                                  <button
                                    type="button"
                                    onClick={() => {
                                      if (f.node_id) focusCanvasNode(f.node_id);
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
                    ))}
                </div>
              </div>
            )}
          </div>
        )}

        {connectionState === "ready" && !wsConnected && (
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

        <IconButton
          aria-label={
            resolvedTheme === "dark"
              ? locale === "zh"
                ? "切换到浅色外观"
                : "Switch to light theme"
              : locale === "zh"
                ? "切换到深色外观"
                : "Switch to dark theme"
          }
          title={
            resolvedTheme === "dark"
              ? locale === "zh"
                ? "切换到浅色外观"
                : "Switch to light theme"
              : locale === "zh"
                ? "切换到深色外观"
                : "Switch to dark theme"
          }
          size="sm"
          onClick={(e) => {
            const rect = e.currentTarget.getBoundingClientRect();
            toggleThemeQuick({
              x: rect.left + rect.width / 2,
              y: rect.top + rect.height / 2,
            });
          }}
        >
          {resolvedTheme === "dark" ? (
            <Sun size={15} aria-hidden="true" />
          ) : (
            <Moon size={15} aria-hidden="true" />
          )}
        </IconButton>

        <IconButton aria-label={settingsLabel} title={settingsLabel} size="sm" onClick={() => openSettings()}>
          <Settings size={16} aria-hidden="true" />
        </IconButton>

        <IconButton
          aria-label={locale === "zh" ? "切换右侧面板" : "Toggle right panel"}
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
