import { create } from "zustand";
import type { EditorState } from "@tiptap/pm/state";
import type { QueuedTurnItem } from "../../../api/types";
import type { Draft } from "./draftPersistence";

interface DraftTools {
  stash: Record<string, Draft | undefined>;
  edits: Record<string, QueuedTurnItem | undefined>;
  recovered: Record<string, { before: string; after: string } | undefined>;
}
export const useDraftTools = create<DraftTools>(() => ({ stash: {}, edits: {}, recovered: {} }));
export const lastTypedAt = new Map<string, number>();
export const cachedEditors = new Map<string, EditorState>();
export function rememberEditor(key: string, state: EditorState) {
  cachedEditors.delete(key);
  cachedEditors.set(key, state);
  if (cachedEditors.size > 16) cachedEditors.delete(cachedEditors.keys().next().value!);
}

export function resetDraftTools() {
  cachedEditors.clear();
  lastTypedAt.clear();
  useDraftTools.setState(useDraftTools.getInitialState());
}

export function editSlot(item: QueuedTurnItem) {
  return JSON.stringify(["queue", item.session_id, item.id]);
}
