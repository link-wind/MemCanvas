import { useCallback, useEffect, useState, type DragEvent, type ReactNode } from "react";
import { Columns2, Rows2, Square, X } from "lucide-react";
import { Button, IconButton, ResizeHandle } from "../../components/ui";

export type WorktreeTabKind = "file" | "diff" | "session";
export interface WorktreeTab {
  id: string;
  kind: WorktreeTabKind;
  title: string;
  path?: string;
  compare?: "working" | "staged" | "unstaged" | "untracked" | "branch";
  sessionId?: string;
}

export interface WorktreeSplitState {
  tabs: WorktreeTab[];
  activePrimaryId: string | null;
  splitDirection: "none" | "row" | "column";
  activeSecondaryId: string | null;
  ratio: number;
}

const DEFAULT_LAYOUT: WorktreeSplitState = {
  tabs: [],
  activePrimaryId: null,
  splitDirection: "none",
  activeSecondaryId: null,
  ratio: 0.5,
};

function storageKey(workspaceDir: string, checkoutId?: string) {
  return JSON.stringify(["mc:wt-layout:v1", workspaceDir, checkoutId || "main"]);
}

export function loadWorktreeLayout(workspaceDir: string, checkoutId?: string): WorktreeSplitState {
  try {
    const raw = localStorage.getItem(storageKey(workspaceDir, checkoutId));
    if (!raw) return DEFAULT_LAYOUT;
    const parsed = JSON.parse(raw) as Partial<WorktreeSplitState>;
    return {
      tabs: Array.isArray(parsed.tabs) ? parsed.tabs : [],
      activePrimaryId: parsed.activePrimaryId ?? null,
      splitDirection:
        parsed.splitDirection === "row" || parsed.splitDirection === "column"
          ? parsed.splitDirection
          : "none",
      activeSecondaryId: parsed.activeSecondaryId ?? null,
      ratio: typeof parsed.ratio === "number" ? Math.max(0.2, Math.min(0.8, parsed.ratio)) : 0.5,
    };
  } catch {
    return DEFAULT_LAYOUT;
  }
}

export function saveWorktreeLayout(
  workspaceDir: string,
  checkoutId: string | undefined,
  state: WorktreeSplitState,
) {
  try {
    localStorage.setItem(storageKey(workspaceDir, checkoutId), JSON.stringify(state));
  } catch {
    /* ignore quota errors */
  }
}

export function useWorktreeLayout(workspaceDir: string, checkoutId?: string) {
  const [layout, setLayout] = useState<WorktreeSplitState>(() =>
    loadWorktreeLayout(workspaceDir, checkoutId),
  );

  useEffect(() => {
    setLayout(loadWorktreeLayout(workspaceDir, checkoutId));
  }, [workspaceDir, checkoutId]);

  const update = useCallback(
    (fn: (prev: WorktreeSplitState) => WorktreeSplitState) => {
      setLayout((prev) => {
        const next = fn(prev);
        saveWorktreeLayout(workspaceDir, checkoutId, next);
        return next;
      });
    },
    [workspaceDir, checkoutId],
  );

  const openTab = useCallback(
    (tab: WorktreeTab, pane: "primary" | "secondary" = "primary") => {
      update((prev) => {
        const exists = prev.tabs.some((t) => t.id === tab.id);
        const tabs = exists ? prev.tabs.map((t) => (t.id === tab.id ? tab : t)) : [...prev.tabs, tab];
        if (pane === "secondary") {
          return {
            ...prev,
            tabs,
            splitDirection: prev.splitDirection === "none" ? "row" : prev.splitDirection,
            activeSecondaryId: tab.id,
          };
        }
        return { ...prev, tabs, activePrimaryId: tab.id };
      });
    },
    [update],
  );

  const closeTab = useCallback(
    (tabId: string) => {
      update((prev) => {
        const tabs = prev.tabs.filter((t) => t.id !== tabId);
        const activePrimaryId =
          prev.activePrimaryId === tabId ? (tabs[0]?.id ?? null) : prev.activePrimaryId;
        const activeSecondaryId =
          prev.activeSecondaryId === tabId ? null : prev.activeSecondaryId;
        return {
          ...prev,
          tabs,
          activePrimaryId,
          activeSecondaryId,
          splitDirection: activeSecondaryId ? prev.splitDirection : "none",
        };
      });
    },
    [update],
  );

  const split = useCallback(
    (direction: "row" | "column", secondaryTabId?: string) => {
      update((prev) => {
        const second =
          secondaryTabId ??
          prev.activeSecondaryId ??
          prev.tabs.find((t) => t.id !== prev.activePrimaryId)?.id ??
          prev.activePrimaryId;
        return {
          ...prev,
          splitDirection: direction,
          activeSecondaryId: second,
        };
      });
    },
    [update],
  );

  const mergeSingle = useCallback(() => {
    update((prev) => ({ ...prev, splitDirection: "none", activeSecondaryId: null }));
  }, [update]);

  const resize = useCallback(
    (deltaRatio: number) => {
      update((prev) => ({ ...prev, ratio: Math.max(0.2, Math.min(0.8, prev.ratio + deltaRatio)) }));
    },
    [update],
  );

  return { layout, openTab, closeTab, split, mergeSingle, resize };
}

