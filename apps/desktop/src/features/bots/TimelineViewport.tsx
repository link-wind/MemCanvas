import { ArrowDown } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { BotEvent } from "../../api/types";
import { MessageRail, type MessageAnchor } from "../chat/MessageRail";

export interface Reading {
  top: number;
  following: boolean;
  expanded: string[];
}

export function TimelineViewport({
  botId,
  reading,
  visible,
  count,
  last,
  messages,
  more,
  zh,
  children,
}: {
  botId: string;
  reading: Map<string, Reading>;
  visible: boolean;
  count: number;
  last?: BotEvent;
  messages: MessageAnchor[];
  more?: () => Promise<unknown>;
  zh: boolean;
  children: ReactNode;
}) {
  const area = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const [unread, setUnread] = useState(0);
  const [paging, setPaging] = useState(false);
  const older = useRef<{ top: number; height: number } | null>(null);
  const previous = useRef(count);
  useLayoutEffect(() => {
    const el = area.current!;
    const saved = reading.get(botId);
    if (saved) {
      follow.current = saved.following;
      el.querySelectorAll("details").forEach((detail) => {
        detail.open = saved.expanded.includes(
          detail.closest<HTMLElement>("[data-run]")?.dataset.run ?? "tasks",
        );
      });
      el.scrollTop = saved.top;
    }
    return () => {
      const expanded = Array.from(el.querySelectorAll("details[open]")).map(
        (detail) => detail.closest<HTMLElement>("[data-run]")?.dataset.run ?? "tasks",
      );
      reading.set(botId, { top: el.scrollTop, following: follow.current, expanded });
    };
  }, [botId, reading]);
  useLayoutEffect(() => {
    const el = area.current;
    if (!el || !visible) return;
    if (older.current && !paging) {
      el.scrollTop = older.current.top + el.scrollHeight - older.current.height;
      older.current = null;
    } else if (follow.current) el.scrollTop = el.scrollHeight;
    else if (!paging && count > previous.current) setUnread((n) => n + count - previous.current);
    previous.current = count;
  }, [count, last?.summary, last?.status, visible, paging]);
  useEffect(() => {
    const el = area.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      if (visible && follow.current) el.scrollTop = el.scrollHeight;
    });
    observer.observe(el.firstElementChild!);
    return () => observer.disconnect();
  }, [visible]);
  return (
    <div className="desk-log">
      <div
        className="desk-scroll"
        tabIndex={0}
        ref={area}
        onScroll={(e) => {
          const el = e.currentTarget;
          if (!el.clientHeight) return;
          follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 32;
          if (follow.current) setUnread(0);
        }}
      >
        <div className="desk-story chat-column">
          {more && (
            <button
              className="desk-link"
              disabled={paging}
              onClick={async () => {
                const el = area.current!;
                older.current = { top: el.scrollTop, height: el.scrollHeight };
                follow.current = false;
                setPaging(true);
                try {
                  await more();
                } finally {
                  setPaging(false);
                }
              }}
            >
              {zh ? "加载更早的记录" : "Load earlier activity"}
            </button>
          )}
          {children}
        </div>
      </div>
      <MessageRail
        messages={messages}
        viewport={area}
        zh={zh}
        onJump={() => {
          follow.current = false;
        }}
      />
      {!!unread && (
        <button
          className="desk-jump"
          onClick={() => {
            follow.current = true;
            area.current!.scrollTop = area.current!.scrollHeight;
            setUnread(0);
          }}
        >
          <ArrowDown />
          {unread} {zh ? "条新消息" : "new"}
        </button>
      )}
    </div>
  );
}
