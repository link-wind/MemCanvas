import { pauseOffscreen } from "../chat/domTimer";
import { useSessions, useCanvasSessions } from "../../stores/threadSelectors";
import { Archive, Inbox, Plus, Pencil } from "lucide-react";
import { memo, useEffect, useState } from "react";
import type { AgentSession } from "../../api/types";
import { Button, IconButton, Input, cn } from "../../components/ui";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { AgentsStage } from "./AgentsStage";
import { createThread, reportError } from "./dispatch";

function ApprovalInbox() {
  const items = useAgentThreadsStore((s) => s.inboxById);
  const sessions = useSessions(Object.values(items).map(i => i.session_id));
  const open = useWorkspaceStore((s) => s.openAgentsSession);
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  return (
    <section className="border-b border-border-subtle pb-3">
      <h2 className="mb-2 flex items-center gap-2 px-2 font-medium">
        <Inbox size={15} />
        {zh ? "待处理" : "Inbox"} · {Object.keys(items).length}
      </h2>
      {Object.entries(items).map(([key, item]) => (
        <button
          key={key}
          className="block w-full truncate rounded-sm px-2 py-1.5 text-left text-warning-ink hover:bg-warning-bg"
          onClick={() => {
            if (item.session_id) open(item.session_id, item.canvas_id);
            else if (item.task_id && item.canvas_id === useCanvasStore.getState().activeCanvasId)
              useWorkspaceStore.getState().openCoordinationTask(item.task_id);
            else useWorkspaceStore.getState().setActivePage("bots");
          }}
        >
          {item.kind === "approval"
            ? (zh ? "审批" : "Review") + " · " + item.name
            : item.kind === "decision"
              ? (zh ? "决策" : "Decision") + " · " + item.prompt
              : item.questions[0]?.question || (zh ? "问答" : "Question")}
          <span className="block truncate text-xs text-ink-muted">
            {item.session_id ? sessions[item.session_id]?.title : item.task_id}
          </span>
        </button>
      ))}
    </section>
  );
}

const SessionRow = memo(function SessionRow({ session, selected }: { session: AgentSession; selected: boolean }) {
  const running = useAgentThreadsStore((s) => !!s.activeRunBySession[session.id]);
  const update = useAgentThreadsStore((s) => s.updateSession);
  const open = useWorkspaceStore((s) => s.openAgentsSession);
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  const [name, rename] = useState<string | null>(null);
  const title = session.title || (zh ? "未命名会话" : "Untitled session");
  return (
    <div
      className={cn(
        "group flex items-center rounded-sm px-2 hover:bg-surface-muted",
        selected && "bg-surface-active",
      )}
    >
      {name === null ? (
        <button
          className="min-w-0 flex-1 py-2 text-left"
          onClick={() => open(session.id)}
          aria-current={selected || undefined}
        >
          <span className="block truncate font-medium">{title}</span>
          <span className="flex items-center gap-1.5 text-xs text-ink-muted">
            <span
              ref={running ? pauseOffscreen : undefined}
              aria-label={running ? (zh ? "运行中" : "Running") : undefined}
              className={cn(
                "size-1.5 rounded-full",
                running ? "bg-success-ink motion-safe:animate-pulse" : "bg-ink-faint",
              )}
            />
            {session.executor === "builtin" ? "MemCanvas" : session.executor}
          </span>
        </button>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim()) void update(session.id, { title: name.trim() }).catch(reportError);
            rename(null);
          }}
        >
          <Input
            autoFocus
            aria-label={zh ? "会话名称" : "Session title"}
            value={name}
            onChange={(e) => rename(e.target.value)}
            onBlur={() => rename(null)}
            onKeyDown={(e) => {
              if (e.key === "Escape") rename(null);
            }}
          />
        </form>
      )}
      {name === null && (
        <div className="flex opacity-0 group-focus-within:opacity-100 group-hover:opacity-100">
          <IconButton size="xs" aria-label={zh ? "重命名" : "Rename"} onClick={() => rename(title)}>
            <Pencil size={13} />
          </IconButton>
          <IconButton
            size="xs"
            disabled={running}
            aria-label={zh ? "归档" : "Archive"}
            onClick={() => void update(session.id, { archived: true }).catch(reportError)}
          >
            <Archive size={13} />
          </IconButton>
        </div>
      )}
    </div>
  );
});

export function AgentsPage() {
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  const sessionId = useWorkspaceStore((s) => s.activeSessionId);
  const canvasId = useCanvasStore((s) => s.activeCanvasId);
  const sessions = useCanvasSessions(canvasId);
  const rows = Object.values(sessions).filter((s) => s.canvas_id === canvasId && !s.archived);
  const current = sessionId ? rows.find(s => s.id === sessionId) : rows[0];
  useEffect(() => {
    if (current)
      void useAgentThreadsStore.getState().loadHistory(current.canvas_id, current.id).catch(reportError);
  }, [current?.id]);
  return (
    <div className="flex h-full min-w-0 text-[13px]">
      <aside className="w-56 shrink-0 space-y-3 overflow-y-auto border-r border-border-subtle bg-surface-subtle p-3 xl:w-64">
        <ApprovalInbox />
        <div className="flex items-center justify-between pl-2 font-medium">
          {zh ? "会话" : "Sessions"}
          <Button size="xs" disabled={!canvasId} onClick={() => void createThread()}>
            <Plus size={14} />
            {zh ? "新建" : "New session"}
          </Button>
        </div>
        <div className="space-y-1">
          {rows.map((s) => (
            <SessionRow session={s} key={s.id} selected={current === s} />
          ))}
        </div>
      </aside>
      {current ? (
        <AgentsStage key={current.id} session={current} />
      ) : (
        <main className="m-auto text-ink-secondary">
          {sessionId && canvasId
            ? zh ? "原会话不可用，请从左侧重新选择" : "Session unavailable. Choose another session."
            : canvasId
            ? zh
              ? "新建会话，或从画布派发节点任务"
              : "Create a session or dispatch a Canvas node."
            : zh
              ? "请先打开画布"
              : "Open a canvas first."}
        </main>
      )}
    </div>
  );
}
