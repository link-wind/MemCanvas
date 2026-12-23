import { memo, useLayoutEffect, useRef, type RefObject } from "react";

export interface MessageAnchor {
  id: string;
  text: string;
}

export const MessageRail = memo(function MessageRail({
  messages,
  viewport,
  zh,
  onJump,
}: {
  messages: MessageAnchor[];
  viewport: RefObject<HTMLElement | null>;
  zh: boolean;
  onJump?: () => void;
}) {
  const rail = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const root = viewport.current;
    if (!root || !rail.current || typeof IntersectionObserver === "undefined") return;
    const ticks = new Map(Array.from(rail.current.querySelectorAll("button"), tick => [tick.dataset.tick, tick]));
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        const tick = ticks.get((entry.target as HTMLElement).dataset.message);
        if (tick) tick.dataset.inView = String(entry.isIntersecting);
      }
    }, { root });
    root.querySelectorAll<HTMLElement>("[data-message]").forEach(node => {
      if (ticks.has(node.dataset.message)) observer.observe(node);
    });
    return () => observer.disconnect();
  }, [viewport, messages]);
  if (messages.length < 2) return null;
  return (
    <nav ref={rail} className="chat-rail" aria-label={zh ? "消息导航" : "Message navigation"}>
      {messages.map(({ id, text }, index) => {
        const preview = text.trim().replace(/\s+/g, " ").slice(0, 100);
        return (
          <button
            key={id} data-tick={id} data-in-view="false"
            type="button"
            aria-label={`${index + 1} · ${preview}`}
            onClick={() => {
              const target = Array.from(
                viewport.current?.querySelectorAll<HTMLElement>("[data-message]") ?? [],
              ).find((el) => el.dataset.message === id);
              if (!target) return;
              onJump?.();
              target.scrollIntoView({
                block: "start",
                behavior: window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
                  ? "instant"
                  : "smooth",
              });
            }}
          >
            <span aria-hidden="true">{preview}</span>
          </button>
        );
      })}
    </nav>
  );
});
