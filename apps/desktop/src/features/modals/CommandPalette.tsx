import { Search } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { downloadBlob } from "../../api/client";
import type { WorkspaceTreeCanvas } from "../../api/types";
import { Badge, cn, Dialog, isImeComposing } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { isCanvasReadOnly, useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

interface PaletteItem {
  id: string;
  label: string;
  group: string;
  searchText?: string;
  run: () => void;
}

export function CommandPalette() {
  const open = useModalStore((s) => s.commandPaletteOpen);
  const close = useModalStore((s) => s.closeCommandPalette);
  const openPackModal = useModalStore((s) => s.openPackModal);
  const openCreateCanvasModal = useModalStore((s) => s.openCreateCanvasModal);
  const openQuickAddNodeModal = useModalStore((s) => s.openQuickAddNodeModal);
  const openWorkspaceTreeModal = useModalStore((s) => s.openWorkspaceTreeModal);
  const openSettingsModal = useModalStore((s) => s.openSettingsModal);
  const openWorkspaceModal = useModalStore((s) => s.openWorkspaceModal);
  const openShortcutsModal = useModalStore((s) => s.openShortcutsModal);
  const openDriftSyncPanel = useModalStore((s) => s.openDriftSyncPanel);

  const locale = useWorkspaceStore((s) => s.locale);
  const canvases = useWorkspaceStore((s) => s.canvases);
  const workspaceDir = useWorkspaceStore((s) => s.workspace?.workspace_dir);
  const client = useWorkspaceStore((s) => s.client);
  const backupWorkspace = useWorkspaceStore((s) => s.backupWorkspace);
  const exportMarkdown = useWorkspaceStore((s) => s.exportActiveCanvasMarkdown);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const gitBound = useWorkspaceStore((s) => Boolean(s.repoStatus?.bound && s.repoStatus.is_git_repo !== false));
  const setRightSidebarOpen = useWorkspaceStore((s) => s.setRightSidebarOpen);
  const setLeftSidebarOpen = useWorkspaceStore((s) => s.setLeftSidebarOpen);
  const setLeftTab = useWorkspaceStore((s) => s.setLeftTab);
  const toggleMiniMap = useWorkspaceStore((s) => s.toggleMiniMap);
  const toggleLocale = useWorkspaceStore((s) => s.toggleLocale);
  const toggleThemeQuick = useWorkspaceStore((s) => s.toggleThemeQuick);

  const detail = useCanvasStore((s) => s.detail);
  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const isReplay = useCanvasStore(isCanvasReadOnly);
  const enterSnapshotReplay = useCanvasStore((s) => s.enterSnapshotReplay);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);
  const focusCanvasNode = useCanvasStore((s) => s.focusCanvasNode);
  const runTraceImpact = useCanvasStore((s) => s.runTraceImpact);

  const setRightPanelMode = useInspectorStore((s) => s.setRightPanelMode);

  const t = TRANSLATIONS[locale];
  const [query, setQuery] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const [activeIndex, setActiveIndex] = useState(0);
  const [treeCanvases, setTreeCanvases] = useState<WorkspaceTreeCanvas[]>([]);
  const [searchState, setSearchState] = useState<"loading" | "ready" | "error">("loading");

  useEffect(() => {
    if (!open) {
      setQuery("");
      setActiveIndex(0);
      return;
    }
    inputRef.current?.focus();
    setTreeCanvases([]);
    setSearchState(client && workspaceDir ? "loading" : "ready");
    let current = true;
    if (client && workspaceDir) {
      void client.getWorkspaceTree(true).then((tree) => {
        if (!current || tree.workspace.workspace_dir !== workspaceDir) return;
        setTreeCanvases(tree.canvases);
        setSearchState("ready");
      }).catch(() => {
        if (current) setSearchState("error");
      });
    }
    return () => { current = false; };
  }, [open, client, workspaceDir]);

  const items = useMemo<PaletteItem[]>(() => {
    const group = locale === "zh" ? "工作区" : "Workspace";
    const showError = (err: unknown) => pushToast(err instanceof Error ? err.message : String(err), "error");
    const actions: PaletteItem[] = [
      {
        id: "act-settings",
        label: locale === "zh" ? "打开设置" : "Open Settings",
        group,
        run: () => openSettingsModal(),
      },
      ...(isReplay
        ? [
            {
              id: "act-exit-replay",
              label: locale === "zh" ? "退出只读回放（返回 HEAD）" : "Exit Read-Only Replay (Back to HEAD)",
              group: locale === "zh" ? "操作" : "Action",
              run: () => void enterSnapshotReplay(null),
            },
          ]
        : [
            {
              id: "act-new-node",
              label: t.newNode,
              group: locale === "zh" ? "操作" : "Action",
              run: () => openQuickAddNodeModal(),
            },
            {
              id: "act-pack",
              label: t.packModalTitle,
              group: locale === "zh" ? "胶囊" : "Capsule",
              run: () => openPackModal(),
            },
          ]),
      {
        id: "act-impact",
        label: t.traceImpact,
        group: locale === "zh" ? "分析" : "Analysis",
        run: () => void runTraceImpact(),
      },
      {
        id: "act-workspace-tree",
        label: locale === "zh" ? "打开项目全局架构树" : "Open Project Architecture Tree",
        group: locale === "zh" ? "视图" : "View",
        run: () => openWorkspaceTreeModal(),
      },
      {
        id: "act-open-project",
        label: locale === "zh" ? "打开项目" : "Open Project",
        group,
        run: () => openWorkspaceModal(),
      },
      {
        id: "act-new-canvas",
        label: t.newCanvas,
        group: t.canvases,
        run: () => openCreateCanvasModal(),
      },
      {
        id: "act-tab-agent",
        label: t.tabAgent,
        group: locale === "zh" ? "面板" : "View",
        run: () => {
          setRightPanelMode("agent");
          setRightSidebarOpen(true);
        },
      },
      ...(detail
        ? [
            {
              id: "act-ai-context",
              label:
                locale === "zh"
                  ? "预览发给 AI 的画布上下文"
                  : "Preview AI Context (Sent Nodes & Budget)",
              group: locale === "zh" ? "面板" : "View",
              run: () => {
                setRightPanelMode("context");
                setRightSidebarOpen(true);
              },
            },
          ]
        : []),
      {
        id: "act-tab-assets",
        label: t.tabCorpus,
        group: locale === "zh" ? "面板" : "View",
        run: () => {
          setLeftTab("assets");
          setLeftSidebarOpen(true);
        },
      },
      {
        id: "act-minimap",
        label: locale === "zh" ? "切换画布小地图" : "Toggle MiniMap",
        group: locale === "zh" ? "视图" : "View",
        run: () => toggleMiniMap(),
      },
      {
        id: "act-theme",
        label: locale === "zh" ? "切换深色 / 浅色外观" : "Toggle Dark / Light Theme",
        group: locale === "zh" ? "偏好" : "Settings",
        run: () => toggleThemeQuick(),
      },
      {
        id: "act-locale",
        label: locale === "zh" ? "Switch to English" : "切换为中文",
        group: locale === "zh" ? "偏好" : "Settings",
        run: () => toggleLocale(),
      },
      {
        id: "act-shortcuts",
        label: locale === "zh" ? "查看键盘快捷键 (?)" : "Keyboard Shortcuts (?)",
        group: locale === "zh" ? "帮助" : "Help",
        run: () => openShortcutsModal(),
      },
    ];

    if (client) actions.push({
      id: "act-backup-workspace",
      label: locale === "zh" ? "备份工作区 ZIP" : "Backup Workspace ZIP",
      group,
      run: () => void backupWorkspace().catch(showError),
    });
    if (client && activeCanvasId) actions.push({
      id: "act-export-canvas",
      label: locale === "zh" ? "导出画布 Markdown" : "Export Canvas Markdown",
      group,
      run: () => void exportMarkdown(activeCanvasId).then(({ markdown, filename }) => {
        downloadBlob(new Blob([markdown], { type: "text/markdown;charset=utf-8" }), filename);
      }).catch(showError),
    });

    if (!isReplay && activeCanvasId && detail?.canvas.id === activeCanvasId && gitBound) {
      actions.unshift({
        id: "act-sync-drift",
        label: locale === "zh" ? "同步代码漂移" : "Sync Code Drift",
        group: locale === "zh" ? "分析" : "Analysis",
        run: () => openDriftSyncPanel(activeCanvasId),
      });
    }

    const canvasItems: PaletteItem[] = canvases.map((c) => ({
      id: `cvs-${c.id}`,
      label: c.title,
      group: t.canvases,
      searchText: c.description.toLowerCase(),
      run: () => {
        useWorkspaceStore.getState().showDeskTool("canvas");
        if (useCanvasStore.getState().activeCanvasId !== c.id) void selectCanvas(c.id);
      },
    }));

    const currentCanvas = detail ? [{
      id: detail.canvas.id,
      title: detail.canvas.title,
      nodes: detail.nodes.filter((node) => node.status !== "archived").map((node) => ({
        ...node,
        attachment_paths: node.attachments?.map((attachment) => attachment.uri),
      })),
    }] : [];
    const searchableCanvases = [...currentCanvas, ...treeCanvases.filter((canvas) => canvas.id !== detail?.canvas.id)];
    const nodeItems: PaletteItem[] = searchableCanvases.flatMap((canvas) => canvas.nodes.map((node) => ({
      id: `node-${canvas.id}-${node.id}`,
      label: node.title,
      group: `${t.nodeKinds[node.kind] ?? node.kind} · ${canvas.title}`,
      searchText: [node.kind, node.content ?? "", ...(node.attachment_paths ?? [])].join("\n").toLowerCase(),
      run: async () => {
        if (useCanvasStore.getState().detail?.canvas.id !== canvas.id) await selectCanvas(canvas.id);
        if (useCanvasStore.getState().detail?.canvas.id !== canvas.id) return;
        focusCanvasNode(node.id);
        setRightPanelMode("auto");
        setRightSidebarOpen(true);
      },
    })));

    return [...actions, ...canvasItems, ...nodeItems];
  }, [
    t,
    locale,
    canvases,
    detail,
    activeCanvasId,
    isReplay,
    enterSnapshotReplay,
    gitBound,
    openQuickAddNodeModal,
    openPackModal,
    openWorkspaceTreeModal,
    openWorkspaceModal,
    openSettingsModal,
    openShortcutsModal,
    client,
    backupWorkspace,
    exportMarkdown,
    pushToast,
    openDriftSyncPanel,
    runTraceImpact,
    openCreateCanvasModal,
    setRightPanelMode,
    setRightSidebarOpen,
    setLeftTab,
    setLeftSidebarOpen,
    toggleMiniMap,
    toggleLocale,
    selectCanvas,
    focusCanvasNode,
    treeCanvases,
  ]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return items.slice(0, 12);
    const terms = q.split(/\s+/);
    return items
      .filter((it) => {
        const text = `${it.label.toLowerCase()}\n${it.group.toLowerCase()}\n${it.searchText ?? ""}`;
        return terms.every((term) => text.includes(term));
      })
      .sort((a, b) => Number(b.label.toLowerCase().includes(q)) - Number(a.label.toLowerCase().includes(q)));
  }, [items, query]);
  const highlightedIndex = Math.min(activeIndex, filtered.length - 1);
  const activeOptionId = highlightedIndex >= 0 ? `cmdk-option-${highlightedIndex}` : undefined;
  useEffect(() => {
    if (open && activeOptionId) {
      document.getElementById(activeOptionId)?.scrollIntoView?.({ block: "nearest" });
    }
  }, [open, activeOptionId]);

  const activate = (item: PaletteItem) => {
    close();
    if (item.id.startsWith("node-") || [
      "act-new-node", "act-impact", "act-tab-agent", "act-ai-context", "act-tab-assets",
      "act-pack", "act-minimap", "act-exit-replay", "act-sync-drift",
    ].includes(item.id)) useWorkspaceStore.getState().showDeskTool("canvas");
    item.run();
  };

  return (
    <Dialog open={open} onClose={close} title={t.commandPaletteHint} size="sm">
      <div className="flex items-center gap-2 border-b border-border-subtle px-4 py-2.5">
        <Search size={14} className="shrink-0 text-ink-muted" aria-hidden="true" />
        <label htmlFor="cmdk-search" className="sr-only">
          {t.commandPalettePlaceholder}
        </label>
        <input
          id="cmdk-search"
          ref={inputRef}
          autoFocus
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={open}
          aria-controls="cmdk-results"
          aria-activedescendant={activeOptionId}
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setActiveIndex(0);
          }}
          placeholder={t.commandPalettePlaceholder}
          onKeyDown={(e) => {
            if (!filtered.length || isImeComposing(e)) return;
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
              e.preventDefault();
              const step = e.key === "ArrowDown" ? 1 : -1;
              setActiveIndex((highlightedIndex + step + filtered.length) % filtered.length);
            } else if (e.key === "Enter") {
              e.preventDefault();
              activate(filtered[highlightedIndex]);
            }
          }}
          className="w-full rounded-sm border-none bg-transparent text-[13.5px] text-ink-primary placeholder:text-ink-placeholder focus-visible:outline-2 focus-visible:outline-accent-link"
        />
      </div>

      <div id="cmdk-results" role="listbox" aria-label={t.commandPalettePlaceholder} className="max-h-72 overflow-y-auto p-1.5">
        {filtered.length === 0 ? (
          <p role="status" className="py-6 text-center text-xs text-ink-muted">
            {searchState === "loading"
              ? (locale === "zh" ? "正在加载项目节点…" : "Loading project nodes…")
              : searchState === "error"
                ? (locale === "zh" ? "无法读取其他画布，重新打开搜索可重试。" : "Could not load other canvases. Reopen search to retry.")
                : (locale === "zh" ? "没有匹配的结果" : "No matching results")}
          </p>
        ) : (
          filtered.map((item, index) => (
            <button
              id={`cmdk-option-${index}`}
              key={item.id}
              type="button"
              role="option"
              aria-selected={index === highlightedIndex}
              tabIndex={-1}
              onClick={() => activate(item)}
              className={cn(
                "flex w-full items-center justify-between gap-2 rounded-sm px-2.5 py-2 text-left text-xs transition-colors hover:bg-surface-muted cursor-pointer",
                index === highlightedIndex && "bg-surface-active"
              )}
            >
              <span className="truncate font-medium text-ink-primary">{item.label}</span>
              <Badge tone="neutral">{item.group}</Badge>
            </button>
          ))
        )}
      </div>
    </Dialog>
  );
}
