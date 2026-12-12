import { useEffect, useMemo, useSyncExternalStore } from "react";

import { ApiError } from "../../api/client";
import type { NodeModel } from "../../api/types";
import {
  type NodeDraftFields,
  type NodeEditTarget,
  type NodeEditVersion,
  useCanvasStore,
} from "../../stores/useCanvasStore";

type DirtyFields = Partial<NodeDraftFields>;
type Draft = {
  base: NodeEditVersion | null;
  dirty: DirtyFields;
  state: "idle" | "saving" | "saved" | "conflict" | "error" | "invalid";
};

const emptyDraft: Draft = { base: null, dirty: {}, state: "idle" };
// Retain only unsaved sessions when the inspector unmounts or switches nodes.
const pendingDrafts = new Map<string, ReturnType<typeof createSession>>();
const noSubscription = () => () => {};
const readEmptyDraft = () => emptyDraft;

function createSession(key: string, target: NodeEditTarget) {
  let draft = emptyDraft;
  let timer: number | undefined;
  const listeners = new Set<() => void>();

  const publish = (next: Draft) => {
    draft = next;
    if (Object.keys(next.dirty).length) pendingDrafts.set(key, session);
    else pendingDrafts.delete(key);
    listeners.forEach((listener) => listener());
  };

  const flush = async (action?: "retry" | "reload") => {
    window.clearTimeout(timer);
    if (!draft.base || draft.state === "saving" || !Object.keys(draft.dirty).length) return;
    if (!action && (draft.state === "conflict" || draft.state === "error")) return;
    let base = draft.base;
    publish({ ...draft, state: "saving" });
    try {
      const { loadNodeForEdit, saveNodeFields } = useCanvasStore.getState();
      if (action) {
        base = await loadNodeForEdit(target);
        if (action === "reload") {
          publish(emptyDraft);
          return;
        }
      }
      while (Object.keys(draft.dirty).length) {
        const submitted = draft.dirty;
        const patch = { ...submitted };
        if (patch.title !== undefined) patch.title = patch.title.trim();
        if (patch.source_ref !== undefined) patch.source_ref = patch.source_ref?.trim() || null;
        if (patch.title === "") {
          publish({ base, dirty: draft.dirty, state: "invalid" });
          return;
        }
        base = await saveNodeFields(target, base, patch);
        const dirty = { ...draft.dirty };
        for (const field of Object.keys(dirty) as Array<keyof NodeDraftFields>) {
          if (dirty[field] === submitted[field] || dirty[field] === base.node[field]) delete dirty[field];
        }
        publish({ base, dirty, state: Object.keys(dirty).length ? "saving" : "saved" });
      }
    } catch (error) {
      publish({ base, dirty: draft.dirty, state: error instanceof ApiError && error.status === 409 ? "conflict" : "error" });
    }
  };

  const session = {
    read: () => draft,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    edit<K extends keyof NodeDraftFields>(field: K, value: NodeDraftFields[K], current: NodeEditVersion, immediate: boolean) {
      const base = Object.keys(draft.dirty).length ? draft.base ?? current : current;
      const dirty = { ...draft.dirty, [field]: value };
      if (draft.state !== "saving" && value === base.node[field]) delete dirty[field];
      const blocked = Object.keys(dirty).length > 0 && (draft.state === "conflict" || draft.state === "error");
      publish({ base, dirty, state: blocked || draft.state === "saving" ? draft.state : "idle" });
      if (blocked) return;
      window.clearTimeout(timer);
      if (immediate) void flush();
      else timer = window.setTimeout(() => void flush(), 500);
    },
    flush,
  };
  return session;
}

export function useNodeDraft(
  workspaceDir: string | null,
  canvasId: string | undefined,
  revision: number,
  node: NodeModel | null,
  readOnly = false
) {
  const nodeId = node?.id;
  const session = useMemo(() => {
    if (readOnly || !canvasId || !nodeId) return null;
    const key = JSON.stringify([workspaceDir, canvasId, nodeId]);
    return pendingDrafts.get(key) ?? createSession(key, { workspaceDir, canvasId, nodeId });
  }, [readOnly, workspaceDir, canvasId, nodeId]);
  const draft = useSyncExternalStore(session?.subscribe ?? noSubscription, session?.read ?? readEmptyDraft);
  useEffect(() => () => { void session?.flush(); }, [session]);

  if (readOnly) {
    return {
      fields: node,
      state: "idle" as const,
      edit<K extends keyof NodeDraftFields>(_field: K, _value: NodeDraftFields[K], _immediate = false) {},
      flush: () => {},
      retry: () => {},
      reload: () => {},
    };
  }

  return {
    fields: node ? { ...node, ...draft.dirty } : null,
    state: draft.state,
    edit<K extends keyof NodeDraftFields>(field: K, value: NodeDraftFields[K], immediate = false) {
      if (node && node.kind !== "capsule") session?.edit(field, value, { node, revision }, immediate);
    },
    flush: () => { void session?.flush(); },
    retry: () => { void session?.flush("retry"); },
    reload: () => { void session?.flush("reload"); },
  };
}
