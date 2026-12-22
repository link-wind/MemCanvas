import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { BotEvent } from "../../api/types";
import { JumpToLatestButton } from "../chat/JumpToLatestButton";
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
  snapKey,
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
  snapKey?: string;
  messages: MessageAnchor[];
  more?: () => Promise<unknown>;
  zh: boolean;
  children: ReactNode;
}) {
  const area = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const [away, setAway] = useState(false);
  const [unread, setUnread] = useState(0);
  const [paging, setPaging] = useState(false);
  const older = useRef<{ top: number; height: number } | null>(null);
  const previous = useRef(count);
  const prevSnap = useRef(snapKey);

  useLayoutEffect(() => {
    const el = area.current!;
    const saved = reading.get(botId);
    if (saved) {
      follow.current = saved.following;
      setAway(!saved.following);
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
    if (snapKey && snapKey !== prevSnap.current) {
      follow.current = true;
      setAway(false);
      setUnread(0);
      if (area.current) area.current.scrollTop = area.current.scrollHeight;
    }
    prevSnap.current = snapKey;
  }, [snapKey]);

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

  function jumpToLatest() {
    follow.current = true;
    setAway(false);
    setUnread(0);
    if (area.current) area.current.scrollTop = area.current.scrollHeight;
  }

  return (
    <div className="desk-log mc-transcript">
      <div
        className="desk-scroll"
        tabIndex={0}
        ref={area}
        onScroll={(e) => {
          const el = e.currentTarget;
          if (!el.clientHeight) return;
          const dist = el.scrollHeight - el.scrollTop - el.clientHeight;
          const atBottom = dist < 32;
          follow.current = atBottom;
          if (atBottom) {
            setAway(false);
            setUnread(0);
          } else if (dist > 48) {
            setAway(true);
          }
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
                setAway(true);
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
          setAway(true);
        }}
      />
      <JumpToLatestButton visible={away || unread > 0} unread={unread} zh={zh} onClick={jumpToLatest} />
    </div>
  );
}
