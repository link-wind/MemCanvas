import { useCallback, useRef, useState, type ClipboardEvent, type DragEvent } from "react";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { reportError } from "../../agents/dispatch";
import { useComposerMediaStore } from "./useComposerMediaStore";

export const LARGE_PASTE_BYTES = 16 * 1024;
const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
const MAX_FILE_BYTES = 25 * 1024 * 1024;

export function useComposerUploads(sessionId: string, canvasId: string, zh: boolean) {
  const client = useWorkspaceStore((s) => s.client);
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const dragDepth = useRef(0);
  const rawPasteNext = useRef(false);

  const uploadFiles = useCallback(
    async (incoming: FileList | File[]) => {
      const list = Array.from(incoming).filter((file) => file.size > 0);
      if (!list.length || !client?.uploadComposerAttachment) return;
      setUploading(true);
      try {
        for (const file of list) {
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
            continue;
          }
          const uploaded = await client.uploadComposerAttachment(canvasId, file);
          const localPreviewUrl =
            uploaded.kind === "image" && typeof URL.createObjectURL === "function"
              ? URL.createObjectURL(file)
              : undefined;
          useComposerMediaStore
            .getState()
            .addAttachment(sessionId, { ...uploaded, localPreviewUrl });
        }
      } catch (err) {
        reportError(err);
      } finally {
        setUploading(false);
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
    (e: ClipboardEvent<HTMLTextAreaElement>) => {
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
      if (bypass) return;
      const text = e.clipboardData?.getData("text/plain") ?? "";
      if (new Blob([text]).size > LARGE_PASTE_BYTES && client?.uploadComposerAttachment) {
        e.preventDefault();
        const lines = text.split("\n").length;
        const snippet = new File([text], `pasted-${lines}lines.txt`, { type: "text/plain" });
        void uploadFiles([snippet]);
      }
    },
    [client, uploadFiles],
  );

  const handleDragEnter = useCallback((e: DragEvent) => {
    if (!Array.from(e.dataTransfer?.types ?? []).includes("Files")) return;
    e.preventDefault();
    dragDepth.current += 1;
    setDragging(true);
  }, []);

  const handleDragOver = useCallback((e: DragEvent) => {
    if (!Array.from(e.dataTransfer?.types ?? []).includes("Files")) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
  }, []);

  const handleDragLeave = useCallback((e: DragEvent) => {
    if (!Array.from(e.dataTransfer?.types ?? []).includes("Files")) return;
    e.preventDefault();
    dragDepth.current = Math.max(0, dragDepth.current - 1);
    if (dragDepth.current === 0) setDragging(false);
  }, []);

  const handleDrop = useCallback(
    (e: DragEvent) => {
      dragDepth.current = 0;
      setDragging(false);
      const files = e.dataTransfer?.files;
      if (!files?.length) return;
      e.preventDefault();
      void uploadFiles(files);
    },
    [uploadFiles],
  );

  return {
    uploading,
    dragging,
    uploadFiles,
    markRawPaste,
    handlePaste,
    handleDragEnter,
    handleDragOver,
    handleDragLeave,
    handleDrop,
  };
}
