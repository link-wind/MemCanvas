import type { RefObject } from "react";

export interface MessageAnchor {
  id: string;
  text: string;
}

export function MessageRail({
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
  if (messages.length < 2) return null;
  return (
    <nav className="chat-rail" aria-label={zh ? "消息导航" : "Message navigation"}>
      {messages.map(({ id, text }, index) => {
        const preview = text.trim().replace(/\s+/g, " ").slice(0, 100);
        return (
          <button
            key={id}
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
}
