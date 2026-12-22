import type { JSONContent } from "@tiptap/react";
import type { ReplyTarget, ComposerAttachmentItem, ComposerMemoryRef } from "./useComposerMediaStore";

export interface Draft {
  text: string;
  docJson?: JSONContent;
  attachments?: ComposerAttachmentItem[];
  memoryRefs?: ComposerMemoryRef[];
  replyTarget?: ReplyTarget;
  caret?: number;
}

export function draftSlot(workspace: string, project: string | undefined, session: string) {
  return JSON.stringify(["mc:prompt:v1", workspace, project, session]);
}

export function readDraft(key: string): Draft | undefined {
  try {
    const value = JSON.parse(localStorage.getItem(key) ?? "null");
    if (typeof value?.text !== "string" || !Array.isArray(value.attachments) ||
        !Array.isArray(value.memoryRefs) || value.docJson?.type !== "doc") return;
    const reply = value.replyTarget;
    if (reply && [reply.messageId, reply.author, reply.text].some(v => typeof v !== "string")) return;
    for (const item of value.attachments) {
      if (typeof item?.id !== "string" || typeof item.name !== "string") return;
    }
    for (const ref of value.memoryRefs) {
      if (typeof ref?.nodeId !== "string" || typeof ref.title !== "string") return;
    }
    for (const paragraph of value.docJson.content) {
      if (paragraph.type !== "paragraph") return;
      for (const node of paragraph.content ?? []) {
        if (node.type === "text" || node.type === "hardBreak") continue;
        const pill = node.attrs?.pill;
        if (!pill || pill.type !== node.type) return;
        if (pill.type === "pastedText") {
          if (typeof pill.text !== "string") return;
          const item = value.attachments.find((entry: ComposerAttachmentItem) => entry.id === pill.item.id);
          if (!item) return;
          pill.item = item;
          item.pastedText = pill.text;
        }
      }
    }
    return value;
  } catch {
    return;
  }
}

export function draftWriter(key: string, status: (failed: boolean) => void) {
  let timer: number | undefined;
  let pending: Draft | undefined;
  function flush() {
    clearTimeout(timer);
    if (!pending) return;
    try {
      if (!pending.replyTarget && !pending.text && !pending.attachments?.length && !pending.memoryRefs?.length) {
        localStorage.removeItem(key);
      } else {
        localStorage.setItem(key, JSON.stringify(pending, (k, v) => k === "localPreviewUrl" || k === "pastedText" ? undefined : v));
      }
      pending = undefined;
      status(false);
    } catch {
      status(true);
    }
  }
  return {
    flush,
    schedule(draft: Draft) {
      pending = draft;
      clearTimeout(timer);
      timer = window.setTimeout(flush, 200);
    },
  };
}
