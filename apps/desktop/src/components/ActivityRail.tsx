import { Bot, FolderGit2, PanelsTopLeft, MessagesSquare, Settings } from "lucide-react";
import { useAgentThreadsStore } from "../stores/useAgentThreadsStore";
import { useModalStore } from "../stores/useModalStore";
import { useWorkspaceStore } from "../stores/useWorkspaceStore";
import { IconButton } from "./ui";

export function ActivityRail() {
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  const page = useWorkspaceStore((s) => s.activePage);
  const navigate = useWorkspaceStore((s) => s.setActivePage);
  const drift = useWorkspaceStore(
    (s) => (s.repoStatus?.stale_code_ref_count ?? 0) + (s.repoStatus?.missing_code_ref_count ?? 0),
  );
  const running = useAgentThreadsStore((s) => Object.keys(s.activeRunBySession).length);
  const pending = useAgentThreadsStore((s) => Object.keys(s.inboxById).length);
  const settings = useModalStore((s) => s.openSettingsModal);
  const items = [
    ["bots", zh ? "Bot 主页" : "Bot home", Bot, 0, pending],
    ["canvas", zh ? "画布" : "Canvas", PanelsTopLeft, 0, 0],
    ["agents", zh ? "智能体" : "Agents", MessagesSquare, running, pending],
    ["files", zh ? "文件与 Git" : "Files & Git", FolderGit2, 0, drift],
  ] as const;
  return (
    <nav
      aria-label={zh ? "工作台" : "Workbench"}
      className="flex w-12 shrink-0 flex-col items-center gap-2 border-r border-border-subtle bg-surface-subtle py-3"
    >
      {items.map(([key, label, Icon, count, alert]) => (
        <IconButton
          key={key}
          size="md"
          className="relative aria-[current=page]:bg-surface-active aria-[current=page]:text-accent-link"
          aria-label={label}
          aria-current={page === key ? "page" : undefined}
          aria-describedby={count || alert ? key + "-counts" : undefined}
          title={label}
          onClick={() => navigate(key)}
        >
          <Icon size={19} aria-hidden />
          <span id={key + "-counts"} className="text-[10px] font-semibold tabular-nums">
            {!!count && (
              <span className="absolute -bottom-1 -right-1 min-w-4 rounded-full bg-module-bg px-1 text-module-ink">
                {count}
                <span className="sr-only">{zh ? " 运行中" : " running"}</span>
              </span>
            )}
            {!!alert && (
              <span className="absolute -right-1 -top-1 min-w-4 rounded-full bg-danger-bg px-1 text-danger-ink">
                {alert}
                <span className="sr-only">
                  {key === "agents" ? (zh ? " 待处理" : " pending") : zh ? " 漂移" : " drift"}
                </span>
              </span>
            )}
          </span>
        </IconButton>
      ))}
      <IconButton
        size="md"
        className="mt-auto"
        aria-label={zh ? "设置" : "Settings"}
        title={zh ? "设置" : "Settings"}
        onClick={() => settings()}
      >
        <Settings size={18} />
      </IconButton>
    </nav>
  );
}
