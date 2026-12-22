import { useEffect } from "react";
import { create } from "zustand";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

// Only disclosure keys survive a remount. Drop them with the owning API client.
const panels = () => create<{ open: Set<string> }>(() => ({ open: new Set() }));
const byClient = new WeakMap<object, ReturnType<typeof panels>>();

export function useChatDisclosure(...parts: Array<string | null | undefined>) {
  const client = useWorkspaceStore((s) => s.client) ?? useWorkspaceStore;
  const workspace = useWorkspaceStore((s) => s.workspace?.workspace_dir);
  const key = JSON.stringify([workspace, ...parts]);
  const usePanels = byClient.get(client) ?? panels();
  byClient.set(client, usePanels);
  const expanded = usePanels((s) => s.open.has(key));
  // Only persist transcript toggles, never their text or tool arguments.
  const storageKey = workspace && ["reasoning", "tools"].includes(parts[0] ?? "") ? "mc:panel:" + key : null;
  useEffect(() => {
    if (!storageKey) return;
    try {
      if (sessionStorage.getItem(storageKey) === "1") {
        usePanels.setState(s => ({ open: new Set(s.open).add(key) }));
      }
    } catch { /* In-memory toggles still work in private mode. */ }
  }, [key, storageKey, usePanels]);
  function setOpen(value: boolean) {
    if (storageKey) {
      try {
        if (value) sessionStorage.setItem(storageKey, "1");
        else sessionStorage.removeItem(storageKey);
      } catch { /* Storage is optional. */ }
    }
    usePanels.setState((s) => {
      const open = new Set(s.open);
      if (value) open.add(key);
      else open.delete(key);
      return { open };
    });
  }
  return [expanded, setOpen] as const;
}
