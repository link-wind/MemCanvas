import { useCallback, type SetStateAction } from "react";
import { create } from "zustand";
import { useCanvasStore } from "./useCanvasStore";
import { useWorkspaceStore } from "./useWorkspaceStore";

// Drafts live only in this window. Keep previews, approvals and dispatch state out of this cache.
const useDrafts = create<{ entries: Map<string, unknown> }>(() => ({ entries: new Map() }));

export function useSessionDraft<T>(owner: (string | undefined)[], initial: T, canvasId?: string) {
  const dir = useWorkspaceStore(s => s.workspace?.workspace_dir);
  const canvas = useCanvasStore(s => canvasId ?? s.activeCanvasId);
  const key = JSON.stringify([dir, canvas, ...owner]);
  const entry = useDrafts(s => s.entries.get(key) as T | undefined);
  const save = useCallback((value: SetStateAction<T>) => {
    useDrafts.setState(s => {
      const entries = new Map(s.entries);
      const next = typeof value === "function"
        ? (value as (prev: T) => T)((entries.get(key) as T | undefined) ?? initial)
        : value;
      if (next === undefined || next === "") entries.delete(key);
      else entries.set(key, next);
      return { entries };
    });
  }, [initial, key]);
  return [entry ?? initial, save] as const;
}
