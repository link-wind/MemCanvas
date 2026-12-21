import { FileCode2, Folder, GitBranch, RefreshCw } from "lucide-react";
import { useMemo } from "react";
import type { RepoEntry } from "../../api/types";
import { Button, Disclosure, IconButton, SegmentedControl, cn } from "../../components/ui";
import { useRepoStore } from "../../stores/useRepoStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

interface Directory {
  children: Map<string, Directory>;
  files: RepoEntry[];
}
function buildTree(files: RepoEntry[]) {
  const root: Directory = { children: new Map(), files: [] };
  for (const file of files) {
    let dir = root;
    for (const name of file.path.split("/").slice(0, -1)) {
      if (!dir.children.has(name)) dir.children.set(name, { children: new Map(), files: [] });
      dir = dir.children.get(name)!;
    }
    dir.files.push(file);
  }
  return root;
}

function FileTree({ dir, prefix = "" }: { dir: Directory; prefix?: string }) {
  const path = useRepoStore((s) => s.path);
  const open = useRepoStore((s) => s.openFile);
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  return (
    <>
      {[...dir.children].map(([name, child]) => (
        <Disclosure
          key={name}
          defaultOpen={path?.startsWith(prefix + name + "/")}
          summaryClassName="h-7 rounded-sm px-1 hover:bg-surface-muted"
          contentClassName="ml-2 border-l border-border-subtle pl-2"
          summary={
            <>
              <Folder size={14} className="shrink-0 text-icon-muted" />
              <span className="truncate">{name}</span>
            </>
          }
        >
          <FileTree dir={child} prefix={prefix + name + "/"} />
        </Disclosure>
      ))}
      {dir.files.map((f) => (
        <button
          key={f.path}
          aria-label={f.path}
          title={f.path}
          onClick={() => void open(f.path)}
          className={cn(
            "flex h-7 w-full items-center gap-1.5 rounded-sm px-2 hover:bg-surface-muted",
            path === f.path && "bg-surface-active text-accent-link",
          )}
        >
          <FileCode2 size={14} className="shrink-0 text-icon-muted" />
          <span className="truncate">{f.path.split("/").pop()}</span>
          {!!f.node_ids.length && (
            <span className="ml-auto rounded-full bg-module-bg px-1.5 text-xs text-module-ink">
              {f.node_ids.length}
            </span>
          )}
          {f.drift_status !== "ok" && (
            <span className="text-xs text-danger-ink">
              {zh ? (f.drift_status === "missing" ? "缺失" : "漂移") : f.drift_status}
            </span>
          )}
        </button>
      ))}
    </>
  );
}

