import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import type { TaskSnapshot } from "../../api/types";
import { scope } from "../../runtime/runRegistry";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { reportError } from "../agents/dispatch";

type Phase = "idle" | "confirmed" | "sending" | "checking" | "unknown" | "missing" | "recovered";
type Receipt = { phase: Phase; key?: string };
const fallback = new Map<string, string>();

// Persist an identifier only. A receipt lookup never needs the goal, prompt or approval body.
function read(slot: string) {
  try {
    return localStorage.getItem(slot) ?? fallback.get(slot);
  } catch {
    return fallback.get(slot);
  }
}

function remember(slot: string, key: string) {
  fallback.set(slot, key);
  try { localStorage.setItem(slot, key); } catch { /* In-memory recovery for restricted WebViews. */ }
}

function clear(slot: string, key: string) {
  if (fallback.get(slot) === key) fallback.delete(slot);
  try {
    if (localStorage.getItem(slot) === key) localStorage.removeItem(slot);
  } catch { /* No persistent entry available. */ }
}

function identifier(taskId: string, draft: TaskSnapshot["draft"]) {
  return "confirm:" + taskId + ":r" + draft.revision + ":" + draft.plan_digest.slice(0, 16);
}

export function useDispatchReceipt(workspaceId: string, canvasId: string, taskId: string | null,
  snapshot: TaskSnapshot | undefined | null, onResult: (matched: boolean) => void) {
  const client = useWorkspaceStore(s => s.client);
  const connected = useWorkspaceStore(s => s.wsConnected);
  const slot = JSON.stringify(["mc:dispatch", workspaceId, canvasId, taskId]);
  const [receipt, setReceipt] = useState<Receipt>({phase: "idle"});
  const sequence = useRef(0);
  const active = useRef(false);
  const result = useRef(onResult);
  result.current = onResult;

  const check = useCallback(async () => {
    if (!client || !taskId || active.current) return;
    const key = read(slot);
    if (!key || !key.startsWith("confirm:" + taskId + ":r")) return;
    const { current } = scope();
    const token = ++sequence.current;
    active.current = true;
    setReceipt({phase: "checking", key});
    try {
      const record = await client.getTaskConfirmation(taskId, key);
      if (!current() || token !== sequence.current) return;
      if (record.task_id !== taskId || !record.plan_id || record.confirmation_key !== key ||
        typeof record.plan_digest !== "string" || !Number.isInteger(record.draft_revision) ||
        "confirm:" + taskId + ":r" + record.draft_revision + ":" + record.plan_digest.slice(0, 16) !== key) {
        setReceipt({phase: "unknown", key});
        return;
      }
      clear(slot, key);
      setReceipt({phase: "recovered", key});
      result.current(true);
    } catch (error) {
      if (!current() || token !== sequence.current) return;
      if (error instanceof ApiError && error.status === 404 && error.message.endsWith("Unknown confirmation")) {
        clear(slot, key);
        setReceipt({phase: "missing", key});
        result.current(false);
      } else setReceipt({phase: "unknown", key});
    } finally {
      if (token === sequence.current) active.current = false;
    }
  }, [client, slot, taskId]);

  useEffect(() => {
    setReceipt({phase: "idle"});
    void check();
    return () => { sequence.current++; active.current = false; };
  }, [check]);
  const previous = useRef(connected);
  useEffect(() => {
    if (connected && !previous.current) void check();
    previous.current = connected;
  }, [check, connected]);

  const draft = snapshot?.draft;
  const key = taskId && draft ? identifier(taskId, draft) : undefined;
  const locked = ["sending", "checking", "unknown"].includes(receipt.phase) ||
    (["recovered", "confirmed"].includes(receipt.phase) && receipt.key === key);

  async function confirm() {
    if (!client || !taskId || !draft || !key || locked || active.current) return;
    if (read(slot)) return check();
    const { current } = scope();
    const token = ++sequence.current;
    active.current = true;
    remember(slot, key);
    setReceipt({phase: "sending", key});
    try {
      await client.confirmTask(taskId, {
        confirmation_key: key, draft_revision: draft.revision, plan_digest: draft.plan_digest,
        expected_base_sha: draft.base_sha, expected_working_rev: draft.frozen_rev,
      });
      if (!current() || token !== sequence.current) return;
      clear(slot, key);
      setReceipt({phase: "confirmed", key});
      result.current(true);
    } catch (error) {
      if (!current() || token !== sequence.current) return;
      if (error instanceof ApiError && [400, 401, 403, 404, 409, 422].includes(error.status)) {
        clear(slot, key);
        setReceipt({phase: "idle"});
        reportError(error);
        result.current(false);
      } else {
        active.current = false;
        await check();
      }
    } finally {
      if (token === sequence.current) active.current = false;
    }
  }
  const phase = receipt.phase === "confirmed" || (receipt.phase === "missing" && key !== receipt.key) ?
    "idle" : receipt.phase;
  return { phase, locked, confirm, check };
}
