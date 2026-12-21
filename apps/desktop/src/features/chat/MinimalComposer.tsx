import { ArrowUp, ChevronDown, Ellipsis, Plus, Square } from "lucide-react";
import { useState, type ReactNode } from "react";
import type { AgentSession, CodexTurn, CodingPermissionMode } from "../../api/types";
import { Button, Dialog, SelectMenu, Textarea, isImeComposing } from "../../components/ui";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { ReferencePicker } from "./ReferencePicker";
import "./chat-tokens.css";

function ContextRing({ sessionId, zh }: { sessionId: string; zh: boolean }) {
  const budget = useAgentThreadsStore((state) => {
    const last = Object.values(state.runsById)
      .filter((r) => r.sessionId === sessionId && r.status !== "running")
      .sort((a, b) => (b.startedAt ?? "").localeCompare(a.startedAt ?? ""))[0];
    return (
      last?.result?.coding_summary ??
      last?.result?.cost?.coding_summary ??
      last?.record?.cost?.coding_summary
    )?.packet_budget;
  });
  const known = budget && budget.context_budget > 0 && Number.isFinite(budget.compiled_context_tokens);
  const title = known
    ? (zh ? "上轮编译上下文" : "Last compiled context") +
      ` · ${budget.compiled_context_tokens} / ${budget.context_budget} tokens`
    : zh
      ? "暂无上下文用量数据"
      : "Context usage unavailable";
  return (
    <svg role="img" aria-label={title} className="chat-ring" viewBox="0 0 20 20">
      <title>{title}</title>
      <circle cx="10" cy="10" r="7" opacity=".28" />
      {known && (
        <circle
          cx="10"
          cy="10"
          r="7"
          pathLength="100"
          transform="rotate(-90 10 10)"
          strokeDasharray={
            Math.min(100, (100 * budget.compiled_context_tokens) / budget.context_budget) + " 100"
          }
        />
      )}
    </svg>
  );
}

type Props = {
  session: AgentSession;
  compact: boolean;
  zh: boolean;
  prompt: string;
  running: boolean;
  turn?: CodexTurn;
  disabled: boolean;
  steerDisabled: boolean;
  agentModel: string;
  picker: ReactNode;
  notice?: ReactNode;
  permissions: CodingPermissionMode[];
  permission: CodingPermissionMode;
  onPermission: (permission: CodingPermissionMode) => void;
  onCommands?: () => void;
  onSend: () => void;
  onStop: () => void;
  onSteer: () => void;
};

