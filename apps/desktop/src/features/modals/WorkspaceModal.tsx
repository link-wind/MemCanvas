import { useEffect, useState } from "react";

import { Button, Dialog, Input } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

export function WorkspaceModal() {
  const open = useModalStore((s) => s.workspaceModalOpen);
  const close = useModalStore((s) => s.closeWorkspaceModal);

  const locale = useWorkspaceStore((s) => s.locale);
  const workspace = useWorkspaceStore((s) => s.workspace);
  const openWorkspaceDir = useWorkspaceStore((s) => s.openWorkspaceDir);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);

  const t = TRANSLATIONS[locale];
  const [path, setPath] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (open) {
      setPath(workspace?.workspace_dir ?? "");
    }
  }, [open, workspace]);

  const handleSubmit = async () => {
    if (!path.trim()) return;
    setSubmitting(true);
    try {
      const canvases = await openWorkspaceDir(path.trim());
      await selectCanvas(canvases[0]?.id ?? null);
      pushToast(path.trim(), "success");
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
      title={t.workspaceModalTitle}
      description={t.workspaceModalDesc}
      size="sm"
      footer={
        <>
          <Button variant="secondary" size="md" onClick={close} disabled={submitting}>
            {t.cancel}
          </Button>
          <Button
            variant="primary"
            size="md"
            disabled={submitting || !path.trim()}
            onClick={() => void handleSubmit()}
          >
            {t.confirm}
          </Button>
        </>
      }
    >
      <div className="p-5">
        <label htmlFor="workspace-dir-input" className="sr-only">
          {t.workspaceModalTitle}
        </label>
        <Input
          id="workspace-dir-input"
          autoFocus
          value={path}
          onChange={(e) => setPath(e.target.value)}
          className="font-mono"
          onKeyDown={(e) => {
            if (e.key === "Enter" && path.trim()) void handleSubmit();
          }}
        />
      </div>
    </Dialog>
  );
}
