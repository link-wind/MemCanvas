import { runtimeSync } from "../../runtime/runtimeSync";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import type { BotRequest, BotView } from "../../api/types";
import { scope } from "../../runtime/runRegistry";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";

export function readPreference(key: string) {
  try {
    return localStorage.getItem(key) ?? "";
  } catch {
    return "";
  }
}
export function savePreference(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* window-local state remains available */
  }
}

export function useBotHome(cid: string, dir: string) {
  const [view, setView] = useState<BotView>();
  const [error, setError] = useState("");
  const latest = useRef<BotView | undefined>(undefined);
  const histories = useRef(new Map<string, BotView>());
  const sequence = useRef(0);
  const writing = useRef(false);
  const client = useWorkspaceStore((s) => s.client);
  const pending = useRef(false);
  const lastEpoch = useRef(runtimeSync.generation);
  const key = JSON.stringify(["mc:home", dir, cid]);

  const request = useCallback(
    async (params: Omit<BotRequest, "workspace_dir"> = {}) => {
      const { current } = scope();
      const desk = useWorkspaceStore.getState();
      const homeCanvas = desk.canvasOriginId ?? useCanvasStore.getState().activeCanvasId;
      if (!client || writing.current || homeCanvas !== cid) return;
      const id = ++sequence.current;
      const epoch = runtimeSync.generation;
      const old = latest.current;
      const isWrite = !!params.action && params.action !== "open";
      writing.current = isWrite;
      try {
        const data = { workspace_dir: dir, workspace_id: old?.workspace_id, bot_id: old?.bot_id, ...params };
        let next = await client.botHome(cid, data);
        if (!old && !params.bot_id && current() && id === sequence.current) {
          const previous = readPreference(key + next.workspace_id);
          if (previous !== next.bot_id && next.bots.some((b) => b.id === previous && !b.archived))
            next = await client.botHome(cid, { ...data, workspace_id: next.workspace_id, bot_id: previous });
        }
        if (!current() || id !== sequence.current) return;
        if (!runtimeSync.acceptSnapshot(cid, "home:" + next.bot_id, next.state_rev, epoch)) {
          pending.current = next.state_rev != null || epoch !== runtimeSync.generation;
          return;
        }
        if (lastEpoch.current !== epoch) {
          lastEpoch.current = epoch;
          histories.current.clear();
        }
        const past = histories.current.get(next.bot_id);
        if (past?.workspace_id === next.workspace_id) {
          const byId = new Map(past.timeline.map((item) => [item.id, item]));
          for (const item of next.timeline) byId.set(item.id, item);
          next.timeline = Array.from(byId.values()).sort((a, b) => b.cursor - a.cursor);
          if (!params.before) next.before = past.before;
        }
        histories.current.set(next.bot_id, next);
        latest.current = next;
        setView(next);
        setError("");
        if (!next.bots.find((b) => b.id === next.bot_id)?.archived)
          savePreference(key + next.workspace_id, next.bot_id);
        if (!old || isWrite)
          void useAgentThreadsStore
            .getState()
            .loadSessions(cid)
            .catch(() => {});
        return next;
      } catch (err) {
        if (current() && id === sequence.current) {
          const message = err instanceof Error ? err.message : String(err);
          if (err instanceof ApiError && [403,404].includes(err.status)) {
            histories.current.clear();
            latest.current = undefined;
            setView(undefined);
            setError(message);
          } else if (old) useWorkspaceStore.getState().pushToast(message, "error");
          else setError(message);
        }
      } finally {
        if (id === sequence.current) writing.current = false;
        if (pending.current && current() && id === sequence.current) {
          pending.current = false;
          queueMicrotask(() => { if (id === sequence.current) void request(); });
        }
      }
    },
    [cid, client, dir, key],
  );

  useEffect(() => {
    void request();
    return runtimeSync.onHome(cid, () => {
      if (writing.current) pending.current = true;
      else void request();
    });
  }, [cid, request]);
  useEffect(
    () => () => {
      sequence.current++;
    },
    [],
  );
  return { view, request, error };
}
