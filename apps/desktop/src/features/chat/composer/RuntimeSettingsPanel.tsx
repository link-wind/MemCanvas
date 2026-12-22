import { ArrowLeft } from "lucide-react";
import type { CodingTransport, ExecutionLocation } from "../../../api/types";
import { useAgentThreadsStore } from "../../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import type { ModelProps } from "./ModelEffortSwitcher";

export function RuntimeSettingsPanel({
  sessionId,
  executor,
  zh,
  running,
  back,
}: ModelProps & { back: () => void }) {
  const agent = useWorkspaceStore((s) => s.codingAgents.find((a) => a.id === executor));
  const git = useWorkspaceStore((s) => s.repoStatus?.is_git_repo);
  const draft = useAgentThreadsStore((s) => s.composerBySession[sessionId]);
  const configure = useAgentThreadsStore((s) => s.configure);
  const transport = zh ? "协议" : "Transport";
  const location = zh ? "执行位置" : "Execution location";
  const auto = { value: "auto", label: zh ? "自动" : "Auto" } as const;
  const protocols: { value: CodingTransport; label: string }[] = [auto];
  if (agent?.supports_app_server) protocols.push({ value: "app-server", label: "App Server" });
  if (agent?.supports_stream_json || agent?.supports_app_server) {
    protocols.push({ value: "stream-json", label: agent.supports_app_server ? "exec" : "stream-json" });
  }
  if (agent?.supports_acp) protocols.push({ value: "acp", label: "ACP" });

  return (
    <div className="mc-runtime">
      <button
        className="chat-secondary"
        type="button"
        autoFocus
        onClick={back}
        aria-label={zh ? "返回模型选择" : "Back to models"}
      >
        <ArrowLeft size={15} />
        <strong>{zh ? "会话运行设置" : "Session runtime settings"}</strong>
      </button>
      {running && <p>{zh ? "下一回合生效" : "Applies next turn"}</p>}
      {(agent?.supports_acp || agent?.supports_app_server) && (
        <div>
          {transport}
          <RuntimeChoice<CodingTransport>
            ariaLabel={transport}
            options={protocols}
            value={draft?.transport ?? "auto"}
            onSelect={(value) => configure(sessionId, { transport: value })}
          />
        </div>
      )}
      {git && (
        <div>
          {location}
          <RuntimeChoice<ExecutionLocation | "auto">
            ariaLabel={location}
            options={[
              auto,
              { value: "direct", label: zh ? "本机工作区" : "Local workspace" },
              { value: "worktree", label: zh ? "隔离工作树" : "Isolated worktree" },
            ]}
            value={draft?.location ?? "auto"}
            onSelect={(value) => configure(sessionId, { location: value === "auto" ? undefined : value })}
          />
        </div>
      )}
      <button
        type="button"
        className="chat-secondary"
        onClick={() => configure(sessionId, { location: undefined, transport: "auto" })}
      >
        {zh ? "恢复自动" : "Reset to auto"}
      </button>
    </div>
  );
}

function RuntimeChoice<T extends string>({
  ariaLabel,
  value,
  onSelect,
  options,
}: {
  ariaLabel: string;
  value: T;
  onSelect: (value: T) => void;
  options: { value: T; label: string }[];
}) {
  return (
    <div className="mc-runtime-options" role="group" aria-label={ariaLabel}>
      {options.map((item) => (
        <button
          key={item.value}
          type="button"
          aria-pressed={value === item.value}
          onClick={() => onSelect(item.value)}
        >
          {item.label}
        </button>
      ))}
    </div>
  );
}
