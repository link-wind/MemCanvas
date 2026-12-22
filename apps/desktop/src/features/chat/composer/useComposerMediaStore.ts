import { create } from "zustand";
import type { ComposerAttachment, NodeKind } from "../../../api/types";
import { withNotes, type DiffNote } from "../diffNotes";

export interface ComposerAttachmentItem extends ComposerAttachment {
  localPreviewUrl?: string;
}

export interface ComposerMemoryRef {
  canvasId: string;
  nodeId: string;
  title: string;
  kind?: NodeKind;
}

interface ComposerMediaState {
  attachmentsBySession: Record<string, ComposerAttachmentItem[]>;
  memoryRefsBySession: Record<string, ComposerMemoryRef[]>;
  historyBySession: Record<string, string[]>;
  addAttachment: (sessionId: string, item: ComposerAttachmentItem) => void;
  removeAttachment: (sessionId: string, attachmentId: string) => void;
  clearAttachments: (sessionId: string) => void;
  addMemoryRef: (sessionId: string, ref: ComposerMemoryRef) => void;
  removeMemoryRef: (sessionId: string, nodeId: string) => void;
  clearMemoryRefs: (sessionId: string) => void;
  pushHistory: (sessionId: string, prompt: string) => void;
  clearSession: (sessionId: string) => void;
  resetAll: () => void;
}

export const EMPTY_ATTACHMENTS: ComposerAttachmentItem[] = [];
export const EMPTY_MEMORY_REFS: ComposerMemoryRef[] = [];
export const EMPTY_HISTORY: string[] = [];

const MAX_HISTORY = 50;

function revokeIfBlob(url?: string) {
  if (url && url.startsWith("blob:")) {
    try {
      URL.revokeObjectURL(url);
    } catch {
      /* Ignore revoke failures in non-browser test envs. */
    }
  }
}

export function formatMemoryToken(ref: ComposerMemoryRef): string {
  return `@[${ref.title}](${ref.canvasId}@HEAD:${ref.nodeId})`;
}

export function serializeOutgoingPrompt(
  prompt: string,
  notes: DiffNote[],
  memoryRefs: ComposerMemoryRef[],
): string {
  let base = prompt;
  if (memoryRefs.length) {
    const missing = memoryRefs.map(formatMemoryToken).filter((tok) => !base.includes(tok));
    if (missing.length) {
      base = base.trim() ? `${base.trimEnd()} ${missing.join(" ")}` : missing.join(" ");
    }
  }
  return withNotes(base, notes);
}

export const useComposerMediaStore = create<ComposerMediaState>((set) => ({
  attachmentsBySession: {},
  memoryRefsBySession: {},
  historyBySession: {},

  addAttachment(sessionId, item) {
    set((state) => {
      const prev = state.attachmentsBySession[sessionId] ?? EMPTY_ATTACHMENTS;
      if (prev.some((existing) => existing.id === item.id)) return state;
      return {
        attachmentsBySession: {
          ...state.attachmentsBySession,
          [sessionId]: [...prev, item],
        },
      };
    });
  },

  removeAttachment(sessionId, attachmentId) {
    set((state) => {
      const prev = state.attachmentsBySession[sessionId];
      if (!prev) return state;
      const target = prev.find((item) => item.id === attachmentId);
      revokeIfBlob(target?.localPreviewUrl);
      const next = prev.filter((item) => item.id !== attachmentId);
      const map = { ...state.attachmentsBySession };
      if (next.length) map[sessionId] = next;
      else delete map[sessionId];
      return { attachmentsBySession: map };
    });
  },

  clearAttachments(sessionId) {
    set((state) => {
      const prev = state.attachmentsBySession[sessionId];
      if (!prev?.length) return state;
      for (const item of prev) revokeIfBlob(item.localPreviewUrl);
      const map = { ...state.attachmentsBySession };
      delete map[sessionId];
      return { attachmentsBySession: map };
    });
  },

  addMemoryRef(sessionId, ref) {
    set((state) => {
      const prev = state.memoryRefsBySession[sessionId] ?? EMPTY_MEMORY_REFS;
      if (prev.some((existing) => existing.nodeId === ref.nodeId && existing.canvasId === ref.canvasId)) {
        return state;
      }
      return {
        memoryRefsBySession: {
          ...state.memoryRefsBySession,
          [sessionId]: [...prev, ref],
        },
      };
    });
  },

  removeMemoryRef(sessionId, nodeId) {
    set((state) => {
      const prev = state.memoryRefsBySession[sessionId];
      if (!prev) return state;
      const next = prev.filter((item) => item.nodeId !== nodeId);
      const map = { ...state.memoryRefsBySession };
      if (next.length) map[sessionId] = next;
      else delete map[sessionId];
      return { memoryRefsBySession: map };
    });
  },

  clearMemoryRefs(sessionId) {
    set((state) => {
      if (!state.memoryRefsBySession[sessionId]?.length) return state;
      const map = { ...state.memoryRefsBySession };
      delete map[sessionId];
      return { memoryRefsBySession: map };
    });
  },

  pushHistory(sessionId, prompt) {
    const clean = prompt.trim();
    if (!clean) return;
    set((state) => {
      const prev = state.historyBySession[sessionId] ?? EMPTY_HISTORY;
      if (prev[prev.length - 1] === clean) return state;
      const next = [...prev, clean].slice(-MAX_HISTORY);
      return {
        historyBySession: {
          ...state.historyBySession,
          [sessionId]: next,
        },
      };
    });
  },

  clearSession(sessionId) {
    set((state) => {
      const prev = state.attachmentsBySession[sessionId];
      if (prev) for (const item of prev) revokeIfBlob(item.localPreviewUrl);
      const attachmentsBySession = { ...state.attachmentsBySession };
      const memoryRefsBySession = { ...state.memoryRefsBySession };
      delete attachmentsBySession[sessionId];
      delete memoryRefsBySession[sessionId];
      return { attachmentsBySession, memoryRefsBySession };
    });
  },

  resetAll() {
    set((state) => {
      for (const items of Object.values(state.attachmentsBySession)) {
        for (const item of items) revokeIfBlob(item.localPreviewUrl);
      }
      return { attachmentsBySession: {}, memoryRefsBySession: {}, historyBySession: {} };
    });
  },
}));
