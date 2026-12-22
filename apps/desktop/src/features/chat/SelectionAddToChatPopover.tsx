import { Quote } from "lucide-react";
import { useEffect, useState, type RefObject } from "react";
import { Popover } from "../../components/ui";
import { useComposerMediaStore, type ReplyTarget } from "./composer/useComposerMediaStore";

export function SelectionAddToChatPopover({ card, sessionId, zh }: {
  card: RefObject<HTMLElement | null>; sessionId: string; zh: boolean;
}) {
  const [selection, setSelection] = useState<{ target: ReplyTarget; anchor: { contextElement: Element; getBoundingClientRect: () => DOMRect } }>();
  useEffect(() => {
    const pane = card.current?.closest(".mc-chat-pane");
    if (!pane) return;
    let timer: number;
    let dragging = false;
    function settle() {
      clearTimeout(timer);
      setSelection(undefined);
      if (dragging) return;
      timer = window.setTimeout(() => {
        const sel = window.getSelection();
        const text = sel?.toString().trim();
        if (!text || !sel?.rangeCount) return;
        const range = sel.getRangeAt(0).cloneRange();
        const node = range.commonAncestorContainer;
        const message = (node instanceof Element ? node : node.parentElement)?.closest<HTMLElement>("[data-message]");
        if (!message?.dataset.message || message.closest(".mc-chat-pane") !== pane) return;
        const anchor = {
          contextElement: message,
          getBoundingClientRect: () => range.getBoundingClientRect?.() ?? message.getBoundingClientRect(),
        };
        setSelection({ anchor, target: {
          messageId: message.dataset.message, author: message.dataset.author || "Agent", text,
        } });
      }, 90);
    }
    function start() { dragging = true; clearTimeout(timer); }
    function end() { if (dragging) { dragging = false; settle(); } }
    pane.addEventListener("pointerdown", start);
    document.addEventListener("pointerup", end);
    document.addEventListener("pointercancel", end);
    document.addEventListener("selectionchange", settle);
    return () => {
      clearTimeout(timer);
      pane.removeEventListener("pointerdown", start);
      document.removeEventListener("pointerup", end);
      document.removeEventListener("pointercancel", end);
      document.removeEventListener("selectionchange", settle);
    };
  }, [card, sessionId]);

  if (!selection) return null;
  return <Popover open anchor={selection.anchor} align="center" initialFocus={false} finalFocus={false}
    className="p-1" onOpenChange={open => { if (!open) setSelection(undefined); }}>
    <button type="button" className="flex items-center gap-1.5 rounded-lg px-2 py-1 hover:bg-surface-muted"
      onMouseDown={e => e.preventDefault()} onClick={() => {
        useComposerMediaStore.getState().setReplyTarget(sessionId, selection.target);
        window.getSelection()?.removeAllRanges();
        setSelection(undefined);
        card.current?.querySelector<HTMLElement>(".mc-prompt")?.focus();
      }}>
      <Quote size={14} />{zh ? "加入对话" : "Add to chat"}
    </button>
  </Popover>;
}
