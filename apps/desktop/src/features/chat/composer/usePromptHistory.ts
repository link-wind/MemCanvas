import { useRef } from "react";
import { EMPTY_HISTORY, useComposerMediaStore } from "./useComposerMediaStore";

export function usePromptHistory(sessionId: string) {
  const history = useComposerMediaStore(
    (s) => s.historyBySession[sessionId] ?? EMPTY_HISTORY,
  );
  const indexRef = useRef(-1);
  const stashRef = useRef("");

  function resetCursor() {
    indexRef.current = -1;
    stashRef.current = "";
  }

  function handleArrow(
    key: "ArrowUp" | "ArrowDown",
    currentValue: string,
    selectionStart: number,
    selectionEnd: number,
  ): string | null {
    if (!history.length || selectionStart !== selectionEnd) return null;

    if (key === "ArrowUp") {
      const browsing = indexRef.current >= 0;
      const atStart = selectionStart === 0 && !currentValue.includes("\n");
      if (!browsing && currentValue.length > 0 && !atStart) return null;
      if (!browsing) {
        stashRef.current = currentValue;
        indexRef.current = history.length - 1;
      } else if (indexRef.current > 0) {
        indexRef.current -= 1;
      } else {
        return null;
      }
      return history[indexRef.current] ?? null;
    }

    if (indexRef.current < 0) return null;
    const atEnd = selectionStart === currentValue.length;
    if (!atEnd && currentValue.includes("\n")) return null;
    if (indexRef.current < history.length - 1) {
      indexRef.current += 1;
      return history[indexRef.current] ?? null;
    }
    indexRef.current = -1;
    return stashRef.current;
  }

  return { handleArrow, resetCursor };
}
