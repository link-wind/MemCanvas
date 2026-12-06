import { useState } from "react";

import type { NodeKind, NodeProgress } from "../../api/types";
import { Button, Dialog, Input, Select, Textarea } from "../../components/ui";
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
  const [sourceRef, setSourceRef] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async () => {
    if (!title.trim()) return;
    setSubmitting(true);
    const created = await upsertNode({
      kind,
      progress,
      title: title.trim(),
      content: content.trim(),
      source_ref: sourceRef.trim() || null,
    });
    setSubmitting(false);
    if (created) {
      pushToast(`${t.addNodeBtn}: ${created.id}`, "success");
      setTitle("");
      setContent("");
      setSourceRef("");
      close();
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
      <div className="space-y-3 p-5">
        <div className="grid grid-cols-2 gap-2.5">
          <div className="space-y-1.5">
            <label htmlFor="quick-node-kind" className="block text-xs font-medium text-ink-primary">
              {locale === "zh" ? "节点角色" : "Role"}
            </label>
            <Select
              id="quick-node-kind"
              value={kind}
              onChange={(e) => setKind(e.target.value as NodeKind)}
            >
              <option value="module">{t.nodeKinds.module}</option>
              <option value="artifact">{t.nodeKinds.artifact}</option>
              <option value="reference">{t.nodeKinds.reference}</option>
              <option value="decision">{t.nodeKinds.decision}</option>
              <option value="evidence">{t.nodeKinds.evidence}</option>
            </Select>
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor="quick-node-progress"
              className="block text-xs font-medium text-ink-primary"
            >
              {locale === "zh" ? "构造进度" : "Progress"}
            </label>
            <Select
              id="quick-node-progress"
              value={progress}
              onChange={(e) => setProgress(e.target.value as NodeProgress)}
            >
              <option value="planned">{t.nodeProgress.planned}</option>
              <option value="building">{t.nodeProgress.building}</option>
              <option value="verified">{t.nodeProgress.verified}</option>
              <option value="blocked">{t.nodeProgress.blocked}</option>
            </Select>
          </div>
        </div>

        <div className="space-y-1.5">
          <label htmlFor="quick-node-title" className="block text-xs font-medium text-ink-primary">
            {t.fieldTitle}
          </label>
          <Input
            id="quick-node-title"
            autoFocus
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder={t.nodeTitlePlaceholder}
          />
        </div>

        <div className="space-y-1.5">
          <label htmlFor="quick-node-source" className="block text-xs font-medium text-ink-primary">
            {t.fieldSourceRef}
          </label>
          <Input
            id="quick-node-source"
            value={sourceRef}
            onChange={(e) => setSourceRef(e.target.value)}
            placeholder={t.sourceRefPlaceholder}
            className="font-mono"
          />
        </div>

        <div className="space-y-1.5">
          <label htmlFor="quick-node-content" className="block text-xs font-medium text-ink-primary">
            {t.fieldContent}
          </label>
          <Textarea
            id="quick-node-content"
            rows={4}
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder={t.nodeContentPlaceholder}
          />
        </div>
      </div>
    </Dialog>
  );
}
