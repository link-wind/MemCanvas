import { ChevronRight, RefreshCw, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import type { DriftItem, DriftReport } from "../../api/types";
import { Badge, Button, Disclosure, IconButton } from "../../components/ui";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { driftReviewWarning, formatCodeImpact, reviewedDriftHashes } from "./driftReview";

export const driftSyncPanelId = "canvas-drift-sync";

export function DriftSyncPanel({ canvasId, onClose }: { canvasId: string; onClose: () => void }) {
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  const client = useWorkspaceStore((s) => s.client);
  const workspaceDir = useWorkspaceStore((s) => s.workspace?.workspace_dir);
  const repoRoot = useWorkspaceStore((s) => s.workspace?.repo_root);
  const repoStatus = useWorkspaceStore((s) => s.repoStatus);
  const refreshRepoStatus = useWorkspaceStore((s) => s.refreshRepoStatus);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const refreshActiveCanvas = useCanvasStore((s) => s.refreshActiveCanvas);
  const focusCanvasNode = useWorkspaceStore((s) => s.focusCanvasNode);
  const runTraceImpact = useCanvasStore((s) => s.runTraceImpact);
  const prepareAgentSyncPrompt = useInspectorStore((s) => s.prepareAgentSyncPrompt);
  const setRightPanelMode = useInspectorStore((s) => s.setRightPanelMode);
  const setRightSidebarOpen = useWorkspaceStore((s) => s.setRightSidebarOpen);
  const openWorkspaceModal = useModalStore((s) => s.openWorkspaceModal);

  const headingRef = useRef<HTMLHeadingElement>(null);
  const [report, setReport] = useState<DriftReport | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const hasRefreshableRefs = Boolean(report?.stale_items.length || report?.untracked_items.length);
  const statusMatchesBinding = repoStatus?.repo_root === repoRoot;
  const affectedNodes = report?.impact.affected_node_ids.length ?? 0;
  const affectedCanvases = report?.impact.affected_canvas_ids.length ?? 0;
  const codeImpact = report?.impact.code_impact ?? [];
  const trackedRenames = report?.tracked_dirty_files.filter((file) =>
    file.previous_path && file.status.trim().startsWith("R") &&
    !report.missing_items.some((item) => item.renamed_to === file.path)
  ) ?? [];

  const readReport = useCallback(async () => {
    if (!client) return null;
    const [nextReport] = await Promise.all([
      client.syncDrift(canvasId, { action: "analyze" }),
      refreshRepoStatus(canvasId),
    ]);
    return nextReport;
  }, [canvasId, client, refreshRepoStatus]);

  const analyze = useCallback(async () => {
    setBusy(true);
    setError("");
    try {
      setReport(await readReport());
    } catch (err) {
      setReport(null);
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }, [readReport]);

  useEffect(() => {
    headingRef.current?.focus();
    void analyze();
  }, [analyze]);

  const refreshFingerprints = async () => {
    if (!client || !report || busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await client.syncDrift(canvasId, {
        action: "refresh_fingerprints",
        expected_rev: report.working_rev,
        mark_verified: true,
        ...reviewedDriftHashes(report),
      });
      if (useWorkspaceStore.getState().workspace?.workspace_dir !== workspaceDir) return;
      const mismatches = result.hash_mismatches ?? [];
      if (mismatches.length) {
        const warning = driftReviewWarning(zh, mismatches.map((item) => item.uri));
        setError(warning);
        pushToast(warning, "error");
      } else {
        const count = result.refreshed_attachment_count;
        pushToast(
          zh ? `已刷新 ${count} 个指纹` : `Refreshed ${count} ${count === 1 ? "fingerprint" : "fingerprints"}`,
          "success"
        );
      }
      if (useCanvasStore.getState().activeCanvasId !== canvasId) return;
      setReport(null);
      const [, nextReport] = await Promise.all([refreshActiveCanvas(), readReport()]);
      setReport(nextReport);
    } catch (err) {
      setReport(null);
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const focusItem = (item: DriftItem) => {
    focusCanvasNode(item.node_id);
    setRightPanelMode("auto");
    setRightSidebarOpen(true);
    onClose();
  };

  return (
    <section
      id={driftSyncPanelId}
      role="dialog"
      data-mc-overlay="true"
      aria-labelledby={`${driftSyncPanelId}-title`}
      className="fixed right-3 top-12 z-40 flex max-h-[calc(100dvh-60px)] w-[min(440px,calc(100vw-24px))] flex-col overflow-hidden rounded-md border border-border-default bg-surface shadow-md"
    >
      <header className="flex shrink-0 items-center justify-between gap-2 border-b border-border-subtle px-4 py-2.5">
        <h2
          id={`${driftSyncPanelId}-title`}
          ref={headingRef}
          tabIndex={-1}
          className="m-0 text-sm font-semibold text-ink-primary"
        >
          {zh ? "同步漂移" : "Drift Sync"}
        </h2>
        <div className="flex items-center gap-1">
          <IconButton
            size="sm"
            aria-label={zh ? "重新分析" : "Refresh analysis"}
            title={zh ? "重新分析" : "Refresh analysis"}
            disabled={busy || !client}
            onClick={() => void analyze()}
          >
            <RefreshCw size={14} aria-hidden="true" />
          </IconButton>
          <IconButton size="sm" aria-label={zh ? "关闭漂移面板" : "Close drift panel"} onClick={onClose}>
            <X size={15} aria-hidden="true" />
          </IconButton>
        </div>
      </header>

      <div className="min-h-0 space-y-4 overflow-y-auto overscroll-contain px-4 py-3 text-xs">
        {repoRoot ? (
          <div className="space-y-1">
            {statusMatchesBinding && repoStatus?.branch && (
              <p className="m-0 break-all font-mono font-medium text-ink-primary">{repoStatus.branch}</p>
            )}
            <p className="m-0 break-all font-mono text-ink-secondary">{repoRoot}</p>
          </div>
        ) : (
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-ink-secondary">{zh ? "尚未绑定仓库" : "No repository bound"}</span>
            <Button size="sm" onClick={() => { onClose(); openWorkspaceModal(true); }}>
              {zh ? "绑定仓库" : "Bind Repo"}
            </Button>
          </div>
        )}

        {busy && <p role="status" className="m-0 text-ink-secondary">{zh ? "正在更新漂移报告…" : "Updating drift report…"}</p>}
        {error && <p role="alert" className="m-0 break-words text-danger-ink">{error}</p>}

        {report && (
          <>
            {!report.has_drift && (
              <p className="m-0 text-ink-secondary">{zh ? "未检测到代码漂移" : "No code drift detected"}</p>
            )}
            <DriftItems
              title={zh ? "过期引用" : "Stale references"}
              items={report.stale_items}
              onSelect={focusItem}
            />
            <DriftItems
              title={zh ? "缺失引用" : "Missing references"}
              items={report.missing_items}
              onSelect={focusItem}
            />
            <DriftItems
              title={zh ? "无指纹引用" : "References without fingerprints"}
              items={report.untracked_items}
              onSelect={focusItem}
            />
            {(report.impact.source_node_ids.length > 0 || affectedNodes > 0) && (
              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border-subtle pt-3">
                <div className="space-y-1">
                  <h3 className="m-0 font-semibold text-ink-primary">{zh ? "下游影响" : "Downstream impact"}</h3>
                  <p className="m-0 text-ink-secondary">
                    {zh
                      ? `${affectedNodes} 个节点 · ${affectedCanvases} 张画布`
                      : `${affectedNodes} affected ${affectedNodes === 1 ? "node" : "nodes"} · ${affectedCanvases} affected ${affectedCanvases === 1 ? "canvas" : "canvases"}`}
                  </p>
                </div>
                <Button size="sm" disabled={busy} onClick={() => { useWorkspaceStore.getState().showDeskTool("canvas"); void runTraceImpact(report.impact); onClose(); }}>
                  {zh ? "高亮影响范围" : "Highlight impact"}
                </Button>
              </div>
            )}
            {codeImpact.length > 0 && (
              <ul className="m-0 list-none space-y-1 p-0 text-ink-secondary">
                {codeImpact.map((impact) => (
                  <li key={`${impact.node_id}:${impact.source_path}:${impact.dependent_path}`} className="break-all font-mono">
                    {formatCodeImpact(zh, impact)}
                  </li>
                ))}
              </ul>
            )}
            {trackedRenames.length > 0 && (
              <ul className="m-0 list-none space-y-1 p-0 text-ink-secondary" aria-label={zh ? "已挂载的重命名" : "Mounted renames"}>
                {trackedRenames.map(({ path, previous_path }) => (
                  <li key={`${previous_path}:${path}`} className="break-all font-mono">{previous_path} → {path}</li>
                ))}
              </ul>
            )}
            {report.untracked_repo_changes.length > 0 && (
              <div className="space-y-1.5">
                <h3 className="m-0 font-semibold text-ink-primary">{zh ? "未挂载的仓库变更" : "Unmounted repo changes"}</h3>
                <ul className="m-0 list-none divide-y divide-border-subtle p-0">
                  {report.untracked_repo_changes.map(({ path, status, previous_path }) => (
                    <li key={`${previous_path ?? ""}:${path}`} className="flex items-start justify-between gap-2 py-1.5">
                      <span className="min-w-0 break-all font-mono text-ink-secondary">{previous_path ? `${previous_path} → ${path}` : path}</span>
                      <Badge className="font-mono">{status.trim()}</Badge>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {report.diff_stat && (
              <Disclosure
                className="rounded-sm bg-surface-subtle px-2.5 py-2"
                summary={zh ? "变更统计" : "Diff stat"}
                summaryClassName="font-medium text-ink-secondary"
              >
                <pre className="mb-0 mt-2 max-h-48 overflow-auto text-xs text-ink-secondary">{report.diff_stat}</pre>
              </Disclosure>
            )}
          </>
        )}
      </div>

      <footer className="flex shrink-0 flex-wrap justify-end gap-2 border-t border-border-subtle px-4 py-3">
        <Button size="sm" disabled={busy || !hasRefreshableRefs} onClick={() => void refreshFingerprints()}>
          {zh ? "刷新 SHA-256" : "Refresh SHA-256"}
        </Button>
        <Button
          size="sm"
          variant="primary"
          disabled={busy || !report?.suggested_sync_prompt.trim()}
          onClick={() => {
            if (!report) return;
            useWorkspaceStore.getState().showDeskTool("canvas");
            prepareAgentSyncPrompt(report.suggested_sync_prompt);
            onClose();
          }}
        >
          {zh ? "请 Agent 同步" : "Ask Agent to Sync"}
        </Button>
      </footer>
    </section>
  );
}

function DriftItems({
  title,
  items,
  onSelect,
}: {
  title: string;
  items: DriftItem[];
  onSelect: (item: DriftItem) => void;
}) {
  if (!items.length) return null;
  return (
    <div className="space-y-1">
      <h3 className="m-0 font-semibold text-ink-primary">{title}</h3>
      <ul className="m-0 list-none divide-y divide-border-subtle p-0">
        {items.map((item) => (
          <li key={`${item.node_id}:${item.attachment_id}`}>
            <button
              type="button"
              onClick={() => onSelect(item)}
              className="flex w-full cursor-pointer items-center justify-between gap-2 rounded-sm px-2 py-1.5 text-left hover:bg-surface-muted"
            >
              <span className="min-w-0">
                <span className="block break-words font-medium text-ink-primary">{item.node_title || item.title}</span>
                <span className="block break-all font-mono text-ink-secondary">{item.uri}{item.renamed_to && ` → ${item.renamed_to}`}</span>
              </span>
              <ChevronRight size={13} className="shrink-0 text-ink-muted" aria-hidden="true" />
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