export function MinimalComposer({
  session,
  compact,
  zh,
  prompt,
  running,
  turn,
  disabled,
  steerDisabled,
  agentModel,
  picker,
  notice,
  permissions,
  permission,
  onPermission,
  onCommands,
  onSend,
  onStop,
  onSteer,
}: Props) {
  const notes = useAgentThreadsStore((s) => s.notesBySession[session.id])?.filter((n) => n.attached);
  const [panel, setPanel] = useState<"agent" | "reference">();
  const t = (cn: string, en: string) => (zh ? cn : en);
  const reference = t("引用文件或节点", "Reference a file or node");
  const agent = t("Agent · 模型", "Agent · Model");
  const label = (value: CodingPermissionMode) =>
    zh ? { "read-only": "只读", ask: "询问", auto: "自动" }[value] : value;
  const add = () => setPanel("reference");
  return (
    <div className={"chat-column desk-compose" + (compact ? "" : " pb-5")}>
      <div className="chat-box">
        {!!notes?.length && (
          <div className="chat-notes">
            {notes.map((n) => (
              <button
                type="button"
                key={n.id}
                title={n.comment}
                className="chat-secondary"
                onClick={() =>
                  useAgentThreadsStore
                    .getState()
                    .editNotes(session.id, (prev) => prev.filter((v) => v.id !== n.id))
                }
              >
                {n.path}:{n.line} ×
              </button>
            ))}
          </div>
        )}
        <Textarea
          aria-label={t("任务描述", "Message")}
          rows={compact ? 2 : 3}
          className="max-h-40 w-full resize-none border-none shadow-none"
          value={prompt}
          placeholder={
            turn?.can_steer
              ? t("向正在运行的 Codex 补充指令…", "Send a follow-up to the running Codex turn…")
              : onCommands
                ? t("发消息，@ 引用文件或节点，/ 打开命令", "Message, @ reference or / commands")
                : t("描述任务，@ 引用文件或节点", "Describe a task, @ to reference")
          }
          onChange={(e) => useAgentThreadsStore.getState().setDraft(session.id, e.target.value)}
          onKeyDown={(e) => {
            if (isImeComposing(e)) return;
            const pos = e.currentTarget.selectionStart ?? prompt.length;
            if (!running && e.key === "@" && (pos === 0 || /\s/.test(prompt[pos - 1] ?? ""))) {
              e.preventDefault();
              add();
            }
            if (!running && onCommands && !prompt && e.key === "/") {
              e.preventDefault();
              onCommands();
            }
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey || (compact && !e.shiftKey))) {
              e.preventDefault();
              if (running && turn?.can_steer && !steerDisabled) onSteer();
              else if (!disabled) onSend();
            }
          }}
        />
        <div className="chat-bar">
          {running ? (
            <span className="truncate" role="status">
              {turn
                ? [
                    "Codex",
                    turn.model,
                    turn.execution_location === "worktree"
                      ? t("独立工作树", "Worktree")
                      : t("主工作区", "Direct"),
                    label(turn.permission_mode),
                  ].join(" · ")
                : agentModel}
            </span>
          ) : (
            <>
              <button
                type="button"
                className="chat-secondary"
                aria-label={reference}
                title={reference}
                onClick={add}
              >
                <Plus size={17} />
              </button>
              {!!permissions.length && (
                <SelectMenu
                  ariaLabel={t("权限", "Permission")}
                  variant="ghost"
                  size="xs"
                  value={permission}
                  placement="top"
                  onSelect={onPermission}
                  options={permissions.map((value) => ({ value, label: label(value) }))}
                />
              )}
              <button
                type="button"
                className="chat-secondary chat-picker"
                aria-label={agent}
                title={agentModel}
                aria-haspopup="dialog"
                onClick={() => setPanel("agent")}
              >
                <span className="truncate">{agentModel}</span>
                <ChevronDown size={13} />
                <Ellipsis size={16} />
              </button>
            </>
          )}
          <ContextRing sessionId={session.id} zh={zh} />
          {running && turn?.can_steer && (
            <Button size="sm" disabled={steerDisabled} onClick={onSteer}>
              {t("补充指令", "Send follow-up")}
            </Button>
          )}
          <button
            type="button"
            className="chat-primary chat-send"
            disabled={!running && disabled}
            title={!running && notes?.length ? t("发送全部批注", "Send all notes") : undefined}
            aria-label={
              running
                ? t("停止", "Stop")
                : notes?.length
                  ? t("发送全部批注", "Send all notes")
                  : t("运行", "Run")
            }
            onClick={running ? onStop : onSend}
          >
            {running ? <Square size={12} fill="currentColor" /> : <ArrowUp size={16} />}
          </button>
        </div>
        {notice}
      </div>
      {panel === "agent" && (
        <Dialog
          open
          size="sm"
          title={agent}
          onClose={() => setPanel(undefined)}
          closeLabel={t("关闭", "Close")}
          footer={<Button onClick={() => setPanel(undefined)}>{t("完成", "Done")}</Button>}
        >
          <div className="space-y-3 p-5 text-sm">{picker}</div>
        </Dialog>
      )}
      {panel === "reference" && (
        <ReferencePicker session={session} zh={zh} close={() => setPanel(undefined)} />
      )}
    </div>
  );
}
