import { GitBranch, GitFork, Laptop } from "lucide-react";
import type { ExecutionLocation } from "../../../api/types";
import { useAgentThreadsStore } from "../../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";

export interface ComposerEnvBarProps {
  sessionId: string;
  location: ExecutionLocation;
  zh: boolean;
  running: boolean;
}

export function ComposerEnvBar({ sessionId, location, zh, running }: ComposerEnvBarProps) {
  const repoStatus = useWorkspaceStore((s) => s.repoStatus);
  const showDeskTool = useWorkspaceStore((s) => s.showDeskTool);
  if (!repoStatus?.is_git_repo) return null;

  const dirtyCount = repoStatus.dirty_files?.length ?? 0;
  const branch = repoStatus.branch || "HEAD";
  const isWorktree = location === "worktree";
  const nextLocation: ExecutionLocation = isWorktree ? "direct" : "worktree";

  return (
    <div className="mc-env-bar" data-slot="composer-env-bar">
      <button
        type="button"
        className="mc-env-item"
        title={zh ? "查看文件与 Git 状态" : "Open Files & Git"}
        onMouseDown={(e) => e.preventDefault()}
        onClick={() => showDeskTool("files")}
      >
        <GitBranch size={12} />
        <span className="truncate">{branch}</span>
        {dirtyCount > 0 && <small className="mc-env-dirty">+{dirtyCount}</small>}
      </button>
      <button
        type="button"
        className="mc-env-item mc-env-location"
        aria-label={zh ? "切换工作区模式" : "Toggle workspace mode"}
        aria-pressed={isWorktree}
        disabled={running}
        title={
          isWorktree
            ? zh
              ? "隔离 Git 工作树执行（点击切回本机工作区）"
              : "Isolated Git worktree (click for local checkout)"
            : zh
              ? "直接在当前工作区执行（点击切换隔离工作树）"
              : "Direct local checkout (click for isolated worktree)"
        }
        onMouseDown={(e) => e.preventDefault()}
        onClick={() =>
          useAgentThreadsStore.getState().configure(sessionId, { location: nextLocation })
        }
      >
        {isWorktree ? <GitFork size={12} /> : <Laptop size={12} />}
        <span>{isWorktree ? (zh ? "隔离工作树" : "Worktree") : zh ? "本机工作区" : "Local"}</span>
      </button>
    </div>
  );
}
