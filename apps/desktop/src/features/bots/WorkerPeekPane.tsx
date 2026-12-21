import { useEntityEntry } from "../../stores/keyed";
import { useSessions } from "../../stores/threadSelectors";
import { useEffect, useRef } from "react";
import { X } from "lucide-react";
import type { BotTask } from "../../api/types";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { AgentsStage } from "../agents/AgentsStage";
import { reportError } from "../agents/dispatch";
import { WorkerFollowUp } from "../chat/WorkerFollowUp";

export function WorkerPeekPane({
  sessionId,
  composerId,
  canvasId,
  tasks,
  zh,
  select,
  close,
}: {
  sessionId: string;
  composerId?: string;
  canvasId: string;
  tasks: BotTask[];
  zh: boolean;
  select: (id: string) => void;
  close: () => void;
}) {
  const sessions = useSessions(tasks.flatMap(t => t.session_ids));
  const session = useEntityEntry(useAgentThreadsStore, "sessionsById", sessionId);
  const task = tasks.find((t) => t.session_ids.includes(sessionId));
  const worker = task?.attempts.find((a) => a.session_id === sessionId);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const previous = document.activeElement;
    button.current?.focus();
    return () => {
      if (previous instanceof HTMLElement) previous.focus({ preventScroll: true });
    };
  }, []);
  useEffect(() => {
    const store = useAgentThreadsStore.getState();
    if (!store.sessionsById[sessionId]) void store.loadSessions(canvasId).catch(reportError);
    void store.loadHistory(canvasId, sessionId).catch(reportError);
  }, [canvasId, sessionId]);
  return (
    <aside
      className="desk-pane chat-peek"
      aria-label={zh ? "工作者速览" : "Worker peek"}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          close();
        }
      }}
    >
      <header>
        <select
          aria-label={zh ? "选择工作者" : "Choose worker"}
          value={sessionId}
          onChange={(e) => select(e.target.value)}
        >
          {[...new Set(tasks.flatMap((t) => t.session_ids))].map((id) => (
            <option key={id} value={id}>
              {sessions[id]?.title || id}
            </option>
          ))}
        </select>
        <button
          ref={button}
          className="chat-secondary"
          onClick={close}
          aria-label={zh ? "关闭速览" : "Close peek"}
        >
          <X size={16} />
        </button>
      </header>
      {session && (
        <AgentsStage key={sessionId} compact session={session} task={task} peek composerId={composerId} />
      )}
      {composerId && worker && task?.kind === "task" && (
        <WorkerFollowUp key={worker.attempt_id} worker={worker} taskId={task.source_id} zh={zh} />
      )}
    </aside>
  );
}
