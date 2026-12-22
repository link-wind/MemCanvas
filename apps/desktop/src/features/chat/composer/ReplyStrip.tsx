import { Reply, X } from "lucide-react";
import { useComposerMediaStore } from "./useComposerMediaStore";

export function ReplyStrip({ sessionId, zh }: { sessionId: string; zh: boolean }) {
  const target = useComposerMediaStore(s => s.replyBySession[sessionId]);
  if (!target) return null;
  return <div className="mc-reply-strip">
    <button type="button" className="flex min-w-0 flex-1 items-center gap-2 text-left"
      onClick={e => {
        const pane = e.currentTarget.closest(".mc-chat-pane");
        const message = Array.from(pane?.querySelectorAll<HTMLElement>("[data-message]") ?? [])
          .find(node => node.dataset.message === target.messageId && node.closest(".mc-chat-pane") === pane);
        if (!message) return;
        message.scrollIntoView({ behavior: "smooth", block: "center" });
        message.dataset.replyHighlight = "true";
        window.setTimeout(() => delete message.dataset.replyHighlight, 1500);
      }}>
      <Reply size={14} className="shrink-0" />
      <strong className="shrink-0">{zh ? "正在回复" : "Replying to"} {target.author}</strong>
      <span className="truncate text-ink-muted">{target.text}</span>
    </button>
    <button type="button" className="chat-secondary" aria-label={zh ? "取消引用" : "Dismiss reply"}
      onClick={() => useComposerMediaStore.getState().setReplyTarget(sessionId)}><X size={14} /></button>
  </div>;
}
