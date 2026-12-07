import { ChevronRight } from "lucide-react";
import { type ReactNode, useState } from "react";

import type {
  CodingCaveatItem,
  CodingSummary,
  DriftReport,
  WorktreeMergePreview,
  WorktreeMergeResult,
  WorktreeMergeStrategy,
} from "../../api/types";
import { Badge, Button, SegmentedControl } from "../../components/ui";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

function Disclosure({ title, children }: { title: string; children: ReactNode }) {
  return (
    <details className="mc-disclosure">
      <summary className="flex items-center gap-1 rounded-sm py-1 font-medium text-ink-primary hover:bg-surface-muted">
        <ChevronRight size={13} className="mc-chevron shrink-0 text-ink-muted" aria-hidden="true" />
        {title}
      </summary>
      {children}
    </details>
  );
}

function Caveat({ item }: { item: CodingCaveatItem }) {
  const ref = item.ref ?? [item.src_ref, item.dst_ref]
    .filter((value): value is string => typeof value === "string")
    .join(" → ");
  const kind = item.kind ?? (typeof item.relation === "string" ? item.relation : undefined);
  const summaries = item.summary ? [item.summary] : [item.rationale, item.src_summary, item.dst_summary]
    .filter((value): value is string => typeof value === "string" && value.trim() !== "");
  return (
    <li className="space-y-1 break-words py-1.5">
      {kind && <Badge tone="warning">{kind}</Badge>}
      {ref && <p className="m-0 break-all font-mono">{ref}</p>}
      {summaries.map((summary, index) => <p key={index} className="m-0 whitespace-pre-wrap">{summary}</p>)}
    </li>
  );
}

