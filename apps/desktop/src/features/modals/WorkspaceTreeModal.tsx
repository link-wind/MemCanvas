import { ArrowUpRight, Box, CornerDownRight, GitFork, Layers } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import type {
  CanvasModel,
  WorkspaceTreeCanvas,
  WorkspaceTreeNodeSummary,
  WorkspaceTreeResponse,
} from "../../api/types";
import { buildCanvasHierarchyTree } from "../../components/canvasHierarchy";
import { Badge, Button, cn, Dialog } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

const GROUP_ORDER: Array<{
  id: string;
  labelZh: string;
  labelEn: string;
  kinds: Set<string>;
}> = [
  {
    id: "backbone",
    labelZh: "顶层决策与主干模块",
    labelEn: "Decisions & Core Modules",
    kinds: new Set(["decision", "module", "claim"]),
  },
  {
    id: "capsules",
    labelZh: "封装子系统（Capsule）",
    labelEn: "Sub-system Capsules",
    kinds: new Set(["capsule"]),
  },
  {
    id: "support",
    labelZh: "原型 · 约束 · 参照依据",
    labelEn: "Prototypes, Caveats & References",
    kinds: new Set(["artifact", "evidence", "reference", "question"]),
  },
];

export function WorkspaceTreeModal() {
  const open = useModalStore((s) => s.workspaceTreeModalOpen);
  const close = useModalStore((s) => s.closeWorkspaceTreeModal);

  const client = useWorkspaceStore((s) => s.client);
  const locale = useWorkspaceStore((s) => s.locale);
  const workspaceDir = useWorkspaceStore((s) => s.workspace?.workspace_dir);
  const setRightSidebarOpen = useWorkspaceStore((s) => s.setRightSidebarOpen);
  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);
  const focusCanvasNode = useCanvasStore((s) => s.focusCanvasNode);
  const setRightPanelMode = useInspectorStore((s) => s.setRightPanelMode);

  const t = TRANSLATIONS[locale];
  const [treeData, setTreeData] = useState<WorkspaceTreeResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState(false);

  useEffect(() => {
    if (!open || !client) return;
    let cancelled = false;
    setTreeData(null);
    setLoadError(false);
    setLoading(true);
    void client
      .getWorkspaceTree()
      .then((res) => {
        if (!cancelled) setTreeData(res);
      })
      .catch(() => {
        if (!cancelled) setLoadError(true);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, client, workspaceDir]);

  const rows = useMemo(() => {
    if (!treeData) return [];
    const asModels: CanvasModel[] = treeData.canvases.map((c) => ({
      id: c.id,
      title: c.title,
      description: c.description,
      working_rev: c.working_rev,
      latest_version: c.latest_version,
      owner_scope: "human",
      created_at: "",
      updated_at: "",
    }));
    const treeRows = buildCanvasHierarchyTree(asModels, treeData.workspace.hierarchy_edges ?? []);
    const detailById = new Map<string, WorkspaceTreeCanvas>(
      treeData.canvases.map((c) => [c.id, c])
    );
    return treeRows.map((row) => ({
      ...row,
      full: detailById.get(row.canvas.id)!,
    }));
  }, [treeData]);

  const handleJump = async (canvasId: string, parentId: string | null, nodeId?: string) => {
    close();
    useWorkspaceStore.getState().showDeskTool("canvas");
    if (useCanvasStore.getState().detail?.canvas.id !== canvasId) {
      await selectCanvas(canvasId, { parentCanvasId: parentId ?? undefined });
    }
    if (nodeId && useCanvasStore.getState().detail?.canvas.id === canvasId) {
      focusCanvasNode(nodeId);
      setRightPanelMode("auto");
      setRightSidebarOpen(true);
    }
  };

  return (
    <Dialog
      open={open}
      onClose={close}
      size="lg"
      title={
        locale === "zh"
          ? `项目全局架构树 · ${treeData?.workspace.name ?? ""}`
          : `Project Architecture Tree · ${treeData?.workspace.name ?? ""}`
      }
      description={
        locale === "zh"
          ? "展示当前工作区所有根画布、子画布胶囊与内部模块层级；点击任意画布或节点可直接定位。"
          : "Full hierarchy across root canvases, sub-system Capsules, and internal nodes. Click any item to jump."
      }
      footer={
        <Button variant="secondary" size="md" onClick={close}>
          {locale === "zh" ? "关闭" : "Close"}
        </Button>
      }
    >
      <div className="max-h-[68vh] overflow-y-auto p-5">
        {loading && !treeData ? (
          <div className="py-10 text-center text-sm text-ink-muted">
            {locale === "zh" ? "正在读取项目架构树…" : "Loading architecture tree…"}
          </div>
        ) : loadError ? (
          <p role="alert" className="py-10 text-center text-sm text-ink-muted">
            {locale === "zh" ? "无法读取项目架构树。关闭后重新打开可重试。" : "Could not load the architecture tree. Reopen it to retry."}
          </p>
        ) : rows.length === 0 ? (
          <div className="py-10 text-center text-sm text-ink-muted">
            {locale === "zh" ? "当前工作区暂无画布" : "No canvases in this workspace"}
          </div>
        ) : (
          <div className="space-y-3">
            {rows.map((row) => {
              const cvs = row.full;
              const isCurrent = cvs.id === activeCanvasId;
              const groups = GROUP_ORDER.map((grp) => ({
                ...grp,
                items: cvs.nodes.filter((n: WorkspaceTreeNodeSummary) => grp.kinds.has(n.kind)),
              })).filter((grp) => grp.items.length > 0);
              const otherNodes = cvs.nodes.filter((node) => !GROUP_ORDER.some((group) => group.kinds.has(node.kind)));
              if (otherNodes.length) {
                groups.push({ id: "other", labelZh: "其他", labelEn: "Other", kinds: new Set(), items: otherNodes });
              }

              return (
                <section
                  key={row.key}
                  style={{ marginLeft: `${row.depth * 24}px` }}
                  className={cn(
                    "rounded-md border p-3.5 transition-colors",
                    row.depth > 0 && "border-l-2 border-l-capsule-ink/50",
                    isCurrent
                      ? "border-accent-link/50 bg-surface-active/30"
                      : "border-border-default bg-surface"
                  )}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-2">
                      {row.depth > 0 ? (
                        <CornerDownRight
                          size={15}
                          className="shrink-0 text-capsule-ink"
                          aria-hidden="true"
                        />
                      ) : (
                        <GitFork
                          size={15}
                          className="shrink-0 text-ink-primary"
                          aria-hidden="true"
                        />
                      )}
                      <button
                        type="button"
                        onClick={() => void handleJump(cvs.id, row.parentId)}
                        className="inline-flex min-w-0 items-center gap-1.5 text-left text-[15px] font-semibold text-ink-primary hover:text-accent-link cursor-pointer"
                      >
                        <span className="truncate">{cvs.title}</span>
                        <ArrowUpRight size={14} className="shrink-0 text-ink-faint" aria-hidden="true" />
                      </button>
                      {row.importedVersion && (
                        <Badge tone="capsule">@v{row.importedVersion}</Badge>
                      )}
                      {isCurrent && (
                        <Badge tone="module">{locale === "zh" ? "当前画布" : "Active"}</Badge>
                      )}
                    </div>

                    <div className="flex items-center gap-2 text-xs text-ink-muted">
                      <span className="mc-tabular inline-flex items-center gap-1">
                        <Layers size={12} aria-hidden="true" />
                        {cvs.nodes.length} {locale === "zh" ? "节点" : "nodes"} · {cvs.edges.length}{" "}
                        {locale === "zh" ? "关系" : "edges"}
                      </span>
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => void handleJump(cvs.id, row.parentId)}
                      >
                        {locale === "zh" ? "打开画布" : "Open"}
                      </Button>
                    </div>
                  </div>

                  {cvs.description && (
                    <p className="m-0 mt-1 text-xs text-ink-secondary">{cvs.description}</p>
                  )}

                  {groups.length > 0 && (
                    <div className="mt-3 space-y-2 border-t border-border-subtle pt-2.5">
                      {groups.map((grp) => (
                        <div key={grp.id} className="flex flex-wrap items-center gap-1.5">
                          <span className="mr-1 text-xs font-medium text-ink-muted">
                            {locale === "zh" ? grp.labelZh : grp.labelEn}:
                          </span>
                          {grp.items.map((node) => (
                            <button
                              key={node.id}
                              type="button"
                              onClick={() => void handleJump(cvs.id, row.parentId, node.id)}
                              className={cn(
                                "inline-flex items-center gap-1.5 rounded-sm border px-2 py-1 text-xs transition-colors hover:border-accent-link cursor-pointer",
                                node.kind === "capsule"
                                  ? "border-capsule-border bg-capsule-bg/50 text-capsule-ink"
                                  : "border-border-subtle bg-surface-subtle text-ink-primary"
                              )}
                            >
                              {node.kind === "capsule" && (
                                <Box size={11} className="shrink-0" aria-hidden="true" />
                              )}
                              <span className="text-ink-muted">
                                {t.nodeKinds[node.kind] || node.kind}
                              </span>
                              <span className="font-medium">
                                {node.title.replace(/^\[Capsule\]\s*/i, "")}
                              </span>
                            </button>
                          ))}
                        </div>
                      ))}
                    </div>
                  )}
                </section>
              );
            })}
          </div>
        )}
      </div>
    </Dialog>
  );
}
