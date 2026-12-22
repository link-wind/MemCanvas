import type { Editor } from "@tiptap/react";
import { useCallback, useRef } from "react";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { pillContent } from "./editorPills";
import { useComposerMediaStore, type ComposerAttachmentItem } from "./useComposerMediaStore";

export const LARGE_PASTE_BYTES = 16 * 1024;
const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
const MAX_FILE_BYTES = 25 * 1024 * 1024;

export function useComposerUploads(sessionId: string, canvasId: string, zh: boolean) {
  const client = useWorkspaceStore((s) => s.client);
  const uploading = useComposerMediaStore(s => s.attachmentsBySession[sessionId]?.some(a => a.status === "uploading") ?? false);
  const rawPasteNext = useRef(false);

  const uploadFiles = useCallback(
    async (incoming: FileList | File[], pastedText?: string, editor?: Editor, retry?: ComposerAttachmentItem) => {
      const list = Array.from(incoming).filter((file) => file.size > 0);
      if (!list.length || !client?.uploadComposerAttachment) return;

      // Track the insertion edge through intervening typing, including before the original caret.
      let at = editor?.state.selection.from ?? 0;
      const track = ({ transaction }: { transaction: import("@tiptap/pm/state").Transaction }) => {
        at = transaction.mapping.map(at, -1);
      };
      editor?.on("transaction", track);
      try {
        await Promise.all(list.map(async file => {
          const isImage = file.type.startsWith("image/");
          const limit = isImage ? MAX_IMAGE_BYTES : MAX_FILE_BYTES;
          if (file.size > limit) {
            const mb = limit / (1024 * 1024);
            useWorkspaceStore
              .getState()
              .pushToast(
                zh
                  ? `「${file.name}」超过 ${mb} MB 上限`
                  : `“${file.name}” exceeds the ${mb} MB limit`,
                "error",
              );
            return;
          }
          const store = useComposerMediaStore.getState();
          const id = retry?.id ?? crypto.randomUUID();
          const pending: ComposerAttachmentItem = {
            id, name: file.name, kind: isImage ? "image" : "file", media_type: file.type,
            size_bytes: file.size, created_at: "", url: "", file, pastedText, status: "uploading",
          };
          if (retry) store.replaceAttachment(sessionId, id, pending);
          else store.addAttachment(sessionId, pending);
          try {
            const uploaded = await client.uploadComposerAttachment(canvasId, file);
            if (client !== useWorkspaceStore.getState().client) return;
            if (!useComposerMediaStore.getState().attachmentsBySession[sessionId]?.includes(pending)) {
              // The draft or this chip was dismissed before the server acknowledged the upload.
              void client.deleteComposerAttachment?.(canvasId, uploaded.id).catch(() => {});
              return;
            }
            const localPreviewUrl = uploaded.kind === "image" && typeof URL.createObjectURL === "function"
              ? URL.createObjectURL(file) : undefined;
            const item = { ...uploaded, localPreviewUrl, pastedText, status: "ready" as const };
            if (pastedText && editor && !editor.isDestroyed && !editor.view.composing &&
                !editor.view.dom.hasAttribute("data-composing")) {
              const node = editor.schema.nodeFromJSON(pillContent({ type: "pastedText", item, text: pastedText }));
              const { from, to } = editor.state.selection;
              editor.view.dispatch(editor.state.tr.replaceWith(at, from === at ? to : at, node));
              store.removeAttachment(sessionId, id);
            } else {
              store.replaceAttachment(sessionId, id, item);
            }
          } catch (err) {
            store.replaceAttachment(sessionId, id, { ...pending, status: "error", error: String(err) });
          }
        }));
      } finally {
        editor?.off("transaction", track);
      }
    },
    [client, canvasId, sessionId, zh],
  );

  const markRawPaste = useCallback(() => {
    rawPasteNext.current = true;
    window.setTimeout(() => {
      rawPasteNext.current = false;
    }, 300);
  }, []);

  const handlePaste = useCallback(
    (e: ClipboardEvent, editor: Editor, insert: (text: string) => void) => {
      const bypass = rawPasteNext.current;
      rawPasteNext.current = false;
      const items = Array.from(e.clipboardData?.items ?? []);
      const files = items
        .filter((item) => item.kind === "file")
        .map((item) => item.getAsFile())
        .filter((f): f is File => Boolean(f && f.size > 0));
      if (files.length) {
        e.preventDefault();
        const named = files.map((file, idx) =>
          file.name
            ? file
            : new File(
                [file],
                `screenshot-${Date.now()}${idx ? `-${idx}` : ""}.png`,
                { type: file.type || "image/png" },
              ),
        );
        void uploadFiles(named);
        return;
      }

      const text = e.clipboardData?.getData("text/plain") ?? "";
      if (!bypass && new Blob([text]).size > LARGE_PASTE_BYTES && client?.uploadComposerAttachment) {
        e.preventDefault();
        const lines = text.split("\n").length;
        const snippet = new File([text], `pasted-${lines}lines.txt`, { type: "text/plain" });
        void uploadFiles([snippet], text, editor);
      } else if (text) {
        e.preventDefault();
        insert(text);
      }
    },
    [client, uploadFiles],
  );

  const retry = (item: ComposerAttachmentItem) => {
    if (item.file) void uploadFiles([item.file], item.pastedText, undefined, item);
  };
  return { uploading, uploadFiles, retry, markRawPaste, handlePaste };
}
