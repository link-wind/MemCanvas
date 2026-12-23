import { ImageAnnotator } from "./ImageAnnotator";
import type { useComposerUploads } from "./useComposerUploads";
import { FileText, Paperclip, Sparkles, X } from "lucide-react";
import { createPortal } from "react-dom";
import { Button } from "../../../components/ui";
import { useAgentThreadsStore } from "../../../stores/useAgentThreadsStore";
import { useCanvasStore } from "../../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { memoryKind } from "../../memory/MemoryActions";
import type { DiffNote } from "../diffNotes";
import {
  ready, EMPTY_ATTACHMENTS,
  EMPTY_MEMORY_REFS,
  useComposerMediaStore,
  type ComposerAttachmentItem,
} from "./useComposerMediaStore";

function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

export interface ComposerPillBarProps {
  sessionId: string;
  editing?: boolean;
  canvasId: string;
  prompt: string;
  notes: DiffNote[];
  zh: boolean;
  uploads: ReturnType<typeof useComposerUploads>;
  preview: ComposerAttachmentItem | null;
  setPreview: (item: ComposerAttachmentItem | null) => void;
  onStartPlanWithRefs?: (ids: string[], goal: string) => void;
}

export function ComposerPillBar({
  sessionId, editing,
  canvasId,
  prompt,
  notes,
  zh,
  uploads,
  preview,
  setPreview,
  onStartPlanWithRefs,
}: ComposerPillBarProps) {
  const client = useWorkspaceStore((s) => s.client);
  const attachments = useComposerMediaStore(
    (s) => s.attachmentsBySession[sessionId] ?? EMPTY_ATTACHMENTS,
  );
  const memoryRefs = useComposerMediaStore(
    (s) => s.memoryRefsBySession[sessionId] ?? EMPTY_MEMORY_REFS,
  );
  const detail = useCanvasStore((s) => (s.detail?.canvas.id === canvasId ? s.detail : undefined));


  // Also detect any legacy inline @[Title](canvas@HEAD:id) tokens already inside draft text.
  const inlineRefs =
    detail && prompt.includes("@HEAD:")
      ? detail.nodes.flatMap((node) => {
          if (node.status !== "active") return [];
          const token = `@[${node.title}](${detail.canvas.id}@HEAD:${node.id})`;
          if (!prompt.includes(token)) return [];
          if (memoryRefs.some((r) => r.nodeId === node.id)) return [];
          return [{ node, token }];
        })
      : [];

  const totalMemoryIds = [
    ...memoryRefs.map((r) => r.nodeId),
    ...inlineRefs.map((r) => r.node.id),
  ];

  let number = 0;
  const chips = attachments.filter(item => !item.pastedText || !ready(item));
  if (!preview && !chips.length && !(memoryRefs.length && onStartPlanWithRefs) && !inlineRefs.length && !notes.length) {
    return null;
  }

  function removeAttachment(item: ComposerAttachmentItem) {
    useComposerMediaStore.getState().removeAttachment(sessionId, item.id);
    if (preview?.id === item.id) setPreview(null);
    if (!editing && ready(item)) void client?.deleteComposerAttachment?.(canvasId, item.id).catch(() => {});
  }

  function startPlanFromRefs() {
    if (!onStartPlanWithRefs || !totalMemoryIds.length) return;
    const goal = inlineRefs.reduce((txt, r) => txt.replaceAll(r.token, ""), prompt).trim();
    useComposerMediaStore.getState().clearMemoryRefs(sessionId);
    onStartPlanWithRefs(totalMemoryIds, goal);
  }

  return (
    <>
      <div className="mc-pill-bar" data-slot="composer-pill-bar">
        {chips.map((item) => {
          const isImage = ready(item) && item.kind === "image";
          const imgSrc =
            item.localPreviewUrl ||
            (isImage && client?.composerAttachmentUrl
              ? client.composerAttachmentUrl(canvasId, item.id)
              : undefined);
          return (
            <div
              key={item.id}
              className={"mc-att-chip" + (isImage ? " is-image" : "")}
              data-status={item.status ?? "ready"}
              data-attachment={item.id}
            >
              <button
                type="button"
                className="mc-att-open"
                disabled={!ready(item)}
                title={item.error || item.name}
                onClick={() => setPreview(item)}
              >
                {isImage ? (
                  <span className="relative shrink-0">
                    <img src={imgSrc ?? item.url} alt={item.name} className="mc-att-thumb" />
                    <b className="mc-att-number">#{++number}</b>
                  </span>
                ) : item.kind === "text" ? (
                  <FileText size={13} />
                ) : (
                  <Paperclip size={13} />
                )}
                <span className="mc-att-meta">
                  <strong className="truncate">{item.name}</strong>
                  <small>
                    {item.status === "uploading" ? <progress aria-label={zh ? "上传中" : "Uploading"} max={1} value={item.progress} />
                      : item.status === "error" ? (zh ? "上传失败" : "Upload failed") : item.line_count
                      ? `${item.line_count}${zh ? " 行" : "L"} · ${formatBytes(item.size_bytes)}`
                      : formatBytes(item.size_bytes)}
                  </small>
                </span>
              </button>
              {item.status === "error" && <button type="button" className="shrink-0 text-accent-link"
                title={item.error} onClick={() => uploads.retry(item)}>{zh ? "重试" : "Retry"}</button>}
              <button
                type="button"
                className="mc-att-remove"
                aria-label={(zh ? "移除附件 " : "Remove attachment ") + item.name}
                onClick={() => removeAttachment(item)}
              >
                <X size={12} />
              </button>
            </div>
          );
        })}

        {inlineRefs.map(({ node, token }) => (
          <div key={node.id} className="mc-ref-chip" data-memory-ref={node.id}>
            <button
              type="button"
              className="mc-att-open"
              title={node.title}
              onClick={() =>
                detail && useWorkspaceStore.getState().focusCanvasNode(node.id, detail.canvas.id)
              }
            >
              <Sparkles size={12} />
              <span className="truncate">
                {memoryKind(node.kind, zh)} · {node.title}
              </span>
            </button>
            <button
              type="button"
              className="mc-att-remove"
              aria-label={(zh ? "移除引用 " : "Remove reference ") + node.title}
              onClick={() =>
                useAgentThreadsStore.getState().setDraft(sessionId, prompt.replaceAll(token, ""))
              }
            >
              <X size={12} />
            </button>
          </div>
        ))}

        {notes.map((n) => (
          <button
            type="button"
            key={n.id}
            title={n.comment}
            className="mc-ref-chip mc-note-chip"
            onClick={() =>
              useAgentThreadsStore
                .getState()
                .editNotes(sessionId, (prev) => prev.filter((v) => v.id !== n.id))
            }
          >
            {n.path}:{n.line} ×
          </button>
        ))}

        {!!totalMemoryIds.length && onStartPlanWithRefs && (
          <Button size="xs" onClick={startPlanFromRefs}>
            {zh ? "带引用起草分工" : "Plan with references"}
          </Button>
        )}
      </div>

      {preview && createPortal(
        <div
          className="mc-att-preview-backdrop"
          role="dialog"
          aria-label={preview.name}
          onClick={() => setPreview(null)}
        >
          <div className="mc-att-preview-card mc-glass-popover" onClick={(e) => e.stopPropagation()}>
            <header className="flex items-center justify-between gap-2 pb-2">
              <strong className="truncate text-xs">{preview.name} · {formatBytes(preview.size_bytes)}{preview.line_count ? " · " + preview.line_count + (zh ? " 行" : " lines") : ""}</strong>
              <button
                type="button"
                className="chat-secondary"
                aria-label={zh ? "关闭预览" : "Close preview"}
                onClick={() => setPreview(null)}
              >
                <X size={14} />
              </button>
            </header>
            {preview.kind === "image" ? (
              <ImageAnnotator item={preview} canvasId={canvasId} zh={zh}
                save={file => { void uploads.uploadFiles([file]); setPreview(null); }} />
            ) : (
              <pre className="mc-att-preview-text">
                {preview.pastedText || preview.preview_text || `${preview.media_type} · ${formatBytes(preview.size_bytes)}`}
              </pre>
            )}
          </div>
        </div>, document.body
      )}
    </>
  );
}
