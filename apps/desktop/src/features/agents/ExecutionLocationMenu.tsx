import type { ExecutionLocation } from "../../api/types";
import { SelectMenu } from "../../components/ui";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

export function ExecutionLocationMenu({
  value,
  onSelect,
}: {
  value: ExecutionLocation;
  onSelect: (location: ExecutionLocation) => void;
}) {
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  const git = useWorkspaceStore((s) => s.repoStatus?.is_git_repo);
  if (!git) return null;
  return (
    <SelectMenu<ExecutionLocation>
      ariaLabel={zh ? "执行位置" : "Execution location"}
      placement="top"
      size="xs"
      value={value}
      onSelect={onSelect}
      options={[
        { value: "direct", label: zh ? "主工作区" : "Direct" },
        { value: "worktree", label: zh ? "独立工作树" : "Worktree" },
      ]}
    />
  );
}
