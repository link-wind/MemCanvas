import { Folder, GitFork, Laptop } from "lucide-react";
import type { ExecutionLocation } from "../../../api/types";
import { Tooltip } from "../../../components/ui";
import { useAgentThreadsStore } from "../../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { BranchPicker } from "./BranchPicker";
import type { Picker } from "./usePickerFocusReturn";

export interface ComposerEnvBarProps {
  picker: Picker;
  canvasId: string;
  sessionId: string;
  location: ExecutionLocation;
  zh: boolean;
  running: boolean;
}

export function ComposerEnvBar({ picker, canvasId, sessionId, location, zh, running }: ComposerEnvBarProps) {
  const repoStatus = useWorkspaceStore((s) => s.repoStatus);
  const toast = useWorkspaceStore((s) => s.pushToast);
  const git = !!repoStatus?.is_git_repo;
  const path = repoStatus?.repo_root;
  if (!git && !(repoStatus?.bound && path)) return null;

  async function copy() {
    if (!path) return;
    try {
      await navigator.clipboard.writeText(path);
      toast(zh ? "已复制项目路径" : "Project path copied", "success");
    } catch {
      toast(zh ? "无法复制项目路径" : "Unable to copy project path", "error");
    }
  }
  const isWorktree = location === "worktree";
  const nextLocation: ExecutionLocation = isWorktree ? "direct" : "worktree";

  return (
    <div className="mc-env-bar" data-slot="composer-env-bar">
      {path && (
        <Tooltip content={(zh ? "复制路径 · " : "Copy path · ") + path}>
          <button
            className="mc-env-item"
            type="button"
            aria-label={zh ? "复制项目路径" : "Copy project path"}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => void copy()}
          >
            <Folder size={12} />
            <span className="truncate">{path.split(/[\\/]/).pop()}</span>
          </button>
        </Tooltip>
      )}
      {git && <BranchPicker picker={picker} repo={repoStatus} canvasId={canvasId} zh={zh} running={running} />}
      {git && (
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
          onClick={() => useAgentThreadsStore.getState().configure(sessionId, { location: nextLocation })}
        >
          {isWorktree ? <GitFork size={12} /> : <Laptop size={12} />}
          <span>{isWorktree ? (zh ? "隔离工作树" : "Worktree") : zh ? "本机工作区" : "Local"}</span>
        </button>
      )}
    </div>
  );
}
