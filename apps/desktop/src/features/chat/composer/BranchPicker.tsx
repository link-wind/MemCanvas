import { Check, GitBranch } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { GitBranches, RepoStatusResponse } from "../../../api/types";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { ComposerPopover } from "./ComposerPopover";
import type { Picker } from "./usePickerFocusReturn";

type Props = {
  picker: Picker;
  canvasId: string;
  zh: boolean;
  running: boolean;
  repo: RepoStatusResponse;
};

export function BranchPicker(props: Props) {
  const { picker, repo, zh } = props;
  const active = picker.panel === "branch";
  const count = repo.dirty_files?.length ?? 0;
  const branch = repo.branch || repo.head_sha?.slice(0, 8) || "HEAD";
  return (
    <>
      <button
        className="mc-env-item"
        type="button"
        aria-expanded={active}
        aria-label={(zh ? "切换分支 " : "Switch branch ") + branch}
        onMouseDown={(e) => e.preventDefault()}
        onClick={() => (active ? picker.close() : picker.open("branch"))}
      >
        <GitBranch size={12} />
        <span className="truncate">{branch}</span>
        {!!count && <small className="mc-env-dirty">+{count}</small>}
      </button>
      {active && (
        <ComposerPopover picker={picker} className="mc-branches" align="start">
          <BranchList {...props} />
        </ComposerPopover>
      )}
    </>
  );
}

function BranchList({ picker, canvasId, running, zh, repo }: Props) {
  const client = useWorkspaceStore((s) => s.client);
  const [data, setData] = useState<GitBranches>();
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const search = useRef<HTMLInputElement>(null);
  const [error, setError] = useState("");
  // workspace.repo_updated refreshes the workspace's repoStatus object.
  useEffect(() => {
    if (!client) return;
    let current = true;
    setData(undefined);
    setError("");
    void client
      .getGitBranches(canvasId)
      .then((result) => {
        if (current) setData(result);
      })
      .catch((err) => {
        if (current) setError(String(err));
      });
    return () => {
      current = false;
    };
  }, [client, repo, canvasId]);

  async function checkout(branch: string) {
    if (!client || running || busy) return;
    setBusy(true);
    setError("");
    try {
      await client.checkoutGitBranch({ branch, canvas_id: canvasId });
      if (client !== useWorkspaceStore.getState().client) return;
      if (search.current) picker.close();
      void useWorkspaceStore.getState().refreshRepoStatus(canvasId);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  }

  const branches = data?.branches.filter((name) => name.toLowerCase().includes(query.trim().toLowerCase()));
  return (
    <>
      <div className="mc-model-search">
        <input
          ref={search}
          autoFocus
          placeholder={zh ? "搜索本地分支" : "Search local branches"}
          aria-label={zh ? "搜索本地分支" : "Search local branches"}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>
      {running && <p role="status">{zh ? "运行中，结束后可切换分支" : "Wait until the run finishes"}</p>}
      {data?.dirty && (
        <p className="mc-env-dirty">
          {data.dirty_count}
          {zh ? " 个文件有改动，冲突时将停止切换" : " changed files. Conflicts will block switching."}
        </p>
      )}
      {data?.detached && <p>Detached HEAD · {data.head_sha?.slice(0, 8)}</p>}
      {error && <p role="alert">{error}</p>}
      {!data && !error && <p>{zh ? "正在读取分支…" : "Loading branches…"}</p>}
      <div className="mc-models">
        {branches?.map((branch) => (
          <button
            key={branch}
            type="button"
            disabled={running || busy || branch === data?.current}
            aria-pressed={branch === data?.current}
            onClick={() => void checkout(branch)}
          >
            {branch}
            {branch === data?.current && <Check size={15} />}
          </button>
        ))}
        {branches?.length === 0 && <p>{zh ? "没有匹配的分支" : "No matching branches"}</p>}
      </div>
    </>
  );
}
