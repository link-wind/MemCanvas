import { create } from "zustand";
import type { MemCanvasApiClient } from "../api/client";

type SwitchRequest = {
  entries: [string, string][];
  drafts: number;
  finish: (stop: boolean) => void;
};
export const useSwitchGuard = create<{ pending?: SwitchRequest }>(() => ({}));

export async function requestSwitch(client: MemCanvasApiClient, locale: string) {
  const entries = Object.entries((await client.workspaceActivity?.()) ?? {});
  const { useAgentThreadsStore } = await import("../stores/useAgentThreadsStore");
  const drafts = Object.values(useAgentThreadsStore.getState().draftsBySession).filter((s) =>
    s.trim(),
  ).length;
  if (!entries.length && !drafts) return [];
  const stopped = locale === "zh" ? "已留在当前项目" : "Stayed in this project";
  if (useSwitchGuard.getState().pending) throw new Error(stopped);
  return new Promise<string[]>((resolve, reject) => {
    useSwitchGuard.setState({
      pending: {
        entries,
        drafts,
        finish(stop) {
          useSwitchGuard.setState({ pending: undefined });
          if (stop) resolve(entries.map(([id]) => id));
          else reject(new Error(stopped));
        },
      },
    });
  });
}