export function WorktreeSplitContainer({
  layout,
  zh,
  onSelectTab,
  onCloseTab,
  onSplit,
  onMerge,
  onResize,
  renderTab,
}: {
  layout: WorktreeSplitState;
  zh: boolean;
  onSelectTab: (tab: WorktreeTab, pane: "primary" | "secondary") => void;
  onCloseTab: (tabId: string) => void;
  onSplit: (direction: "row" | "column", tabId?: string) => void;
  onMerge: () => void;
  onResize: (deltaRatio: number) => void;
  renderTab: (tab: WorktreeTab | undefined, pane: "primary" | "secondary") => ReactNode;
}) {
  const [draggingId, setDraggingId] = useState<string | null>(null);
  const primary = layout.tabs.find((t) => t.id === layout.activePrimaryId)
    ?? layout.tabs.find(t => t.id !== layout.activeSecondaryId);
  const secondary = layout.tabs.find((t) => t.id === layout.activeSecondaryId);

  function handleDrop(e: DragEvent<HTMLDivElement>, zone: "right" | "bottom") {
    e.preventDefault();
    const id = e.dataTransfer.getData("text/plain") || draggingId;
    setDraggingId(null);
    if (!id) return;
    onSplit(zone === "right" ? "row" : "column", id);
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {layout.tabs.length > 0 && (
        <div
          className="flex items-center gap-1 overflow-x-auto border-b border-border-subtle bg-surface-subtle px-2 py-1 text-xs"
          role="tablist"
          aria-label={zh ? "工作树标签" : "Worktree tabs"}
        >
          {layout.tabs.map((tab) => {
            const active = tab.id === primary?.id;
            return (
              <div
                key={tab.id}
                draggable
                onDragStart={(e) => {
                  setDraggingId(tab.id);
                  e.dataTransfer.setData("text/plain", tab.id);
                }}
                onDragEnd={() => setDraggingId(null)}
                className={
                  "flex items-center gap-1 rounded-sm border px-2 py-0.5 " +
                  (active
                    ? "border-border-default bg-surface text-ink-primary"
                    : "border-transparent text-ink-muted hover:bg-surface-muted")
                }
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => onSelectTab(tab, "primary")}
                  className="max-w-44 truncate"
                >
                  {tab.title}
                </button>
                <button
                  type="button"
                  aria-label={zh ? `关闭 ${tab.title}` : `Close ${tab.title}`}
                  onClick={() => onCloseTab(tab.id)}
                  className="opacity-60 hover:opacity-100"
                >
                  <X size={12} />
                </button>
              </div>
            );
          })}
          <div className="ml-auto flex items-center gap-1">
            <IconButton
              aria-label={zh ? "左右分栏" : "Split right"}
              active={layout.splitDirection === "row"}
              onClick={() => onSplit("row")}
            >
              <Columns2 size={14} />
            </IconButton>
            <IconButton
              aria-label={zh ? "上下分栏" : "Split down"}
              active={layout.splitDirection === "column"}
              onClick={() => onSplit("column")}
            >
              <Rows2 size={14} />
            </IconButton>
            {layout.splitDirection !== "none" && (
              <Button size="xs" variant="ghost" onClick={onMerge}>
                <Square size={12} /> {zh ? "合回单栏" : "Single pane"}
              </Button>
            )}
          </div>
        </div>
      )}

      <div
        className={
          "relative flex min-h-0 flex-1 " +
          (layout.splitDirection === "column" ? "flex-col" : "flex-row")
        }
      >
        <div
          className="flex min-h-0 min-w-0 flex-col"
          style={
            layout.splitDirection === "none"
              ? { flex: 1 }
              : { flexBasis: `${Math.round(layout.ratio * 100)}%`, flexGrow: 0, flexShrink: 0 }
          }
        >
          {renderTab(primary, "primary")}
        </div>

        {layout.splitDirection !== "none" && (
          <>
            <ResizeHandle
              ariaLabel={zh ? "调整工作树分栏" : "Resize worktree split"}
              value={Math.round(layout.ratio * 100)}
              min={20}
              max={80}
              direction={1}
              onResize={(nextPct) => onResize(nextPct / 100 - layout.ratio)}
              onReset={() => onResize(0.5 - layout.ratio)}
            />
            <div className="flex min-h-0 min-w-0 flex-1 flex-col border-l border-border-subtle">
              {renderTab(secondary, "secondary")}
            </div>
          </>
        )}

        {draggingId && (
          <div className="pointer-events-auto absolute inset-0 flex justify-end bg-black/5">
            <div
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => handleDrop(e, "right")}
              className="flex w-1/3 items-center justify-center border-2 border-dashed border-accent-link bg-surface/80 text-xs"
            >
              {zh ? "拖放至右侧分栏" : "Drop to split right"}
            </div>
            <div
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => handleDrop(e, "bottom")}
              className="flex w-1/3 items-center justify-center border-2 border-dashed border-accent-link bg-surface/80 text-xs"
            >
              {zh ? "拖放至下侧分栏" : "Drop to split down"}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
