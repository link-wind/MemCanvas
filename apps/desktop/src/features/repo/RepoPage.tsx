import { CheckoutSession } from "./CheckoutSession";
import { useSessionDraft } from "../../stores/useSessionDraft";
import { PanelRight } from "lucide-react";
import { useEffect, useState } from "react";
import { Button, Dialog, IconButton } from "../../components/ui";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useModalStore } from "../../stores/useModalStore";
import { useRepoStore } from "../../stores/useRepoStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { CodeViewer, GitDiffViewer } from "./CodeViewer";
import { RepoSidebar } from "./RepoSidebar";
import { WorktreeSplitContainer, useWorktreeLayout } from "./WorktreeLayout";

function FileImpactDrawer() {
  const { path, file, files, git, lookupSymbols, symbols, trace, impact, openFile } = useRepoStore();
  const { locale, focusCanvasNode } = useWorkspaceStore();
  const zh = locale === "zh";
  const detail = useCanvasStore((s) => s.detail);
  const links = files.find((f) => f.path === path)?.nodes ?? file?.nodes ?? [];
  return (
    <aside
      aria-label={zh ? "文件影响" : "File impact"}
      className="w-60 shrink-0 space-y-4 overflow-auto border-l border-border-subtle bg-surface-subtle p-4 xl:w-72"
    >
      <h2 className="font-semibold">
        {zh ? "关联节点" : "Linked nodes"} · {links.length}
      </h2>
      {links.map((n) => (
        <div key={n.canvas_id + n.node_id} className="flex items-center justify-between gap-2">
          <button
            className="truncate text-accent-link hover:underline"
            title={n.title}
            onClick={() => focusCanvasNode(n.node_id, n.canvas_id)}
          >
            {n.title}
          </button>
          <Button size="xs" onClick={() => void trace(n.node_id)}>
            {zh ? "影响" : "Trace"}
          </Button>
        </div>
      ))}
      {impact && (
        <div className="space-y-1 text-xs">
          <h3>
            {zh ? "受影响节点" : "Affected nodes"} · {impact.affected_node_ids.length}
          </h3>
          {detail?.nodes
            .filter((n) => impact.affected_node_ids.includes(n.id))
            .map((n) => (
              <button
                key={n.id}
                className="block text-accent-link hover:underline"
                onClick={() => focusCanvasNode(n.id, n.canvas_id)}
              >
                {n.title}
              </button>
            ))}
        </div>
      )}
      <div className="flex flex-wrap gap-2 border-t border-border-subtle pt-3">
        <Button size="xs" onClick={() => void lookupSymbols()}>
          {zh ? "符号与反向依赖" : "Symbols & importers"}
        </Button>
        {git?.is_git_repo && detail && (
          <Button
            size="xs"
            onClick={() => {
              const desk = useWorkspaceStore.getState();
              if (desk.activePage === "bots") desk.showDeskTool("canvas");
              useModalStore.getState().openDriftSyncPanel(detail.canvas.id);
            }}
          >
            {zh ? "同步漂移" : "Sync drift"}
          </Button>
        )}
      </div>
      {symbols && (
        <section className="space-y-2 text-xs">
          <h3>
            {zh ? "符号" : "Symbols"} · {symbols.matched_symbols.length}
          </h3>
          {symbols.matched_symbols.map((s) => (
            <p className="break-all font-mono" key={s.name + s.line_start}>
              {s.name} · L{s.line_start}
            </p>
          ))}
          <h3>{zh ? "反向依赖" : "Importers"}</h3>
          {[...new Set([...symbols.direct_importers, ...symbols.transitive_importers])].map((p) => (
            <button
              className="block break-all text-left text-accent-link hover:underline"
              key={p}
              onClick={() => void openFile(p)}
            >
              {p}
            </button>
          ))}
        </section>
      )}
    </aside>
  );
}