function WorktreeActions({ runId }: { runId: string }) {
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  const client = useWorkspaceStore((s) => s.client);
  const cleanupWorktree = useWorkspaceStore((s) => s.cleanupWorktree);
  const mergeWorktree = useWorkspaceStore((s) => s.mergeWorktree);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const activeRunId = useInspectorStore((s) => s.runScope?.runId);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<WorktreeMergePreview | null>(null);
  const [strategy, setStrategy] = useState<WorktreeMergeStrategy>("merge");
  const [cleanupAfter, setCleanupAfter] = useState(true);
  const [deleteBranch, setDeleteBranch] = useState(true);
  const [merged, setMerged] = useState<WorktreeMergeResult | null>(null);

  const isRunning = runId === activeRunId;

  const cleanup = async () => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await cleanupWorktree(runId);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const loadPreview = async () => {
    if (busy || !client) return;
    setBusy(true);
    setError("");
    setMerged(null);
    try {
      const next = await client.previewWorktreeMerge(runId);
      setPreview(next);
      setStrategy(next.can_fast_forward ? "ff-only" : "merge");
    } catch (err) {
      setPreview(null);
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const confirmMerge = async () => {
    if (busy || !preview?.can_merge) return;
    setBusy(true);
    setError("");
    try {
      const res = await mergeWorktree(runId, {
        strategy,
        cleanup_after: cleanupAfter,
        delete_branch: deleteBranch,
      });
      if (res) {
        setMerged(res);
        setPreview(null);
        pushToast(
          zh
            ? `已合并 ${res.source_branch} 到 ${res.target_branch}`
            : `Merged ${res.source_branch} into ${res.target_branch}`,
          "success"
        );
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-1.5">
        {client && (
          <Button size="sm" variant="primary" disabled={busy || isRunning} onClick={() => void loadPreview()}>
            {busy && !preview
              ? (zh ? "正在检查…" : "Checking…")
              : (zh ? "预览并合并" : "Preview & Merge")}
          </Button>
        )}
        <Button size="sm" disabled={busy || isRunning} onClick={() => void cleanup()}>
          {busy ? (zh ? "处理中…" : "Working…") : (zh ? "清理 Worktree" : "Cleanup Worktree")}
        </Button>
      </div>

      {preview && (
        <div className="space-y-2 rounded-sm border border-border-default bg-surface p-2.5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-1">
            <span className="font-mono font-medium text-ink-primary">
              {preview.source_branch} → {preview.target_branch ?? "HEAD"}
            </span>
            <Badge tone={preview.can_merge ? "success" : "warning"}>
              {preview.can_merge
                ? (zh ? `可合并 · ${preview.commits_ahead} 提交` : `Ready · ${preview.commits_ahead} commits`)
                : (zh ? "存在阻塞" : "Blocked")}
            </Badge>
          </div>
          {preview.changed_files.length > 0 && (
            <p className="m-0 text-ink-secondary">
              {zh ? `涉及 ${preview.changed_files.length} 个文件` : `${preview.changed_files.length} file(s) changed`}
            </p>
          )}
          {preview.diff_stat && (
            <pre className="m-0 max-h-28 overflow-auto rounded-sm bg-surface-subtle p-1.5 font-mono text-[11px]">
              {preview.diff_stat}
            </pre>
          )}
          {preview.blocking_reasons.length > 0 && (
            <ul role="alert" className="m-0 list-disc space-y-0.5 pl-4 text-danger-ink">
              {preview.blocking_reasons.map((reason, idx) => (
                <li key={idx}>{reason}</li>
              ))}
            </ul>
          )}
          {preview.can_merge && (
            <div className="space-y-2 border-t border-border-subtle pt-2">
              <SegmentedControl
                ariaLabel={zh ? "合并策略" : "Merge strategy"}
                size="xs"
                fullWidth
                value={strategy}
                onChange={setStrategy}
                options={[
                  { value: "merge", label: "Merge" },
                  ...(preview.can_fast_forward ? [{ value: "ff-only" as const, label: "FF-only" }] : []),
                  { value: "squash", label: "Squash" },
                ]}
              />
              <div className="flex flex-wrap gap-3 text-[11px] text-ink-secondary">
                <label className="inline-flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={cleanupAfter}
                    onChange={(e) => setCleanupAfter(e.target.checked)}
                  />
                  {zh ? "合并后清理 Worktree" : "Cleanup worktree"}
                </label>
                <label className="inline-flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={deleteBranch}
                    onChange={(e) => setDeleteBranch(e.target.checked)}
                  />
                  {zh ? "删除临时分支" : "Delete branch"}
                </label>
              </div>
              <div className="flex flex-wrap gap-1.5">
                <Button size="sm" variant="primary" disabled={busy} onClick={() => void confirmMerge()}>
                  {busy ? (zh ? "合并中…" : "Merging…") : (zh ? "确认合并到主分支" : "Confirm Merge")}
                </Button>
                <Button size="sm" variant="ghost" disabled={busy} onClick={() => setPreview(null)}>
                  {zh ? "取消" : "Cancel"}
                </Button>
              </div>
            </div>
          )}
        </div>
      )}

      {merged && (
        <p role="status" className="m-0 text-success-ink">
          {zh
            ? `已合并到 ${merged.target_branch}${merged.merge_commit ? ` (${merged.merge_commit.slice(0, 8)})` : ""}`
            : `Merged into ${merged.target_branch}${merged.merge_commit ? ` (${merged.merge_commit.slice(0, 8)})` : ""}`}
        </p>
      )}
      {error && <p role="alert" className="m-0 break-words text-danger-ink">{error}</p>}
    </div>
  );
}

export function ManagedWorktrees({ summaryRunId }: { summaryRunId?: string | null }) {
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  const worktrees = useWorkspaceStore((s) => s.worktrees);
  if (!worktrees.length) return null;
  return (
    <section className="text-xs text-ink-secondary">
      <Disclosure title={zh ? `托管 Worktree（${worktrees.length}）` : `Managed Worktrees (${worktrees.length})`}>
        <ul className="m-0 list-none divide-y divide-border-subtle p-0">
          {worktrees.map((worktree) => (
            <li key={worktree.run_id} className="space-y-1.5 py-2">
              {worktree.branch && <p className="m-0 break-all font-mono font-medium text-ink-primary">{worktree.branch}</p>}
              <p className="m-0 break-all font-mono">{worktree.workdir}</p>
              {!worktree.exists && <p className="m-0 text-warning-ink">{zh ? "目录缺失" : "Directory missing"}</p>}
              {(worktree.dirty_count > 0 || worktree.ahead_count > 0) && (
                <p className="m-0 text-warning-ink">
                  {zh
                    ? `${worktree.dirty_count} 个未提交文件 · ${worktree.ahead_count} 个新增提交`
                    : `${worktree.dirty_count} uncommitted files · ${worktree.ahead_count} commits ahead`}
                </p>
              )}
              {worktree.run_id !== summaryRunId && <WorktreeActions runId={worktree.run_id} />}
            </li>
          ))}
        </ul>
      </Disclosure>
    </section>
  );
}

function CodingDriftActions({ report, canSync }: { report: DriftReport; canSync: boolean }) {
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  const client = useWorkspaceStore((s) => s.client);
  const refreshRepoStatus = useWorkspaceStore((s) => s.refreshRepoStatus);
  const refreshActiveCanvas = useCanvasStore((s) => s.refreshActiveCanvas);
  const nodes = useCanvasStore((s) => s.detail?.nodes);
  const prepareAgentSyncPrompt = useInspectorStore((s) => s.prepareAgentSyncPrompt);
  const [updatedReport, setUpdatedReport] = useState<DriftReport | null>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const current = updatedReport === undefined ? report : updatedReport;

  const refreshFingerprints = async () => {
    if (!client || !current || busy || !canSync) return;
    const { workspace } = useWorkspaceStore.getState();
    const { canvas_id: canvasId } = current;
    setBusy(true);
    setError("");
    try {
      await client.syncDrift(canvasId, {
        action: "refresh_fingerprints",
        expected_rev: current.working_rev,
        mark_verified: true,
      });
      setUpdatedReport(null);
      const latestWorkspace = useWorkspaceStore.getState().workspace;
      if (
        useCanvasStore.getState().activeCanvasId !== canvasId ||
        latestWorkspace?.workspace_dir !== workspace?.workspace_dir ||
        latestWorkspace?.repo_root !== workspace?.repo_root
      ) return;
      const [next] = await Promise.all([
        client.syncDrift(canvasId, { action: "analyze" }),
        refreshActiveCanvas(),
        refreshRepoStatus(canvasId),
      ]);
      setUpdatedReport(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const impacted = current
    ? [...new Set([...current.impact.source_node_ids, ...current.impact.affected_node_ids])]
    : [];
  return (
    <div className="space-y-2 border-t border-border-subtle pt-2">
      {current?.has_drift && (
        <>
          <p className="m-0 font-medium text-warning-ink">
            {zh
              ? `${current.stale_items.length} 个过期 · ${current.missing_items.length} 个缺失 · ${current.untracked_repo_changes.length} 处未挂载变更`
              : `${current.stale_items.length} stale · ${current.missing_items.length} missing · ${current.untracked_repo_changes.length} unmounted repo changes`}
          </p>
          {impacted.length > 0 && (
            <Disclosure title={zh ? `受影响节点（${impacted.length}）` : `Affected nodes (${impacted.length})`}>
              <ul className="m-0 list-none space-y-1 py-1 pl-4">
                {impacted.map((id) => (
                  <li key={id} className="break-words">{nodes?.find((node) => node.id === id)?.title ?? id}</li>
                ))}
              </ul>
            </Disclosure>
          )}
          {canSync && (
            <div className="flex flex-wrap gap-1.5">
              <Button size="sm" disabled={busy || !client || !(current.stale_items.length || current.untracked_items.length)} onClick={() => void refreshFingerprints()}>
                {busy ? (zh ? "正在刷新…" : "Refreshing…") : (zh ? "刷新 SHA-256" : "Refresh SHA-256")}
              </Button>
              <Button size="sm" disabled={busy || !current.suggested_sync_prompt.trim()} onClick={() => prepareAgentSyncPrompt(current.suggested_sync_prompt)}>
                {zh ? "请 Architect 同步画布" : "Ask Architect to Sync"}
              </Button>
            </div>
          )}
        </>
      )}
      {busy && !current && <p role="status" className="m-0">{zh ? "正在更新漂移报告…" : "Updating drift report…"}</p>}
      {!busy && !error && !current?.has_drift && (
        <p role="status" className="m-0">{zh ? "已刷新 SHA-256" : "SHA-256 refreshed"}</p>
      )}
      {error && <p role="alert" className="m-0 break-words text-danger-ink">{error}</p>}
    </div>
  );
}

export function CodingSummaryCard({
  summary,
  status,
}: {
  summary: CodingSummary;
  status?: string;
}) {
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  const repoRoot = useWorkspaceStore((s) => s.workspace?.repo_root);
  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const worktree = useWorkspaceStore((s) => s.worktrees.find((entry) => entry.run_id === summary.worktree_run_id));
  const drift = summary.drift_report;
  const failed = status === "failed" || (status !== "cancelled" && summary.exit_code !== null && summary.exit_code !== 0);
  const exitCode = summary.exit_code === null ? "" : (zh ? `退出码 ${summary.exit_code}` : `Exit ${summary.exit_code}`);
  const exitLabel = status === "cancelled"
    ? [zh ? "已取消" : "Cancelled", exitCode].filter(Boolean).join(" · ")
    : exitCode || (failed ? (zh ? "失败" : "Failed") : (zh ? "无退出码" : "No exit code"));

  return (
    <section aria-label={zh ? "编码结果" : "Coding result"} className="space-y-2 rounded-md border border-border-subtle bg-surface-subtle p-3 text-xs text-ink-secondary">
      <div className="flex flex-wrap gap-1.5">
        <Badge>{summary.coding_agent}</Badge>
        <Badge>{summary.execution_mode === "worktree" ? "Worktree" : (zh ? "直写" : "Direct")}</Badge>
        {summary.transport === "acp" && <Badge tone="capsule">ACP</Badge>}
        {summary.branch && <Badge className="max-w-full font-mono"><span className="truncate" title={summary.branch}>{summary.branch}</span></Badge>}
        <Badge tone={failed ? "danger" : "neutral"}>{exitLabel}</Badge>
      </div>
      <p className="m-0 break-all font-mono">{summary.workdir}</p>
      {summary.external_session_id && (
        <p className="m-0 break-all">
          {zh ? "CLI 会话" : "CLI session"} <code>{summary.external_session_id}</code>
        </p>
      )}
      <Disclosure title={zh ? `强制注入约束（${summary.injected_caveats.length}）` : `Mandatory caveats (${summary.injected_caveats.length})`}>
        {summary.injected_caveats.length > 0 ? (
          <ul className="m-0 list-none divide-y divide-border-subtle pl-4">
            {summary.injected_caveats.map((item, index) => <Caveat key={index} item={item} />)}
          </ul>
        ) : (
          <p className="m-0 pl-4">{zh ? "本次运行没有强制注入约束。" : "No mandatory caveats were injected."}</p>
        )}
      </Disclosure>
      <div className="border-t border-border-subtle pt-2">
        <h3 className="m-0 font-medium text-ink-primary">
          {zh ? `变更文件（${summary.changed_files.length}）` : `Changed files (${summary.changed_files.length})`}
        </h3>
        {summary.changed_files.length > 0 && (
          <ul className="m-0 mt-1.5 max-h-36 list-none space-y-1 overflow-auto p-0 font-mono">
            {summary.changed_files.map((file) => <li key={file} className="break-all">{file}</li>)}
          </ul>
        )}
      </div>
      {summary.diff_stat && (
        <Disclosure title={zh ? "变更统计" : "Diff stat"}>
          <pre className="m-0 max-h-40 overflow-auto rounded-sm bg-surface-muted p-2">{summary.diff_stat}</pre>
        </Disclosure>
      )}
      {failed && summary.stderr_tail && (
        <Disclosure title={zh ? "CLI 错误输出" : "CLI error output"}>
          <pre className="m-0 max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-sm bg-danger-bg p-2 text-danger-ink">{summary.stderr_tail}</pre>
        </Disclosure>
      )}
      {worktree && <WorktreeActions key={worktree.run_id} runId={worktree.run_id} />}
      {drift && "error" in drift && (
        <p className="m-0 break-words text-warning-ink">{zh ? "漂移检查失败。" : "Drift analysis failed."} {drift.error}</p>
      )}
      {drift && !("error" in drift) && drift.has_drift && (
        <CodingDriftActions
          report={drift}
          canSync={Boolean(repoRoot && activeCanvasId === drift.canvas_id &&
            (summary.execution_mode !== "direct" || repoRoot === summary.workdir))}
        />
      )}
    </section>
  );
}
