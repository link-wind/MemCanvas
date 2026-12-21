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
  function setOpen(value: boolean) {
    usePanels.setState((s) => {
      const open = new Set(s.open);
      if (value) open.add(key);
      else open.delete(key);
      return { open };
    });
  }
  return [expanded, setOpen] as const;
}
