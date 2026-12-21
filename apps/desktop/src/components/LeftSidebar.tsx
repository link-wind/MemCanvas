import {
  AlertTriangle,
  Box,
  CornerDownRight,
  GitCompare,
  Layers,
  Paperclip,
  Plus,
  Trash2,
} from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";

import type { CanvasModel } from "../api/types";
import { CorpusProvenanceTab } from "../features/inspector/CorpusProvenanceTab";
import { TRANSLATIONS } from "../i18n/translations";
import { useCanvasStore } from "../stores/useCanvasStore";
import { useModalStore } from "../stores/useModalStore";
import {
  MAX_LEFT_SIDEBAR_WIDTH,
  MIN_LEFT_SIDEBAR_WIDTH,
  useWorkspaceStore,
} from "../stores/useWorkspaceStore";
import { buildCanvasHierarchyTree, groupCapsulesBySource } from "./canvasHierarchy";
import { Button, cn, Dialog, IconButton, ResizeHandle, SegmentedControl } from "./ui";

export function LeftSidebar({ embedded = false, outline }: { embedded?: boolean; outline?: ReactNode }) {
  const locale = useWorkspaceStore((s) => s.locale);
  const workspace = useWorkspaceStore((s) => s.workspace);
  const canvases = useWorkspaceStore((s) => s.canvases);
  const capsules = useWorkspaceStore((s) => s.capsules);
  const leftSidebarOpen = useWorkspaceStore((s) => s.leftSidebarOpen);
  const leftSidebarWidth = useWorkspaceStore((s) => s.leftSidebarWidth);
  const setLeftSidebarWidth = useWorkspaceStore((s) => s.setLeftSidebarWidth);
  const resetLeftSidebarWidth = useWorkspaceStore((s) => s.resetLeftSidebarWidth);
  const leftTab = useWorkspaceStore((s) => s.leftTab);
  const setLeftTab = useWorkspaceStore((s) => s.setLeftTab);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const detail = useCanvasStore((s) => s.detail);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);
  const deleteCanvas = useCanvasStore((s) => s.deleteCanvas);
  const importCapsule = useCanvasStore((s) => s.importCapsule);

  const [deleteTarget, setDeleteTarget] = useState<CanvasModel | null>(null);
  const [deleting, setDeleting] = useState(false);

  const openCreateCanvasModal = useModalStore((s) => s.openCreateCanvasModal);
  const openDiffModal = useModalStore((s) => s.openDiffModal);

  const t = TRANSLATIONS[locale];

  const canvasTitleById = useMemo(
    () => new Map(canvases.map((c) => [c.id, c.title])),
    [canvases]
  );

  const importedCapsuleIds = useMemo(
    () => new Set(detail?.imports.map((imp) => imp.capsule_id) ?? []),
    [detail]
  );

  const treeRows = useMemo(
    () => buildCanvasHierarchyTree(canvases, workspace?.hierarchy_edges ?? []),
    [canvases, workspace?.hierarchy_edges]
  );

  const groupedCapsules = useMemo(() => groupCapsulesBySource(capsules), [capsules]);

  if (!embedded && !leftSidebarOpen) return null;

  return (
    <>
    <aside
      aria-label={t.canvases}
      style={embedded ? undefined : { width: `${leftSidebarWidth}px` }}
      className="flex shrink-0 flex-col border-r border-border-subtle bg-surface-subtle"
    >
      {/* Top Segmented Switch: Canvases | Assets */}
      <div className="shrink-0 border-b border-border-subtle px-3 py-2.5">
        <SegmentedControl
          ariaLabel="Navigation view"
          value={leftTab}
          onChange={setLeftTab}
          fullWidth
          size="sm"
          options={[
            {
              value: "canvases",
              label: locale === "zh" ? "画布" : "Canvases",
              icon: <Layers size={14} aria-hidden="true" />,
            },
            {
              value: "assets",
              label: t.tabCorpus,
              icon: <Paperclip size={14} aria-hidden="true" />,
            },
          ]}
        />
      </div>

      {leftTab === "assets" ? (
        <div className="flex min-h-0 flex-1 flex-col bg-surface">
          <CorpusProvenanceTab key={workspace?.workspace_dir} />
        </div>
      ) : (
        <div className="flex-1 overflow-y-auto">
          {/* Canvases List (clean human titles, zero internal IDs) */}
          <section className="p-3">
            <div className="mb-2 flex items-center justify-between px-1.5">
              <span className="text-xs font-medium text-ink-muted">{t.canvases}</span>
              <IconButton aria-label={t.newCanvas} size="sm" onClick={openCreateCanvasModal}>
                <Plus size={15} aria-hidden="true" />
              </IconButton>
            </div>

            <ul className="m-0 flex list-none flex-col gap-1 p-0" role="list">
              {treeRows.map((row) => {
                const c = row.canvas;
                const isActive = c.id === activeCanvasId;
                const stat = workspace?.canvas_stats?.[c.id];
                const nodeCount = stat?.active_node_count ?? 0;
                const verTag = row.importedVersion
                  ? `@v${row.importedVersion}`
                  : c.latest_version > 0
                    ? `v${c.latest_version}`
                    : null;

                return (
                  <li key={row.key} className="group/canvas relative flex items-center">
                    <button
                      type="button"
                      onClick={() => {
                        if (!embedded || !isActive) void selectCanvas(c.id, { parentCanvasId: row.parentId ?? undefined });
                      }}
                      style={{ paddingLeft: `${10 + row.depth * 14}px` }}
                      className={cn(
                        "flex min-w-0 flex-1 items-center justify-between gap-2 rounded-sm py-2 pr-2.5 text-left transition-colors duration-150 cursor-pointer",
                        canvases.length > 1 && "pr-8",
                        isActive
                          ? "bg-surface text-ink-primary shadow-xs"
                          : "text-ink-secondary hover:bg-surface-muted hover:text-ink-primary"
                      )}
                    >
                      <span className="flex min-w-0 items-center gap-1.5">
                        {row.depth > 0 && (
                          <CornerDownRight
                            size={12}
                            className="shrink-0 text-icon-muted"
                            aria-hidden="true"
                          />
                        )}
                        <span
                          className={cn(
                            "truncate",
                            row.depth === 0 ? "text-[13.5px]" : "text-[13px]",
                            isActive ? "font-semibold" : "font-medium"
                          )}
                        >
                          {c.title}
                        </span>
                      </span>
                      <span className="flex shrink-0 items-center gap-1">
                        {nodeCount > 0 && (
                          <span className="mc-tabular rounded-sm bg-surface-muted/80 px-1.5 py-0.5 text-xs text-ink-muted">
                            {nodeCount}
                          </span>
                        )}
                        {verTag && (
                          <span className="mc-tabular rounded-sm bg-capsule-bg/70 px-1.5 py-0.5 font-mono text-xs text-capsule-ink">
                            {verTag}
                          </span>
                        )}
                      </span>
                    </button>
                    {canvases.length > 1 && (
                      <button
                        type="button"
                        aria-label={
                          locale === "zh" ? `删除画布 ${c.title}` : `Delete canvas ${c.title}`
                        }
                        onClick={(e) => {
                          e.stopPropagation();
                          setDeleteTarget(c);
                        }}
                        className="absolute right-1.5 inline-flex h-6 w-6 items-center justify-center rounded-sm text-icon-muted opacity-0 transition-opacity group-hover/canvas:opacity-100 focus-visible:opacity-100 hover:bg-danger-bg hover:text-danger-ink cursor-pointer"
                      >
                        <Trash2 size={13} aria-hidden="true" />
                      </button>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>

          {outline}
          {/* Capsules Library (grouped per source canvas; latest version + quick diff/import) */}
          {groupedCapsules.length > 0 && (
            <section className="border-t border-border-subtle p-3">
              <div className="mb-2 flex items-center justify-between px-1.5">
                <span className="text-xs font-medium text-ink-muted">{t.capsuleLibrary}</span>
                <span className="mc-tabular text-xs text-ink-muted">
                  {groupedCapsules.length}
                </span>
              </div>

              <ul className="m-0 flex list-none flex-col gap-2 p-0" role="list">
                {groupedCapsules.map(({ sourceCanvasId, latest, versions }) => {
                  const mountedNode = detail
                    ? detail.nodes.find(
                        (n) =>
                          n.status !== "archived" &&
                          n.kind === "capsule" &&
                          n.metadata.source_canvas_id === sourceCanvasId
                      ) ?? null
                    : null;
                  const mountedVersion =
                    mountedNode && typeof mountedNode.metadata.source_version === "number"
                      ? mountedNode.metadata.source_version
                      : null;
                  const isImportedAny =
                    Boolean(mountedNode) || versions.some((v) => importedCapsuleIds.has(v.id));
                  const canUpgrade =
                    Boolean(mountedNode) &&
                    mountedVersion !== null &&
                    latest.source_version > mountedVersion;
                  const isSameSource = detail?.canvas.id === sourceCanvasId;
                  const importedCapsuleId = mountedNode && typeof mountedNode.metadata.capsule_id === "string"
                    ? mountedNode.metadata.capsule_id
                    : null;
                  const compareFromId = canUpgrade
                    ? importedCapsuleId ?? versions.find((cap) => cap.source_version === mountedVersion)?.id
                    : versions[1]?.id;
                  const caveatCount = latest.system_caveat_refs.length;
                  const displayTitle = canvasTitleById.get(sourceCanvasId) || sourceCanvasId;

                  return (
                    <li
                      key={sourceCanvasId}
                      className="rounded-sm border border-border-subtle bg-surface px-3 py-2.5 transition-colors hover:border-border-default"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="inline-flex min-w-0 items-center gap-2">
                          <Box size={14} className="shrink-0 text-capsule-ink" aria-hidden="true" />
                          <span className="truncate text-[13.5px] font-medium text-ink-primary">
                            {displayTitle}
                          </span>
                        </span>
                        <span className="flex shrink-0 items-center gap-1.5">
                          {caveatCount > 0 && (
                            <span
                              title={t.caveatCount(caveatCount)}
                              className="inline-flex items-center gap-0.5 rounded-full bg-warning-bg px-2 py-0.5 text-xs font-semibold text-warning-ink"
                            >
                              <AlertTriangle size={11} aria-hidden="true" />
                              {caveatCount}
                            </span>
                          )}
                          <span className="mc-tabular font-mono text-xs text-ink-muted">
                            v{latest.source_version}
                          </span>
                        </span>
                      </div>

                      <div className="mt-1.5 flex items-center justify-between gap-2">
                        <span className="truncate text-xs text-ink-muted">
                          {canUpgrade
                            ? locale === "zh"
                              ? `当前挂载 v${mountedVersion}（可升级）`
                              : `Mounted v${mountedVersion} (update available)`
                            : versions.length >= 2
                              ? locale === "zh"
                                ? `${versions.length} 个版本`
                                : `${versions.length} versions`
                              : isImportedAny
                                ? locale === "zh"
                                  ? "已挂载到当前画布"
                                  : "Mounted here"
                                : locale === "zh"
                                  ? "可复用胶囊"
                                  : "Reusable"}
                        </span>

                        {((!isImportedAny || canUpgrade) && !isSameSource && detail) || compareFromId ? (
                          <div className="flex shrink-0 items-center gap-1.5">
                            {compareFromId && (
                              <button
                                type="button"
                                onClick={() => openDiffModal(compareFromId, latest.id)}
                                className="inline-flex items-center gap-1 rounded-sm px-2 py-1 text-xs font-medium text-ink-muted hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
                              >
                                <GitCompare size={12} aria-hidden="true" />
                                {t.compareBtn}
                              </button>
                            )}
                            {canUpgrade && mountedNode && !isSameSource && detail && (
                              <button
                                type="button"
                                onClick={async () => {
                                  const ok = await importCapsule(latest.id, mountedNode.id);
                                  if (ok) {
                                    pushToast(
                                      locale === "zh"
                                        ? `已升级「${displayTitle}」至 v${latest.source_version}`
                                        : `Upgraded "${displayTitle}" to v${latest.source_version}`,
                                      "success"
                                    );
                                  }
                                }}
                                className="rounded-sm border border-warning-border bg-warning-bg px-2.5 py-1 text-xs font-semibold text-warning-ink hover:opacity-90 cursor-pointer"
                              >
                                {locale === "zh"
                                  ? `升级 v${latest.source_version}`
                                  : `Upgrade v${latest.source_version}`}
                              </button>
                            )}
                            {!isImportedAny && !isSameSource && detail && (
                              <button
                                type="button"
                                onClick={async () => {
                                  const ok = await importCapsule(latest.id);
                                  if (ok) {
                                    pushToast(`${t.importBtn}: ${displayTitle}`, "success");
                                  }
                                }}
                                className="rounded-sm border border-border-default bg-surface px-2.5 py-1 text-xs font-medium text-ink-primary hover:bg-surface-subtle cursor-pointer"
                              >
                                {t.importBtn}
                              </button>
                            )}
                          </div>
                        ) : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}
        </div>
      )}

      <Dialog
        open={Boolean(deleteTarget)}
        onClose={() => {
          if (!deleting) setDeleteTarget(null);
        }}
        title={locale === "zh" ? "确认删除画布" : "Delete canvas"}
        size="sm"
        footer={
          <>
            <Button
              variant="secondary"
              disabled={deleting}
              onClick={() => setDeleteTarget(null)}
            >
              {t.cancel}
            </Button>
            <Button
              variant="danger"
              disabled={deleting}
              onClick={async () => {
                if (!deleteTarget || deleting) return;
                setDeleting(true);
                try {
                  const ok = await deleteCanvas(deleteTarget.id);
                  if (ok) setDeleteTarget(null);
                } finally {
                  setDeleting(false);
                }
              }}
            >
              {deleting
                ? locale === "zh"
                  ? "删除中…"
                  : "Deleting…"
                : locale === "zh"
                  ? "确认删除"
                  : "Delete"}
            </Button>
          </>
        }
      >
        <p className="m-0 text-sm leading-relaxed text-ink-secondary">
          {locale === "zh"
            ? `确定要删除画布「${deleteTarget?.title ?? ""}」吗？该画布内部节点与未被引用的历史快照将被永久移除。`
            : `Delete canvas "${deleteTarget?.title ?? ""}"? Its internal nodes and unreferenced snapshots will be permanently removed.`}
        </p>
      </Dialog>
    </aside>
    {!embedded && <ResizeHandle
      ariaLabel={locale === "zh" ? "调整左侧栏宽度（双击还原）" : "Resize left sidebar (double-click to reset)"}
      value={leftSidebarWidth}
      min={MIN_LEFT_SIDEBAR_WIDTH}
      max={MAX_LEFT_SIDEBAR_WIDTH}
      direction={1}
      onResize={setLeftSidebarWidth}
      onReset={resetLeftSidebarWidth}
    />}
    </>
  );
}
