import { AlertTriangle, CheckCircle2, Plus } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import type { CapsuleContract } from "../../api/types";
import { Badge, Button, Dialog, Input, Textarea } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { computeContractLinterPreview } from "./linterPreview";

export function PackCapsuleModal() {
  const open = useModalStore((s) => s.packModalOpen);
  const close = useModalStore((s) => s.closePackModal);

  const locale = useWorkspaceStore((s) => s.locale);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const detail = useCanvasStore((s) => s.detail);
  const lint = useCanvasStore((s) => s.lintResult);
  const compactSubcanvas = useCanvasStore((s) => s.compactSubcanvas);
  const suggestion = lint?.compact_recommended ? lint.compaction_suggestions?.[0] : undefined;
  const packActiveCanvas = useCanvasStore((s) => s.packActiveCanvas);

  const t = TRANSLATIONS[locale];

  const [purpose, setPurpose] = useState("");
  const [exportedIds, setExportedIds] = useState<string[]>([]);
  const [caveatNodeIds, setCaveatNodeIds] = useState<string[]>([]);
  const [openQuestionsText, setOpenQuestionsText] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const activeNodes = useMemo(
    () => (detail ? detail.nodes.filter((n) => n.status !== "archived") : []),
    [detail]
  );

  const initializedForOpenRef = useRef<string | null>(null);

  // Initialize defaults once per modal open/canvas so background WS refreshes never wipe user edits.
  useEffect(() => {
    if (!open) {
      initializedForOpenRef.current = null;
      return;
    }
    if (!detail) return;
    if (initializedForOpenRef.current === detail.canvas.id) return;
    initializedForOpenRef.current = detail.canvas.id;
    setPurpose(`${detail.canvas.title}`);
    const defaultExported = detail.nodes
      .filter((n) => n.status !== "archived" && (n.kind === "claim" || n.kind === "decision"))
      .slice(0, 4)
      .map((n) => n.id);
    setExportedIds(defaultExported);
    setCaveatNodeIds([]);
    setOpenQuestionsText("");
  }, [open, detail]);

  const contract: CapsuleContract = useMemo(() => {
    const nodeMap = new Map(activeNodes.map((n) => [n.id, n]));
    return {
      purpose: purpose.trim() || detail?.canvas.title || "Canvas summary",
      key_claims: exportedIds
        .map((id) => nodeMap.get(id))
        .filter((n): n is NonNullable<typeof n> => Boolean(n))
        .map((n) => ({
          statement: n.title,
          evidence_node_ids: [n.id],
        })),
      caveats_and_assumptions: caveatNodeIds
        .map((id) => nodeMap.get(id))
        .filter((n): n is NonNullable<typeof n> => Boolean(n))
        .map((n) => ({
          condition: n.title,
          source_node_ids: [n.id],
        })),
      open_questions: openQuestionsText
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean),
      exported_node_ids: exportedIds,
    };
  }, [activeNodes, purpose, detail, exportedIds, caveatNodeIds, openQuestionsText]);

  const linter = useMemo(() => {
    if (!detail) return { warnings: [], systemCaveatRefs: [], rescueNodeIds: [] };
    return computeContractLinterPreview(detail.canvas.id, detail.nodes, detail.edges, contract);
  }, [detail, contract]);

  const toggleId = (list: string[], id: string): string[] =>
    list.includes(id) ? list.filter((x) => x !== id) : [...list, id];

  const handleAddCaveat = (nodeId: string) => {
    setCaveatNodeIds((curr) => (curr.includes(nodeId) ? curr : [...curr, nodeId]));
  };

  const handleSubmit = async () => {
    if (!purpose.trim() || submitting) return;
    setSubmitting(true);
    setSubmitError(null);
    const ok = await packActiveCanvas(contract);
    setSubmitting(false);
    if (ok) {
      pushToast(`${t.packSubmitBtn}: ${detail?.canvas.title || detail?.canvas.id}`, "success");
      close();
    } else {
      setSubmitError(
        locale === "zh"
          ? "打包胶囊失败，请检查画布状态或契约配置后重试。"
          : "Failed to pack capsule. Please check canvas status and retry."
      );
    }
  };

  if (!detail) return null;

  return (
    <Dialog
      open={open}
      onClose={close}
      title={t.packModalTitle}
      description={t.packModalDesc}
      size="lg"
      footer={
        <>
          <Button variant="secondary" size="md" onClick={close} disabled={submitting}>
            {t.cancel}
          </Button>
          <Button
            variant="primary"
            size="md"
            disabled={submitting || !purpose.trim()}
            onClick={() => void handleSubmit()}
          >
            {t.packSubmitBtn}
          </Button>
        </>
      }
    >
      {submitError && (
        <p
          role="alert"
          className="mx-5 mt-4 mb-0 rounded-sm border border-danger-border bg-danger-bg px-3 py-2 text-xs text-danger-ink"
        >
          {submitError}
        </p>
      )}
      {suggestion && (
        <div className="mx-5 mt-4 flex flex-wrap items-center justify-between gap-2 rounded-sm border border-capsule-border bg-capsule-bg px-3 py-2">
          <p className="m-0 text-xs text-capsule-ink">
            {locale === "zh"
              ? `建议将「${suggestion.suggested_title}」等 ${suggestion.node_ids.length} 个节点收进子画布。`
              : `Move ${suggestion.node_ids.length} related nodes into “${suggestion.suggested_title}”.`}
          </p>
          <Button size="sm" disabled={submitting} onClick={async () => {
            setSubmitting(true);
            try {
              const result = await compactSubcanvas({
                node_ids: suggestion.node_ids,
                subcanvas_title: suggestion.suggested_title,
              });
              if (result) close();
            } finally { setSubmitting(false); }
          }}>
            {locale === "zh" ? "收进子画布" : "Pack into subcanvas"}
          </Button>
        </div>
      )}
      <div className="grid grid-cols-1 divide-y divide-border-subtle md:grid-cols-2 md:divide-x md:divide-y-0">
        {/* Left: Contract Form */}
        <div className="space-y-4 p-5">
          <div className="space-y-1.5">
            <label htmlFor="pack-purpose" className="block text-xs font-medium text-ink-primary">
              {t.packPurposeLabel}
            </label>
            <Input
              id="pack-purpose"
              autoFocus
              value={purpose}
              onChange={(e) => setPurpose(e.target.value)}
              placeholder={t.packPurposePlaceholder}
            />
          </div>

          <div className="space-y-1.5">
            <div className="text-xs font-medium text-ink-primary">
              {t.packExportedLabel} ({exportedIds.length})
            </div>
            <div className="max-h-36 space-y-1 overflow-y-auto rounded-sm border border-border-subtle bg-surface-subtle p-2">
              {activeNodes.map((n) => (
                <label
                  key={n.id}
                  className="flex cursor-pointer items-center gap-2 rounded-sm px-1.5 py-1 text-xs hover:bg-surface"
                >
                  <input
                    type="checkbox"
                    checked={exportedIds.includes(n.id)}
                    onChange={() => setExportedIds((curr) => toggleId(curr, n.id))}
                    className="accent-accent-primary"
                  />
                  <Badge tone={n.kind} className="shrink-0">
                    {t.nodeKinds[n.kind]}
                  </Badge>
                  <span className="truncate text-ink-secondary">{n.title}</span>
                </label>
              ))}
            </div>
          </div>

          <div className="space-y-1.5">
            <div className="text-xs font-medium text-ink-primary">
              {t.packCaveatsLabel} ({caveatNodeIds.length})
            </div>
            <div className="max-h-32 space-y-1 overflow-y-auto rounded-sm border border-border-subtle bg-surface-subtle p-2">
              {activeNodes.map((n) => (
                <label
                  key={n.id}
                  className="flex cursor-pointer items-center gap-2 rounded-sm px-1.5 py-1 text-xs hover:bg-surface"
                >
                  <input
                    type="checkbox"
                    checked={caveatNodeIds.includes(n.id)}
                    onChange={() => setCaveatNodeIds((curr) => toggleId(curr, n.id))}
                    className="accent-accent-primary"
                  />
                  <Badge tone={n.kind} className="shrink-0">
                    {t.nodeKinds[n.kind]}
                  </Badge>
                  <span className="truncate text-ink-secondary">{n.title}</span>
                </label>
              ))}
            </div>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="pack-questions" className="block text-xs font-medium text-ink-primary">
              {t.packQuestionsLabel}
            </label>
            <Textarea
              id="pack-questions"
              rows={2}
              value={openQuestionsText}
              onChange={(e) => setOpenQuestionsText(e.target.value)}
            />
          </div>
        </div>

        {/* Right: Live Contract Linter Audit Preview */}
        <div className="space-y-3 bg-surface-subtle p-5">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-ink-secondary">{t.packLinterTitle}</span>
            {linter.warnings.length > 0 ? (
              <Badge tone="warning" pill className="mc-tabular">
                <AlertTriangle size={11} aria-hidden="true" />
                {t.packLinterWarn(linter.warnings.length)}
              </Badge>
            ) : (
              <Badge tone="success" pill>
                <CheckCircle2 size={11} aria-hidden="true" />
                {t.packLinterClean}
              </Badge>
            )}
          </div>

          {linter.warnings.length === 0 ? (
            <div className="rounded-md border border-success-border bg-surface p-3.5 text-xs leading-relaxed text-ink-secondary">
              <div className="mb-1 flex items-center gap-1.5 font-semibold text-success-ink">
                <CheckCircle2 size={14} aria-hidden="true" />
                <span>{t.packLinterClean}</span>
              </div>
              <p className="m-0">{t.packLinterCleanDesc}</p>
            </div>
          ) : (
            <div className="space-y-2.5">
              {linter.warnings.map((w, idx) => {
                const rescueId =
                  w.code === "SUPERSEDED_NODE_EXPORTED"
                    ? (w.node_ids[1] ?? w.node_ids[0])
                    : w.node_ids[0];
                return (
                  <div
                    key={`${w.code}-${idx}`}
                    className="space-y-2 rounded-md border border-warning-border bg-surface p-3"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <Badge tone="warning" className="font-mono">
                        {w.code}
                      </Badge>
                      {rescueId && (
                        <Button
                          variant="secondary"
                          size="sm"
                          className="h-7 min-h-7 px-2.5 text-xs"
                          onClick={() => handleAddCaveat(rescueId)}
                        >
                          <Plus size={12} aria-hidden="true" />
                          {t.packAutoFillCaveat}
                        </Button>
                      )}
                    </div>
                    <p className="m-0 text-xs leading-relaxed text-ink-secondary">{w.message}</p>
                  </div>
                );
              })}

              {linter.systemCaveatRefs.length > 0 && (
                <div className="rounded-sm border border-border-subtle bg-surface p-2.5 text-xs text-ink-muted">
                  <div className="mb-1 font-medium text-ink-secondary">
                    system_caveat_refs ({linter.systemCaveatRefs.length})
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {linter.systemCaveatRefs.map((ref) => (
                      <code
                        key={ref}
                        className="rounded-sm bg-warning-bg px-1.5 py-0.5 font-mono text-warning-ink"
                      >
                        {ref}
                      </code>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </Dialog>
  );
}
