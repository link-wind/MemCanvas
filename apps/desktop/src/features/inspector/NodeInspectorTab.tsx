import { AlertTriangle, Copy, ExternalLink, Layers, Maximize2, Plus, Zap } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import type { EdgeRelation, NodeKind } from "../../api/types";
import { Badge, type BadgeTone, Button, cn, EmptyState, Input } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

const EDITABLE_KINDS: NodeKind[] = ["evidence", "claim", "decision", "question"];

const EDGE_TONE: Record<EdgeRelation, BadgeTone> = {
  contradicts: "danger",
  qualifies: "warning",
  supersedes: "warning",
  supports: "success",
  depends_on: "capsule",
  cites: "neutral",
};

export function NodeInspectorTab() {
  const locale = useWorkspaceStore((s) => s.locale);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const detail = useCanvasStore((s) => s.detail);
  const selectedNodeId = useCanvasStore((s) => s.selectedNodeId);
  const setSelectedNodeId = useCanvasStore((s) => s.setSelectedNodeId);
  const upsertNode = useCanvasStore((s) => s.upsertNode);
  const expandCapsule = useCanvasStore((s) => s.expandCapsule);
  const runTraceImpact = useCanvasStore((s) => s.runTraceImpact);
  const startLinkMode = useCanvasStore((s) => s.startLinkMode);

  const compileQuery = useInspectorStore((s) => s.compileQuery);
  const resolveSourceRef = useInspectorStore((s) => s.resolveSourceRef);
  const openQuickAddNodeModal = useModalStore((s) => s.openQuickAddNodeModal);

  const t = TRANSLATIONS[locale];

  const selectedNode = useMemo(
    () => detail?.nodes.find((n) => n.id === selectedNodeId) ?? null,
    [detail, selectedNodeId]
  );

  const selectedCapsule = useMemo(() => {
    if (!detail || !selectedNode || selectedNode.kind !== "capsule") return null;
    const capId =
      typeof selectedNode.metadata.capsule_id === "string"
        ? selectedNode.metadata.capsule_id
        : null;
    return capId ? detail.imported_capsules[capId] ?? null : null;
  }, [detail, selectedNode]);

  const connectedEdges = useMemo(() => {
    if (!detail || !selectedNode) return [];
    return detail.edges.filter((e) => {
      const srcId = e.src_ref.split(":")[1];
      const dstId = e.dst_ref.split(":")[1];
      return srcId === selectedNode.id || dstId === selectedNode.id;
    });
  }, [detail, selectedNode]);

  const [editKind, setEditKind] = useState<NodeKind>("evidence");
  const [editTitle, setEditTitle] = useState("");
  const [editContent, setEditContent] = useState("");
  const [editSourceRef, setEditSourceRef] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (selectedNode) {
      setEditKind(selectedNode.kind);
      setEditTitle(selectedNode.title);
      setEditContent(selectedNode.content);
      setEditSourceRef(selectedNode.source_ref ?? "");
    }
  }, [selectedNode]);

  const isDirty = useMemo(() => {
    if (!selectedNode) return false;
    return (
      editKind !== selectedNode.kind ||
      editTitle !== selectedNode.title ||
      editContent !== selectedNode.content ||
      editSourceRef !== (selectedNode.source_ref ?? "")
    );
  }, [selectedNode, editKind, editTitle, editContent, editSourceRef]);

  if (!detail) return null;

  if (!selectedNode) {
    return (
      <div className="flex flex-1 flex-col justify-center">
        <EmptyState
          icon={<Layers size={16} aria-hidden="true" />}
          title={t.selectedNode}
          description={t.emptySelectNote}
          action={
            <Button variant="primary" size="sm" onClick={openQuickAddNodeModal}>
              <Plus size={14} aria-hidden="true" />
              {t.newNode}
            </Button>
          }
        />
      </div>
    );
  }

  const handleSave = async () => {
    if (!editTitle.trim()) return;
    setSaving(true);
    const updated = await upsertNode({
      node_id: selectedNode.id,
      kind: editKind,
      title: editTitle.trim(),
      content: editContent,
      source_ref: editSourceRef.trim() || null,
    });
    setSaving(false);
    if (updated) {
      pushToast(t.saveRevision(detail.canvas.working_rev), "success");
    }
  };

  const handleDiscard = () => {
    setEditKind(selectedNode.kind);
    setEditTitle(selectedNode.title);
    setEditContent(selectedNode.content);
    setEditSourceRef(selectedNode.source_ref ?? "");
  };

  const handleCopyRef = async () => {
    const ref = `${detail.canvas.id}:${selectedNode.id}`;
    try {
      await navigator.clipboard.writeText(ref);
      pushToast(ref, "info");
    } catch {
      pushToast(ref, "info");
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex-1 overflow-y-auto divide-y divide-border-subtle">
        {/* Inline node editor */}
        <section className="space-y-3 px-4 py-4">
          <div className="flex items-center justify-between gap-2">
            {selectedNode.kind === "capsule" ? (
              <Badge tone="capsule">{t.nodeKinds.capsule}</Badge>
            ) : (
              <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Node kind">
                {EDITABLE_KINDS.map((kind) => {
                  const active = editKind === kind;
                  return (
                    <button
                      key={kind}
                      type="button"
                      onClick={() => setEditKind(kind)}
                      className={cn(
                        "rounded-sm px-2 py-0.5 text-[11px] font-medium transition-colors cursor-pointer",
                        active
                          ? kind === "evidence"
                            ? "bg-evidence-bg text-evidence-ink font-semibold"
                            : kind === "claim"
                              ? "bg-claim-bg text-claim-ink font-semibold"
                              : kind === "decision"
                                ? "bg-decision-bg text-decision-ink font-semibold"
                                : "bg-question-bg text-question-ink font-semibold"
                          : "bg-transparent text-ink-muted hover:bg-surface-muted hover:text-ink-primary"
                      )}
                    >
                      {t.nodeKinds[kind]}
                    </button>
                  );
                })}
              </div>
            )}

            {selectedNode.source_ref && (
              <button
                type="button"
                onClick={() => void resolveSourceRef(selectedNode.source_ref!)}
                className="inline-flex max-w-[130px] items-center gap-1 truncate font-mono text-[11px] text-accent-link hover:underline cursor-pointer"
              >
                <ExternalLink size={11} className="shrink-0" aria-hidden="true" />
                <span className="truncate">{selectedNode.source_ref}</span>
              </button>
            )}
          </div>

          {/* Borderless inline editable title & content (hover/focus shows hairline border) */}
          <div className="space-y-1.5">
            <label htmlFor="node-insp-title" className="sr-only">
              {t.fieldTitle}
            </label>
            <input
              id="node-insp-title"
              value={editTitle}
              onChange={(e) => setEditTitle(e.target.value)}
              placeholder={t.nodeTitlePlaceholder}
              className="w-[calc(100%+12px)] -mx-1.5 rounded-sm border border-transparent bg-transparent px-1.5 py-1 text-sm font-semibold text-ink-primary transition-colors hover:bg-surface-subtle focus:border-border-default focus:bg-surface"
            />

            <label htmlFor="node-insp-content" className="sr-only">
              {t.fieldContent}
            </label>
            <textarea
              id="node-insp-content"
              rows={5}
              value={editContent}
              onChange={(e) => setEditContent(e.target.value)}
              placeholder={t.nodeContentPlaceholder}
              className="w-[calc(100%+12px)] -mx-1.5 resize-y rounded-sm border border-transparent bg-transparent px-1.5 py-1 text-xs leading-relaxed text-ink-secondary transition-colors hover:bg-surface-subtle focus:border-border-default focus:bg-surface"
            />
          </div>

          {selectedNode.kind !== "capsule" && (
            <div className="space-y-1 pt-0.5">
              <label htmlFor="node-insp-source" className="block text-[11px] font-medium text-ink-muted">
                {t.fieldSourceRef}
              </label>
              <Input
                id="node-insp-source"
                value={editSourceRef}
                onChange={(e) => setEditSourceRef(e.target.value)}
                placeholder={t.sourceRefPlaceholder}
                className="h-7 font-mono text-[11px]"
              />
            </div>
          )}
        </section>

        {/* Dedicated Capsule Contract View */}
        {selectedCapsule && (
          <section className="space-y-2.5 bg-[#fafbff] px-4 py-3.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-capsule-ink">
                {t.capsuleContract} · {selectedCapsule.source_canvas_id}@v
                {selectedCapsule.source_version}
              </span>
              <Button
                variant="secondary"
                size="sm"
                className="h-6 min-h-6 px-2 text-[11px]"
                onClick={() => void expandCapsule(selectedCapsule.id, compileQuery)}
              >
                <Maximize2 size={11} aria-hidden="true" />
                {t.expandBtn}
              </Button>
            </div>

            <p className="m-0 text-xs leading-relaxed text-ink-secondary">
              {selectedCapsule.contract.purpose}
            </p>

            {selectedCapsule.lint_warnings.length > 0 && (
              <div className="space-y-1.5 rounded-sm border border-warning-border bg-warning-bg p-2.5">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold text-warning-ink">
                  <AlertTriangle size={12} aria-hidden="true" />
                  <span>{t.lintWarnings(selectedCapsule.lint_warnings.length)}</span>
                </div>
                {selectedCapsule.lint_warnings.map((w, i) => (
                  <p key={i} className="m-0 text-[11px] leading-snug text-warning-ink">
                    <strong className="font-mono">{w.code}</strong>: {w.message}
                  </p>
                ))}
              </div>
            )}
          </section>
        )}

        {/* Connected Semantic Relations */}
        <section className="space-y-2 px-4 py-3.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-ink-muted">
              {t.connectedEdges} ({connectedEdges.length})
            </span>
            <button
              type="button"
              onClick={() => startLinkMode(selectedNode.id)}
              className="text-xs font-medium text-accent-link hover:text-accent-link-hover cursor-pointer"
            >
              {t.addLinkBtn}
            </button>
          </div>

          {connectedEdges.length === 0 ? (
            <p className="m-0 py-1 text-xs text-ink-faint">{t.noConnectedEdges}</p>
          ) : (
            <ul className="m-0 flex list-none flex-col gap-1 p-0" role="list">
              {connectedEdges.map((edge) => {
                const srcId = edge.src_ref.split(":")[1];
                const dstId = edge.dst_ref.split(":")[1];
                const neighborId = srcId === selectedNode.id ? dstId : srcId;
                return (
                  <li key={edge.id}>
                    <button
                      type="button"
                      onClick={() => setSelectedNodeId(neighborId)}
                      className="flex w-full items-center justify-between gap-2 rounded-sm px-2 py-1.5 -mx-2 text-left text-xs transition-colors hover:bg-surface-subtle cursor-pointer"
                    >
                      <span className="truncate font-mono text-[11px] text-ink-secondary">
                        {srcId} → {dstId}
                      </span>
                      <Badge tone={EDGE_TONE[edge.relation] || "neutral"}>
                        {t.edgeRelations[edge.relation] || edge.relation}
                      </Badge>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        {/* Actions */}
        <section className="flex items-center gap-2 px-4 py-3.5">
          <Button
            variant="danger"
            size="sm"
            className="flex-1"
            onClick={() => void runTraceImpact(selectedNode.id)}
          >
            <Zap size={14} aria-hidden="true" />
            {t.traceImpact}
          </Button>
          <Button variant="secondary" size="sm" onClick={() => void handleCopyRef()}>
            <Copy size={14} aria-hidden="true" />
            {t.copyRefBtn}
          </Button>
        </section>
      </div>

      {/* Dirty-state sticky save bar (only shown when user edits) */}
      {isDirty && (
        <div className="flex shrink-0 items-center justify-between gap-2 border-t border-border-subtle bg-surface-subtle px-4 py-2.5">
          <span className="text-xs font-medium text-ink-secondary">{t.unsavedChanges}</span>
          <div className="flex items-center gap-1.5">
            <Button variant="ghost" size="sm" onClick={handleDiscard} disabled={saving}>
              {t.discard}
            </Button>
            <Button
              variant="primary"
              size="sm"
              onClick={() => void handleSave()}
              disabled={saving || !editTitle.trim()}
            >
              {t.save}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
