import type {
  AgentSession,
  CodingAgentId,
  CodingPermissionMode,
  CodingTransport,
  ExecutionLocation,
} from "../../api/types";
import { Button, Input, SelectMenu } from "../../components/ui";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import type { codingRunOptions } from "../../stores/useInspectorStore";
import { ExecutionLocationMenu } from "./ExecutionLocationMenu";
import { reportError } from "./dispatch";

export function AgentModelPicker({
  session,
  executor,
  customModel,
  permission,
  options,
  location,
  changing,
  setChanging,
  disabled,
}: {
  session: AgentSession;
  executor: CodingAgentId;
  customModel: string;
  permission: CodingPermissionMode;
  options: ReturnType<typeof codingRunOptions>;
  location: ExecutionLocation;
  changing: boolean;
  setChanging: (value: boolean) => void;
  disabled: boolean;
}) {
  const { client, locale, codingAgents, repoStatus } = useWorkspaceStore();
  const zh = locale === "zh";
  const adapter = codingAgents.find((a) => a.id === executor);
  const draft = useAgentThreadsStore((s) => s.composerBySession[session.id]);
  const threads = useAgentThreadsStore.getState();
  const setModel = (model: string) => threads.configure(session.id, { model });
  const setTransport = (transport: CodingTransport) => threads.configure(session.id, { transport });
  return (
    <>
      <div className="flex items-center gap-3">
        <SelectMenu<CodingAgentId>
          ariaLabel={zh ? "执行器" : "Executor"}
          value={executor}
          placement="top"
          size="xs"
          options={
            codingAgents.length
              ? codingAgents.map((a) => ({
                  value: a.id,
                  label: a.name,
                  disabled: disabled || changing || !a.available,
                }))
              : [{ value: executor, label: executor === "codex" ? "Codex" : executor, disabled: true }]
          }
          onSelect={(executor) => {
            if (executor === session.executor || changing || disabled) return;
            setChanging(true);
            void threads
              .updateSession(session.id, { executor, model: "" })
              .then(() => {
                if (
                  useWorkspaceStore.getState().client === client &&
                  useAgentThreadsStore.getState().sessionsById[session.id]
                ) {
                  threads.configure(session.id, {
                    transport: "auto",
                    permission: "read-only",
                    model: "",
                  });
                }
              })
              .catch(reportError)
              .finally(() => setChanging(false));
          }}
        />
        {options.supportsModel && (
          <Input
            disabled={changing}
            className="h-8 min-w-0 flex-1 text-xs"
            aria-label={zh ? "模型" : "Model"}
            placeholder={zh ? "默认模型" : "Default model"}
            value={customModel}
            onChange={(e) => setModel(e.target.value)}
          />
        )}
      </div>
      <details>
        <summary className="cursor-pointer">{zh ? "高级选项" : "Advanced"}</summary>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          {(adapter?.supports_acp || adapter?.supports_app_server) && (
            <SelectMenu<CodingTransport>
              ariaLabel={zh ? "协议" : "Transport"}
              placement="top"
              value={options.transport}
              size="xs"
              onSelect={setTransport}
              options={
                adapter.supports_app_server
                  ? [
                      { value: "app-server", label: "App Server" },
                      { value: "stream-json", label: "exec" },
                    ]
                  : [
                      { value: "stream-json", label: "stream-json" },
                      { value: "acp", label: "ACP" },
                    ]
              }
            />
          )}
          {!!repoStatus?.is_git_repo && (
            <ExecutionLocationMenu
              value={location}
              onSelect={(location) => threads.configure(session.id, { location })}
            />
          )}
          {(draft?.location || (draft?.transport ?? "auto") !== "auto") && (
            <Button
              size="xs"
              onClick={() => threads.configure(session.id, { location: undefined, transport: "auto" })}
            >
              {zh ? "恢复自动" : "Reset to auto"}
            </Button>
          )}
        </div>
      </details>
      <p className="px-1 pt-2 text-xs text-ink-muted">
        {options.transport === "app-server"
          ? permission === "ask"
            ? zh
              ? "Codex 的审批和提问会出现在收件箱，授权仅限本次请求。"
              : "Codex approvals and questions go to the inbox. Approval applies once."
            : permission === "read-only"
              ? zh
                ? "只读沙箱，拒绝额外权限。提问会出现在收件箱。"
                : "Read-only sandbox. Questions go to the inbox."
              : zh
                ? "在工作区沙箱内自动执行，不授予额外权限。"
                : "Automatic execution in the workspace sandbox without escalation."
          : options.transport === "acp" && permission !== "auto"
            ? zh
              ? "无头 ACP 无法交互审批，需要授权的操作会被拒绝。"
              : "Headless ACP denies interactive permission requests."
            : zh
              ? "权限由外部命令控制，审批不会转发到收件箱。"
              : "The CLI controls permissions. Its prompts do not reach the inbox."}{" "}
        {adapter?.permission_notes}
      </p>
    </>
  );
}
