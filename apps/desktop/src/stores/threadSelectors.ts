import { useRef } from "react";
import { useShallow } from "zustand/react/shallow";
import { useEntityEntries } from "./keyed";
import { useAgentThreadsStore, type ThreadRun } from "./useAgentThreadsStore";

export function useSessions(ids: (string | null | undefined)[]) {
  return useEntityEntries(useAgentThreadsStore, "sessionsById", ids);
}

export function useCanvasSessions(canvasId?: string | null) {
  const ids = useAgentThreadsStore(useShallow(s => Object.keys(s.sessionsById)
    .filter(id => s.sessionsById[id].canvas_id === canvasId)));
  return useSessions(ids);
}

export function useSessionRuns(ids: string[]) {
  const sessions = new Set(ids);
  const keys = useAgentThreadsStore(useShallow(s => Object.keys(s.runsById)
    .filter(id => sessions.has(s.runsById[id].sessionId))));
  return useEntityEntries(useAgentThreadsStore, "runsById", keys);
}

// Navigation only needs lifecycle fields. Token and tool output must not
// invalidate the entire desk or the unopened task panels.
export function useDeskThreads(canvasId: string) {
  const sessionsById = useCanvasSessions(canvasId);
  const activeRunBySession = useEntityEntries(useAgentThreadsStore, "activeRunBySession", Object.keys(sessionsById));
  const inboxById = useAgentThreadsStore(useShallow(s => Object.fromEntries(
    Object.entries(s.inboxById).filter(([, item]) => item.canvas_id === canvasId))));
  type Summary = Pick<ThreadRun, "sessionId" | "status" | "startedAt">;
  const summaries = useRef<Record<string, Summary>>({});
  const runsById = useAgentThreadsStore(useShallow(s => {
    const result: Record<string, Summary> = {};
    for (const id of Object.keys(s.runsById)) {
      const run = s.runsById[id];
      if (run.canvasId !== canvasId) continue;
      let summary = summaries.current[id];
      if (!summary || summary.sessionId !== run.sessionId || summary.status !== run.status || summary.startedAt !== run.startedAt) {
        const { sessionId, status, startedAt } = run;
        summary = { sessionId, status, startedAt };

      }
      result[id] = summary;
    }
    summaries.current = result;
    return result;
  }));
  return { sessionsById, activeRunBySession, inbox: Object.entries(inboxById), runsById };
}

export function useStageRuns(id: string) {
  return Object.values(useSessionRuns([id]))
    .sort((a, b) => Date.parse(a.startedAt ?? "") - Date.parse(b.startedAt ?? ""));
}

export function useSessionInbox(id: string) {
  return useAgentThreadsStore(useShallow(s => Object.fromEntries(
    Object.entries(s.inboxById).filter(([, item]) => item.session_id === id))));
}
