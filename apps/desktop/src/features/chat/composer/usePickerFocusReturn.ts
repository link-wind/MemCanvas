import { useCallback, useEffect, useRef, useState } from "react";

type Panel =
  | "model"
  | "effort"
  | "permission"
  | "usage"
  | "more"
  | "runtime"
  | "reference"
  | "autocomplete";

export function usePickerFocusReturn() {
  const field = useRef<HTMLTextAreaElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const [panel, open] = useState<Panel>();
  const close = useCallback(() => {
    open(undefined);
    field.current?.focus({ preventScroll: true });
  }, []);
  useEffect(() => {
    if (!panel) return;
    const outside = (e: Event) => {
      const target = e.target;
      if (!(target instanceof Element) || target.closest('[role="menu"]')) return;
      if (card.current?.contains(target)) {
        if (target !== field.current || panel === "autocomplete") return;
      }
      open(undefined);
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
    };
  }, [panel]);
  return { field, card, panel, open, close };
}

export type Picker = ReturnType<typeof usePickerFocusReturn>;