export function RepoSidebar() {
  const { files, git, mode, path, refresh, openDiff, openFile } = useRepoStore();
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  const { checkouts, checkoutId, selectCheckout } = useRepoStore();
  const tree = useMemo(() => buildTree(files), [files]);
  const tabs = [
    { value: "files", label: zh ? "文件" : "Files" },
    { value: "git", label: zh ? "Git 变更" : "Git changes" },
  ] as const;
  return (
    <aside className="flex w-60 shrink-0 flex-col border-r border-border-subtle bg-surface-subtle xl:w-72">
      <div className="flex min-h-12 items-center justify-between gap-1 border-b border-border-subtle px-3">
        {git?.is_git_repo ? (
          <SegmentedControl
            ariaLabel={zh ? "仓库" : "Repository"}
            options={[...tabs]}
            value={mode}
            onChange={(value) => {
              if (value === mode) return;
              if (value === "git") void openDiff();
              else if (path) void openFile(path);
              else useRepoStore.setState({ mode: "files", diff: undefined });
            }}
          />
        ) : (
          <h2 className="font-semibold">{tabs[0].label}</h2>
        )}
        <IconButton
          aria-label={zh ? "刷新" : "Refresh"}
          onClick={() => {
            void refresh();
            if (mode === "git") void openDiff(path, useRepoStore.getState().staged);
            else if (path) void openFile(path);
          }}
        >
          <RefreshCw size={14} />
        </IconButton>
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-2">
        {git?.is_git_repo && (!!checkouts.length || checkoutId) && (
          <section className="mb-2 space-y-1 border-b border-border-subtle pb-2">
            <h2 className="px-2 py-1 text-xs font-medium text-ink-muted">Worktrees</h2>
            <Button
              size="xs"
              variant="ghost"
              aria-pressed={!checkoutId}
              onClick={() => {
                selectCheckout();
                void openDiff();
              }}
            >
              <GitBranch size={14} />
              {zh ? "主工作区" : "Main checkout"} · {git.branch}
            </Button>
            {checkouts.map((c) => (
              <button
                key={c.id}
                aria-pressed={checkoutId === c.id}
                title={c.error ?? c.worktree_path}
                onClick={() => {
                  selectCheckout(c.id);
                  if (!c.error) void openDiff();
                }}
                className={cn(
                  "block w-full rounded-sm px-2 py-1.5 text-left hover:bg-surface-muted",
                  checkoutId === c.id && "bg-surface-active text-accent-link",
                )}
              >
                <span className="block truncate font-medium">{c.session_title || c.branch_name}</span>
                <span className="block truncate text-xs text-ink-secondary">{c.node_titles?.join(", ")}</span>
                <span className="block truncate font-mono text-xs">
                  {c.branch_name} → {c.target_branch}
                </span>
                <span className="text-xs text-ink-muted">
                  {c.error ??
                    (c.running
                      ? zh
                        ? "运行中"
                        : "Running"
                      : c.status === "merged"
                        ? zh
                          ? "已合并"
                          : "Merged"
                        : `${c.commit_count} ${zh ? "个提交" : "commits"}`)}
                  {c.dirty && (zh ? " · 未提交" : " · Uncommitted")}
                </span>
              </button>
            ))}
          </section>
        )}
        {git?.is_git_repo && mode === "git" ? (
          <>
            <p className="flex items-center gap-2 px-2 py-2 font-mono text-xs">
              <GitBranch size={14} />
              {git.branch || "HEAD"} ↑{git.ahead} ↓{git.behind}
              {git.head_sha && <span className="ml-auto opacity-60">{git.head_sha.slice(0, 7)}</span>}
            </p>
            {git.clean && !(git.branch_commits?.length) && (
              <p className="px-2 text-ink-muted">{zh ? "工作区干净" : "Working tree clean"}</p>
            )}
            {!!git.branch_commits?.length && (
              <section className="mb-3">
                <div className="flex items-center justify-between px-2 text-xs font-medium text-ink-muted">
                  {zh ? "分支提交" : "Branch commits"} · {git.branch_commits.length}
                  <Button size="xs" variant="ghost" onClick={() => void openDiff(undefined, false, "branch")}>
                    {zh ? "全部" : "All"}
                  </Button>
                </div>
                {git.branch_commits.map((item) => (
                  <button
                    key={`br:${item.path}`}
                    title={item.old_path ? `${item.old_path} → ${item.path}` : item.path}
                    className={cn(
                      "flex w-full gap-2 rounded-sm px-2 py-1 text-left hover:bg-surface-muted",
                      path === item.path && "bg-surface-active",
                    )}
                    onClick={() => void openDiff(item.path, false, "branch")}
                  >
                    <span className="font-mono text-success-ink">{item.status}</span>
                    <span className="truncate">{item.path}</span>
                  </button>
                ))}
              </section>
            )}
            {(["staged", "unstaged", "untracked"] as const).map((group, index) => (
              <section key={group} className="mb-3">
                <div className="flex items-center justify-between px-2 text-xs font-medium text-ink-muted">
                  {(zh ? ["已暂存", "未暂存", "未跟踪"] : ["Staged", "Unstaged", "Untracked"])[index]} ·{" "}
                  {git[group].length}
                  {group !== "untracked" && (
                    <Button
                      size="xs"
                      variant="ghost"
                      onClick={() => void openDiff(undefined, group === "staged", group)}
                    >
                      {zh ? "全部" : "All"}
                    </Button>
                  )}
                </div>
                {git[group].map((item) => (
                  <button
                    key={`${group}:${item.path}`}
                    title={item.path}
                    className={cn(
                      "flex w-full gap-2 rounded-sm px-2 py-1 text-left hover:bg-surface-muted",
                      path === item.path && "bg-surface-active",
                    )}
                    onClick={() => void openDiff(item.path, group === "staged", group)}
                  >
                    <span className="font-mono text-warning-ink">
                      {item.status[group === "staged" ? 0 : 1]}
                    </span>
                    <span className="truncate">{item.path}</span>
                  </button>
                ))}
              </section>
            ))}
          </>
        ) : (
          <div
            onKeyDown={(e) => {
              if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
              const buttons = Array.from(
                e.currentTarget.querySelectorAll<HTMLButtonElement>("button, summary"),
              );
              const idx = buttons.indexOf(document.activeElement as HTMLButtonElement);
              if (idx < 0) return;
              e.preventDefault();
              const next = buttons[e.key === "ArrowDown" ? idx + 1 : idx - 1];
              next?.focus();
            }}
          >
            <FileTree dir={tree} />
          </div>
        )}
      </div>
    </aside>
  );
}
