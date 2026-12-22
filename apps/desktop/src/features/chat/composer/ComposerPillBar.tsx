import { FileText, Paperclip, Sparkles, X } from "lucide-react";
import { useState } from "react";
import { Button } from "../../../components/ui";
import { useAgentThreadsStore } from "../../../stores/useAgentThreadsStore";
import { useCanvasStore } from "../../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { memoryKind } from "../../memory/MemoryActions";
import type { DiffNote } from "../diffNotes";
import {
  EMPTY_ATTACHMENTS,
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
  canvasId: string;
  prompt: string;
  notes: DiffNote[];
  zh: boolean;
  uploading: boolean;
  onStartPlanWithRefs?: (ids: string[], goal: string) => void;
}

export function ComposerPillBar({
  sessionId,
  canvasId,
  prompt,
  notes,
  zh,
  uploading,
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
  const [preview, setPreview] = useState<ComposerAttachmentItem | null>(null);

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

  if (!attachments.length && !memoryRefs.length && !inlineRefs.length && !notes.length && !uploading) {
    return null;
  }

  function removeAttachment(item: ComposerAttachmentItem) {
    useComposerMediaStore.getState().removeAttachment(sessionId, item.id);
    if (preview?.id === item.id) setPreview(null);
    void client?.deleteComposerAttachment?.(canvasId, item.id).catch(() => {});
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
        {attachments.map((item) => {
          const isImage = item.kind === "image";
          const imgSrc =
            item.localPreviewUrl ||
            (isImage && client?.composerAttachmentUrl
              ? client.composerAttachmentUrl(canvasId, item.id)
              : undefined);
          return (
            <div
              key={item.id}
              className={"mc-att-chip" + (isImage ? " is-image" : "")}
              data-attachment={item.id}
            >
              <button
                type="button"
                className="mc-att-open"
                title={item.name}
                onClick={() => setPreview(item)}
              >
                {isImage && imgSrc ? (
                  <img src={imgSrc} alt={item.name} className="mc-att-thumb" />
                ) : item.kind === "text" ? (
                  <FileText size={13} />
                ) : (
                  <Paperclip size={13} />
                )}
                <span className="mc-att-meta">
                  <strong className="truncate">{item.name}</strong>
                  <small>
                    {item.line_count
                      ? `${item.line_count}${zh ? " 行" : "L"} · ${formatBytes(item.size_bytes)}`
                      : formatBytes(item.size_bytes)}
                  </small>
                </span>
              </button>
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

        {memoryRefs.map((ref) => {
          const kindLabel = ref.kind ? memoryKind(ref.kind, zh) : zh ? "记忆" : "Memory";
          return (
            <div key={ref.nodeId} className="mc-ref-chip" data-memory-ref={ref.nodeId}>
              <button
                type="button"
                className="mc-att-open"
                title={ref.title}
                onClick={() => useWorkspaceStore.getState().focusCanvasNode(ref.nodeId, ref.canvasId)}
              >
                <Sparkles size={12} />
                <span className="truncate">
                  {kindLabel} · {ref.title}
                </span>
              </button>
              <button
                type="button"
                className="mc-att-remove"
                aria-label={(zh ? "移除引用 " : "Remove reference ") + ref.title}
                onClick={() => useComposerMediaStore.getState().removeMemoryRef(sessionId, ref.nodeId)}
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

        {uploading && (
          <span className="mc-att-uploading" role="status">
            {zh ? "正在添加附件…" : "Attaching…"}
          </span>
        )}

        {!!totalMemoryIds.length && onStartPlanWithRefs && (
          <Button size="xs" onClick={startPlanFromRefs}>
            {zh ? "带引用起草分工" : "Plan with references"}
          </Button>
        )}
      </div>

      {preview && (
        <div
          className="mc-att-preview-backdrop"
          role="dialog"
          aria-label={preview.name}
          onClick={() => setPreview(null)}
        >
          <div className="mc-att-preview-card mc-glass-popover" onClick={(e) => e.stopPropagation()}>
            <header className="flex items-center justify-between gap-2 pb-2">
              <strong className="truncate text-xs">{preview.name}</strong>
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
              <img
                src={
                  preview.localPreviewUrl ||
                  client?.composerAttachmentUrl?.(canvasId, preview.id) ||
                  ""
                }
                alt={preview.name}
                className="max-h-[60vh] max-w-full rounded-md object-contain"
              />
            ) : (
              <pre className="mc-att-preview-text">
                {preview.preview_text || `${preview.media_type} · ${formatBytes(preview.size_bytes)}`}
              </pre>
            )}
          </div>
        </div>
      )}
    </>
  );
}
