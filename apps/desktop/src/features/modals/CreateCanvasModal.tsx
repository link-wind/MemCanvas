import { useState } from "react";

import { Button, Dialog, Input, Textarea } from "../../components/ui";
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

  const handleSubmit = async () => {
    if (!title.trim()) return;
    setSubmitting(true);
    try {
      const created = await createCanvas(title.trim(), description.trim());
      if (created) {
        await selectCanvas(created.id);
        pushToast(`${t.newCanvas}: ${created.title}`, "success");
      }
      setTitle("");
      setDescription("");
      close();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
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
        <div className="space-y-1.5">
          <label htmlFor="new-canvas-title" className="block text-xs font-medium text-ink-primary">
            {t.canvasTitleLabel}
          </label>
          <Input
            id="new-canvas-title"
            autoFocus
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && title.trim()) void handleSubmit();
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
