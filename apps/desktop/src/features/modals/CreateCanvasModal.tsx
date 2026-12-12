import { useEffect, useState } from "react";

import { Button, Dialog, Input, isImeComposing, Textarea } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

export function CreateCanvasModal() {
  const open = useModalStore((s) => s.createCanvasModalOpen);
  const close = useModalStore((s) => s.closeCreateCanvasModal);

  const locale = useWorkspaceStore((s) => s.locale);
  const createCanvas = useWorkspaceStore((s) => s.createCanvas);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);

  const t = TRANSLATIONS[locale];
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) setError(null);
  }, [open]);

  const handleSubmit = async () => {
    if (!title.trim() || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const created = await createCanvas(title.trim(), description.trim());
      if (!created) {
        setError(
          locale === "zh"
            ? "创建画布失败，请检查引擎连接后重试。"
            : "Failed to create canvas. Check engine connection and retry."
        );
        return;
      }
      await selectCanvas(created.id);
      pushToast(`${t.newCanvas}: ${created.title}`, "success");
      setTitle("");
      setDescription("");
      close();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog
      open={open}
      onClose={close}
      title={t.createCanvasTitle}
      description={t.createCanvasDesc}
      size="sm"
      footer={
        <>
          <Button variant="secondary" size="md" onClick={close} disabled={submitting}>
            {t.cancel}
          </Button>
          <Button
            variant="primary"
            size="md"
            disabled={submitting || !title.trim()}
            onClick={() => void handleSubmit()}
          >
            {t.confirm}
          </Button>
        </>
      }
    >
      <div className="space-y-3.5 p-5">
        {error && (
          <p
            role="alert"
            className="m-0 rounded-sm border border-danger-border bg-danger-bg px-3 py-2 text-xs text-danger-ink"
          >
            {error}
          </p>
        )}
        <div className="space-y-1.5">
          <label htmlFor="new-canvas-title" className="block text-xs font-medium text-ink-primary">
            {t.canvasTitleLabel}
          </label>
          <Input
            id="new-canvas-title"
            autoFocus
            value={title}
            onChange={(e) => {
              setTitle(e.target.value);
              if (error) setError(null);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !isImeComposing(e) && !submitting && title.trim()) {
                e.preventDefault();
                void handleSubmit();
              }
            }}
          />
        </div>
        <div className="space-y-1.5">
          <label htmlFor="new-canvas-desc" className="block text-xs font-medium text-ink-primary">
            {t.canvasDescLabel}
          </label>
          <Textarea
            id="new-canvas-desc"
            rows={3}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>
      </div>
    </Dialog>
  );
}
