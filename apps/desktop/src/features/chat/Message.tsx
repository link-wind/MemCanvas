import { Copy, Pin, Quote } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useAgentThreadsStore, type ThreadRun } from "../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { reportError } from "../agents/dispatch";
import type { MessageAnchor } from "./MessageRail";

export function followUps(run?: ThreadRun): MessageAnchor[] {
  if (!run) return [];
  return (
    run.codexTurn?.accepted_inputs ??
    run.result?.coding_summary?.accepted_inputs ??
    run.result?.cost?.coding_summary?.accepted_inputs ??
    run.record?.cost?.coding_summary?.accepted_inputs ??
    []
  ).map((text, index) => ({
    id: run.id + ":" + index,
    text,
  }));
}

export function Message({
  message,
  sessionId,
  time,
  children,
  zh,
}: {
  message: MessageAnchor;
  sessionId?: string;
  time?: string;
  children?: ReactNode;
  zh: boolean;
}) {
  const [pinned, setPinned] = useState(false);
  const user = !children;
  const date = time && new Date(time);
  const copy = async () => {
    await navigator.clipboard.writeText(message.text);
    useWorkspaceStore.getState().pushToast(zh ? "已复制" : "Copied", "info");
  };
  const quote = () => {
    if (!sessionId) return;
    const store = useAgentThreadsStore.getState();
    const draft = store.draftsBySession[sessionId];
    store.setDraft(sessionId, (draft ? draft + "\n" : "") + message.text.replace(/^/gm, "> ") + "\n");
  };
  return (
    <div className="chat-message" data-message={message.id} data-pinned={pinned}>
      {children ?? <p className="desk-user">{message.text}</p>}
      <div className="chat-actions" data-user={user}>
        {date && Number.isFinite(+date) && (
          <time dateTime={time}>
            {date.toLocaleTimeString(zh ? "zh" : "en", { hour: "2-digit", minute: "2-digit" })}
          </time>
        )}
        <button
          type="button"
          aria-label={zh ? "复制消息" : "Copy message"}
          onClick={() => void copy().catch(reportError)}
        >
          <Copy size={13} />
        </button>
        {sessionId && (
          <button type="button" aria-label={zh ? "引用回复" : "Quote reply"} onClick={quote}>
            <Quote size={13} />
          </button>
        )}
        <button
          type="button"
          aria-label={zh ? "标记消息" : "Mark message"}
          aria-pressed={pinned}
          onClick={() => setPinned(!pinned)}
        >
          <Pin size={13} />
        </button>
      </div>
    </div>
  );
}