function WorktreeActions() {
  const {
    checkouts,
    checkoutId,
    changing,
    changeCheckout,
    discardFiles,
    diff,
    openDiff,
    preflight,
    runPreflight,
    reconcileCandidate,
    markRetested,
    releaseExecutor,
    refresh,
  } = useRepoStore();
  const { client, locale, pushToast } = useWorkspaceStore();
  const zh = locale === "zh";
  const [confirm, setConfirm] = useState(false);
  const [commitOpen, setCommitOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const checkout = checkouts.find((c) => c.id === checkoutId);
  const scope = ["checkout", checkoutId, checkout?.head_sha ?? undefined];
  const [retest, setRetest] = useSessionDraft([...scope, "retest"], "");
  const [selection, setSelectedFiles] = useSessionDraft<string[] | undefined>([...scope, "selection"], undefined);
  const selectedFiles = (checkout?.uncommitted_files ?? []).filter(f => !selection || selection.includes(f));
  const [commitMsg, setCommitMsg] = useSessionDraft([...scope, "message"], "");
  const [previewFps, setPreviewFps] = useState<Record<string, string> | null>(null);
  if (!checkout || checkout.error) return null;
  const retested = checkout.candidate_verified && checkout.candidate_tested_sha === checkout.head_sha;
  const available = !changing && !saving && !checkout.running && checkout.status !== "merged";
  const current = () => useRepoStore.getState().checkoutId === checkoutId &&
    useWorkspaceStore.getState().client === client;
  const close = () => {
    setConfirm(false);
    useRepoStore.setState({ discardFiles: undefined });
  };
  async function handleCommitPreview() {
    if (!available || !client || !checkoutId || !selectedFiles.length) return;
    setSaving(true);
    setPreviewFps(null);
    try {
      const res = await client.commitCheckoutFiles(checkoutId, {
        files: selectedFiles,
        preview: true,
      });
      if (current() && res.checkout_id === checkoutId && res.will_push === false) {
        setPreviewFps((res.fingerprints as Record<string, string>) ?? null);
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    } finally {
      setSaving(false);
    }
  }
  async function handleCommitExecute() {
    if (!available || !client || !checkoutId || !selectedFiles.length || !commitMsg.trim() || !previewFps) return;
    setSaving(true);
    try {
      await client.commitCheckoutFiles(checkoutId, {
        files: selectedFiles,
        message: commitMsg.trim(),
        preview: false,
        expected_fingerprints: previewFps,
      });
      if (!current()) return;
      setCommitOpen(false);
      setSelectedFiles(undefined);
      setCommitMsg("");
      setPreviewFps(null);
      useRepoStore.setState({ preflight: undefined });
      await Promise.all([refresh(), openDiff()]);
      if (current()) await runPreflight();
    } catch (err) {
      setPreviewFps(null);
      pushToast(err instanceof Error ? err.message : String(err), "error");
    } finally {
      setSaving(false);
    }
  }
  return (
    <section className="space-y-2 border-b border-border-subtle bg-surface-subtle px-4 py-2 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <div className="mr-auto min-w-0">
          {checkout.attempt_link && <p className="coord-git-origin" data-testid="git-attempt">
            <strong>{checkout.session_title}</strong>
            {zh ? "分工" : "Plan"} v{checkout.attempt_link.draft_revision} · {zh ? "尝试" : "Attempt"} #{checkout.attempt_link.attempt}
          </p>}
          <p className="break-all font-mono">
            {checkout.branch_name} → {checkout.target_branch}
            {checkout.parent_checkout_id && (
              <span className="ml-2 rounded bg-surface-muted px-1.5 py-0.5 text-[11px]">
                {zh ? "重放候选" : "Reconciled candidate"}
                {retested ? (zh ? " · 已复测" : " · Retested") : (zh ? " · 待复测" : " · Needs retest")}
              </span>
            )}
          </p>
          <p className="select-text break-all text-ink-muted">{checkout.worktree_path}</p>
          {diff?.committed_files && (
            <p>
              {zh ? "已提交文件" : "Committed files"} · {diff.committed_files.length}
              {" / "}
              {zh ? "未提交文件" : "Uncommitted files"} · {diff.uncommitted_files?.length ?? 0}
            </p>
          )}
        </div>
        <Button size="xs" onClick={() => void openDiff()}>
          {zh ? "全部差异" : "Full diff"}
        </Button>
        <Button size="xs" disabled={!available} onClick={() => void runPreflight()}>
          {zh ? "合入预检" : "Preflight"}
        </Button>
        {!!checkout.uncommitted_files?.length && (
          <Button
            size="xs"
            disabled={!available}
            onClick={() => {
              setPreviewFps(null);
              setCommitOpen((v) => !v);
            }}
          >
            {zh ? "选定本地提交" : "Local commit"}
          </Button>
        )}
        {preflight?.diverged && (
          <Button size="xs" disabled={!available || !!checkout.dirty} onClick={() => void reconcileCandidate()}>
            {zh ? "生成重放候选" : "Create candidate"}
          </Button>
        )}
        {checkout.status !== "merged" && (
          <Button
            size="xs"
            disabled={!available || !preflight?.can_fast_forward}
            onClick={() => void changeCheckout("merge")}
          >
            {zh ? "快进合并" : "Merge fast-forward"}
          </Button>
        )}
        {!!checkout.active_leases?.length && !checkout.running && (
          <Button size="xs" variant="ghost" disabled={changing} onClick={() => void releaseExecutor()}>
            {zh ? "释放空闲执行器" : "Release executor"}
          </Button>
        )}
        <Button
          size="xs"
          variant="danger"
          disabled={changing || saving || checkout.running}
          onClick={() => setConfirm(true)}
        >
          {zh ? "丢弃" : "Discard"}
        </Button>
      </div>
      {checkout.parent_checkout_id && !retested && checkout.head_sha && checkout.status !== "merged" && (
        <div className="flex flex-wrap items-center gap-2">
          <label className="min-w-48 flex-1">
            {zh ? "复测结果" : "Retest result"} · <code>{checkout.head_sha.slice(0, 8)}</code>
            <input className="mt-1 w-full rounded border border-border-default bg-surface px-2 py-1.5"
              placeholder={zh ? "填写已运行的测试和结果，合入后将随交接发送给下游" : "Tests and results shared with downstream workers after merge"}
              maxLength={1200} value={retest} onChange={(e) => setRetest(e.target.value)} />
          </label>
          <Button size="xs" disabled={!available || !!checkout.dirty || !retest.trim()}
            onClick={() => void markRetested(checkout.head_sha!, retest.trim())}>
            {zh ? "确认已复测" : "Confirm retest"}
          </Button>
        </div>
      )}
      {retested && checkout.candidate_test_summary && <p className="break-words">
        {zh ? "复测记录" : "Retest record"} · {checkout.candidate_test_summary}
      </p>}
      {preflight && (
        <div className="rounded border border-border-subtle bg-surface px-3 py-1.5" data-testid="checkout-preflight">
          <span>
            {preflight.can_fast_forward
              ? <>{zh ? "可快进合入" : "Ready to merge"} · <code>{preflight.target_sha?.slice(0, 8)} → {preflight.source_sha?.slice(0, 8)}</code></>
              : preflight.reasons.map((r) => (zh && ({
                  non_fast_forward: "目标分支已前进，请生成重放候选并复测",
                  candidate_retest_required: "请在候选工作树完成复测并记录结果",
                  dirty_target: "目标分支有未提交的更改",
                  dirty_worktree: "请先提交工作树中的更改",
                  merge_conflict_likely: "存在合并冲突，请检查差异",
                  no_commits: "没有可合入的新提交",
                } as Record<string, string>)[r.code]) || r.message).join(" · ")}
          </span>
        </div>
      )}
      {commitOpen && (
        <div className="space-y-2 rounded border border-border-subtle bg-surface p-2">
          <div className="flex flex-wrap gap-2">
            {(checkout.uncommitted_files ?? []).map((f) => (
              <label key={f} className="inline-flex items-center gap-1 font-mono">
                <input
                  type="checkbox"
                  disabled={saving}
                  checked={selectedFiles.includes(f)}
                  onChange={(e) => {
                    setPreviewFps(null);
                    setSelectedFiles(
                      e.target.checked ? [...selectedFiles, f] : selectedFiles.filter((p) => p !== f),
                    );
                  }}
                />
                {f}
              </label>
            ))}
          </div>
          <div className="flex items-center gap-2">
            <input
              type="text"
              className="flex-1 rounded border border-border-default bg-surface-subtle px-2 py-1 text-xs"
              placeholder={zh ? "本地提交说明（不自动推送）" : "Local commit message (never pushes)"}
              value={commitMsg}
              onChange={(e) => setCommitMsg(e.target.value)}
            />
            <Button size="xs" disabled={!available || !selectedFiles.length} onClick={() => void handleCommitPreview()}>
              {previewFps ? (zh ? "已核对 " : "Checked ") + selectedFiles.length : zh ? "预览选中文件" : "Preview files"}
            </Button>
            <Button
              size="xs"
              variant="primary"
              disabled={!available || !previewFps || !selectedFiles.length || !commitMsg.trim()}
              onClick={() => void handleCommitExecute()}
            >
              {zh ? "提交选中文件" : "Commit selected"}
            </Button>
          </div>
        </div>
      )}
      <Dialog
        open={confirm || !!discardFiles}
        onClose={close}
        size="sm"
        title={
          discardFiles
            ? zh
              ? "永久删除未提交文件？"
              : "Delete uncommitted files?"
            : zh
              ? "删除工作树及分支？"
              : "Remove worktree and branch?"
        }
        footer={
          <>
            <Button onClick={close}>{zh ? "取消" : "Cancel"}</Button>
            <Button
              variant="danger"
              disabled={changing}
              onClick={() => {
                setConfirm(false);
                void changeCheckout("discard", !!discardFiles);
              }}
            >
              {discardFiles ? (zh ? "强制删除" : "Force discard") : zh ? "确认删除" : "Confirm discard"}
            </Button>
          </>
        }
      >
        <p className="break-all font-mono">{checkout.branch_name}</p>
        <ul className="max-h-60 overflow-auto">
          {discardFiles?.map((file) => (
            <li key={file}>{file}</li>
          ))}
        </ul>
      </Dialog>
    </section>
  );
}

export function RepoPage({ linked = false, sourceTaskId, onOpenSession }: {
  linked?: boolean; sourceTaskId?: string | null; onOpenSession?: (id: string) => void;
}) {
  const { file, path, diff, staged, mode, error, busy, refresh, git, openFile, openDiff, checkouts } = useRepoStore();
  const { client, locale, workspace, repoStatus, setActivePage } = useWorkspaceStore();
  const zh = locale === "zh";
  const canvas = useCanvasStore((s) => s.activeCanvasId);
  const checkoutId = useRepoStore((s) => s.checkoutId);
  const [drawer, showDrawer] = useState(!linked);
  const [browse, setBrowse] = useState(!linked || (!checkoutId && !path && !diff));
  const { layout, openTab, closeTab, split, mergeSingle, resize } = useWorktreeLayout(
    workspace?.workspace_dir ?? "",
    checkoutId,
  );
  useEffect(() => {
    void refresh();
  }, [client, workspace?.workspace_dir, workspace?.repo_root, canvas, refresh, repoStatus]);
  useEffect(() => {
    if (file) {
      openTab({ id: `file:${file.path}`, kind: "file", title: file.path.split("/").pop() || file.path, path: file.path });
    } else if (diff) {
      const label = path ? `${path.split("/").pop()} (diff)` : zh ? "全部差异" : "Full diff";
      openTab({ id: `diff:${path || "all"}:${diff.compare ?? "working"}`, kind: "diff", title: label, path, compare: diff.compare });
    }
  }, [file?.path, diff?.content_fingerprint, path, diff?.compare, openTab, zh]);
  const activeCheckout = checkouts.find((c) => c.id === checkoutId);
  return (
    <div className="flex h-full text-[13px]">
      {browse && <RepoSidebar />}
      <main className="flex min-w-0 flex-1 flex-col">
        <header className="flex min-h-12 flex-wrap items-center gap-2 border-b border-border-subtle px-4 py-1">
          {linked && <Button size="xs" aria-expanded={browse} onClick={() => setBrowse(!browse)}>
            {zh ? "工作树与文件" : "Worktrees & files"}
          </Button>}
          <h1 className="mr-auto truncate font-mono">
            {path || (mode === "git" ? (zh ? "工作区差异" : "Workspace diff") : workspace?.name)}
          </h1>
          {activeCheckout?.attempt_link && activeCheckout.canvas_id === canvas &&
            sourceTaskId !== activeCheckout.attempt_link.task_id ? (
            <Button size="xs" onClick={() => {
              useWorkspaceStore.getState().openCoordinationTask(activeCheckout.attempt_link!.task_id);
            }}>
              {linked ? zh ? "查看来源任务" : "Open source task" : zh ? "返回协作任务" : "Return to task"}
            </Button>
          ) : !linked && (
            <Button size="xs" variant="ghost" onClick={() => setActivePage("bots")}>
              {zh ? "返回 Bot 主页" : "Back to Bot Home"}
            </Button>
          )}
          {activeCheckout?.session_id && (
            <Button
              size="xs"
              variant="ghost"
              onClick={() =>
                openTab(
                  {
                    id: `session:${activeCheckout.session_id}`,
                    kind: "session",
                    title: activeCheckout.session_title || (zh ? "执行会话" : "Session"),
                    sessionId: activeCheckout.session_id,
                  },
                  "secondary",
                )
              }
            >
              {zh ? "关联会话分屏" : "Split session"}
            </Button>
          )}
          {mode === "git" && !checkoutId && (
            <span className="text-xs text-ink-muted">
              {staged ? (zh ? "已暂存" : "Staged") : zh ? "工作区" : "Working tree"}
            </span>
          )}
          {path && (
            <>
              {git?.is_git_repo && (
                <Button
                  size="xs"
                  onClick={() =>
                    void (mode === "git"
                      ? openFile(path)
                      : openDiff(
                          path,
                          !checkoutId &&
                            git.staged.some((f) => f.path === path) &&
                            !git.unstaged.some((f) => f.path === path),
                        ))
                  }
                >
                  {mode === "files" ? "Diff" : zh ? "源码" : "Source"}
                </Button>
              )}
              {!checkoutId && (
                <IconButton
                  aria-label={zh ? "文件影响" : "File impact"}
                  aria-expanded={drawer}
                  active={drawer}
                  onClick={() => showDrawer(!drawer)}
                >
                  <PanelRight size={16} />
                </IconButton>
              )}
            </>
          )}
        </header>
        {checkoutId && <WorktreeActions key={checkoutId + ":" + (activeCheckout?.head_sha ?? "")} />}
        {error && (
          <p role="alert" className="p-4 text-danger-ink">
            {error}
          </p>
        )}
        {busy ? (
          <p role="status" className="m-auto">
            {zh ? "加载中…" : "Loading…"}
          </p>
        ) : file || diff || layout.tabs.length > 0 ? (
          <WorktreeSplitContainer
            layout={layout}
            zh={zh}
            onSelectTab={(tab, pane) => {
              openTab(tab, pane);
              if (tab.kind === "file" && tab.path) void openFile(tab.path);
              else if (tab.kind === "diff") void openDiff(tab.path, tab.compare === "staged", tab.compare);
            }}
            onCloseTab={closeTab}
            onSplit={split}
            onMerge={mergeSingle}
            onResize={resize}
            renderTab={(tab) => {
              if (tab?.kind === "session") {
                if (!activeCheckout || activeCheckout.canvas_id !== canvas || tab.sessionId !== activeCheckout.session_id)
                  return <p role="status" className="m-auto p-3 text-ink-muted">
                    {zh ? "关联会话已失效，请重新选择工作树" : "Session unavailable. Reselect a worktree."}
                  </p>;
                return <CheckoutSession checkout={activeCheckout} zh={zh}
                  key={JSON.stringify([activeCheckout.id, activeCheckout.session_id, activeCheckout.run_id])}
                  open={() => {
                    if (onOpenSession) onOpenSession(activeCheckout.session_id);
                    else {
                      setActivePage("bots");
                      useWorkspaceStore.getState().openAgentsSession(activeCheckout.session_id, activeCheckout.canvas_id);
                    }
                  }} />;
              }
              if (tab?.kind === "file" && file) return <CodeViewer key={file.path} file={file} />;
              if (tab?.kind === "diff" && diff) return <GitDiffViewer diff={diff} />;
              if (file) return <CodeViewer key={file.path} file={file} />;
              if (diff) return <GitDiffViewer diff={diff} />;
              return (
                <p className="m-auto text-ink-muted">
                  {zh ? "选择左侧文件或差异" : "Select a file or diff"}
                </p>
              );
            }}
          />
        ) : (
          !error && (
            <p className="m-auto text-ink-muted">
              {git && !git.bound
                ? zh
                  ? "请先绑定项目目录"
                  : "Bind a project folder first."
                : zh
                  ? "选择文件查看源码与关联节点"
                  : "Choose a file to inspect its source and linked nodes."}
            </p>
          )
        )}
      </main>
      {!checkoutId && drawer && path && <FileImpactDrawer />}
    </div>
  );
}
