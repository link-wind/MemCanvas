import { useState } from "react";

import type { NodeKind, NodeProgress } from "../../api/types";
import {
  Button,
  Dialog,
  Input,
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

  const handleSubmit = async () => {
    if (!title.trim()) return;
    setSubmitting(true);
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
      setTitle("");
      setContent("");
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
      <div className="space-y-3.5 p-5">
        <div className="flex items-center gap-2">
          <SelectMenu
            ariaLabel="Node role"
            value={kind}
            onSelect={setKind}
            options={[
              { value: "module", label: t.nodeKinds.module },
              { value: "artifact", label: t.nodeKinds.artifact },
              { value: "reference", label: t.nodeKinds.reference },
              { value: "decision", label: t.nodeKinds.decision },
              { value: "evidence", label: t.nodeKinds.evidence },
              { value: "claim", label: t.nodeKinds.claim },
              { value: "question", label: t.nodeKinds.question },
            ]}
          />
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
          onChange={(e) => setTitle(e.target.value)}
          placeholder={t.nodeTitlePlaceholder}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && title.trim()) {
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
