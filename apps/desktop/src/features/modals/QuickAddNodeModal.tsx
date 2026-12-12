import { useEffect, useState } from "react";

import { NodeKindPicker } from "../../components/NodeKindPicker";
import type { NodeKind, NodeProgress } from "../../api/types";
import {
  Button,
  Dialog,
  Input,
  isImeComposing,
  SelectMenu,
  Textarea,
} from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

export function QuickAddNodeModal() {
  const open = useModalStore((s) => s.quickAddNodeModalOpen);
  const close = useModalStore((s) => s.closeQuickAddNodeModal);

  const locale = useWorkspaceStore((s) => s.locale);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const upsertNode = useCanvasStore((s) => s.upsertNode);

  const t = TRANSLATIONS[locale];
  const [kind, setKind] = useState<NodeKind>("module");
  const [progress, setProgress] = useState<NodeProgress>("planned");
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) setError(null);
  }, [open]);

  const handleSubmit = async () => {
    if (!title.trim() || submitting) return;
    setSubmitting(true);
    setError(null);
    const created = await upsertNode({
      kind,
      progress,
      title: title.trim(),
      content: content.trim(),
      source_ref: null,
    });
    setSubmitting(false);
    if (created) {
      pushToast(created.title, "success");
      setKind("module");
      setTitle("");
      setContent("");
      close();
    } else {
      setError(
        locale === "zh"
          ? "添加节点失败（画布可能处于只读或版本冲突），你的输入已保留，请重试。"
          : "Failed to add node. Your input is preserved — please retry."
      );
    }
  };

  return (
    <Dialog
      open={open}
      onClose={close}
      title={t.addSemanticNode}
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
            {t.addNodeBtn}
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
        <NodeKindPicker locale={locale} kind={kind} onChange={setKind} />
        <div>
          <SelectMenu
            ariaLabel="Progress"
            value={progress}
            onSelect={setProgress}
            align="end"
            options={[
              { value: "planned", label: t.nodeProgress.planned },
              { value: "building", label: t.nodeProgress.building },
              { value: "verified", label: t.nodeProgress.verified },
              { value: "blocked", label: t.nodeProgress.blocked },
            ]}
          />
        </div>

        <Input
          id="quick-node-title"
          autoFocus
          value={title}
          onChange={(e) => {
            setTitle(e.target.value);
            if (error) setError(null);
          }}
          placeholder={t.nodeTitlePlaceholder}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !isImeComposing(e) && !submitting && title.trim()) {
              e.preventDefault();
              void handleSubmit();
            }
          }}
        />

        <Textarea
          id="quick-node-content"
          rows={3}
          value={content}
          onChange={(e) => setContent(e.target.value)}
          placeholder={t.nodeContentPlaceholder}
        />
      </div>
    </Dialog>
  );
}
