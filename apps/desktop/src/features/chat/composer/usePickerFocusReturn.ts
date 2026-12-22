import type { Editor } from "@tiptap/react";
import { useCallback, useRef, useState } from "react";

type Panel =
  | "branch"
  | "model"
  | "effort"
  | "permission"
  | "usage"
  | "more"
  | "runtime"
  | "reference"
  | "autocomplete";

export function usePickerFocusReturn() {
  const field = useRef<Editor | null>(null);
  const card = useRef<HTMLDivElement>(null);
  const [panel, open] = useState<Panel>();
  const close = useCallback(() => {
    open(undefined);
    if (field.current && !field.current.isDestroyed) field.current.view.focus();
  }, []);
  return { field, card, panel, open, close };
}

export type Picker = ReturnType<typeof usePickerFocusReturn>;
