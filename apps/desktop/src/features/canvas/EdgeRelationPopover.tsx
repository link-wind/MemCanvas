import { Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";

import type { EdgeRelation } from "../../api/types";
import { cn, hasOpenModalOrMenu, IconButton, Input, isImeComposing } from "../../components/ui";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";

interface PeerEdgeOption {
  id: string;
  label: string;
  isCurrent: boolean;
}

interface EdgeRelationPopoverProps {
  srcNodeId: string;
  dstNodeId: string;
  locale: Locale;
  mode?: "create" | "edit";
  initialRelation?: EdgeRelation;
  initialRationale?: string;
  peerEdges?: PeerEdgeOption[];
  onSwitchEdge?: (edgeId: string) => void;
  onSelect: (relation: EdgeRelation, rationale: string) => void;
  onDelete?: () => void;
  onCancel: () => void;
}

const primaryRelations: EdgeRelation[] = ["depends_on", "supports", "qualifies", "contradicts"];
const secondaryRelations: EdgeRelation[] = ["implements", "references", "cites", "supersedes"];

export function EdgeRelationPopover({
  srcNodeId,
  dstNodeId,
  locale,
  mode = "create",
  initialRelation,
  initialRationale = "",
  peerEdges,
  onSwitchEdge,
  onSelect,
  onDelete,
  onCancel,
}: EdgeRelationPopoverProps) {
  const t = TRANSLATIONS[locale];
  const [rationale, setRationale] = useState(initialRationale);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented || isImeComposing(e) || hasOpenModalOrMenu()) {
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      onCancel();
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [onCancel]);

  const renderRelations = (relations: EdgeRelation[]) => (
    <div className="grid grid-cols-2 gap-1.5">
      {relations.map((rel) => (
        <button
          key={rel}
          aria-pressed={initialRelation === rel}
          type="button"
          onClick={() => onSelect(rel, rationale.trim())}
          className={cn(
            "h-7 rounded-sm border border-border-default bg-surface-subtle px-2 text-left text-xs font-medium text-ink-primary transition-colors hover:bg-surface-muted cursor-pointer",
            initialRelation === rel && "ring-2 ring-accent-primary ring-offset-1"
          )}
        >
          {t.edgeRelations[rel]}
        </button>
      ))}
    </div>
  );

  return (
    <div
      role="region"
      data-mc-overlay="true"
      aria-label={mode === "edit" ? (locale === "zh" ? "编辑连线关系" : "Edit edge") : t.edgePickerTitle}
      className="absolute left-1/2 top-4 z-30 max-h-[calc(100%-32px)] w-[min(308px,calc(100%-24px))] -translate-x-1/2 overflow-y-auto rounded-md border border-border-default bg-surface p-3 shadow-md"
    >
      <div className="mb-2 flex items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="text-[13px] font-semibold text-ink-primary">
            {mode === "edit"
              ? locale === "zh"
                ? "编辑或删除连线"
                : "Edit or Delete Edge"
              : t.edgePickerTitle}
          </div>
          <div className="truncate font-mono text-xs text-ink-muted">
            {srcNodeId} → {dstNodeId}
          </div>
        </div>
        <IconButton aria-label={t.cancel} size="sm" onClick={onCancel}>
          <X size={14} aria-hidden="true" />
        </IconButton>
      </div>

      {mode === "edit" && peerEdges && peerEdges.length > 1 && onSwitchEdge && (
        <div className="mb-2.5 flex flex-wrap items-center gap-1 rounded-sm border border-border-subtle bg-surface-subtle p-1.5">
          <span className="mr-1 text-[11px] text-ink-muted">
            {locale === "zh" ? `合并关系 (${peerEdges.length})` : `Bundled (${peerEdges.length})`}
          </span>
          {peerEdges.map((peer) => (
            <button
              key={peer.id}
              type="button"
              aria-pressed={peer.isCurrent}
              onClick={() => onSwitchEdge(peer.id)}
              className={cn(
                "rounded-full border px-2 py-0.5 text-[11px] font-medium transition-colors cursor-pointer",
                peer.isCurrent
                  ? "border-accent-primary bg-accent-primary text-white"
                  : "border-border-default bg-surface text-ink-secondary hover:text-ink-primary"
              )}
            >
              {peer.label}
            </button>
          ))}
        </div>
      )}

      <Input
        fieldSize="xs"
        value={rationale}
        onChange={(e) => setRationale(e.target.value)}
        placeholder={t.edgeRationalePlaceholder}
        className="mb-2.5"
      />

      {renderRelations(primaryRelations)}
      <details className="mt-2 text-xs text-ink-secondary">
        <summary className="cursor-pointer rounded-sm py-1">
          {locale === "zh" ? "更多关系" : "More relations"}
          {initialRelation && secondaryRelations.includes(initialRelation) && (
            <span className="ml-2 font-medium text-ink-primary">{t.edgeRelations[initialRelation]}</span>
          )}
        </summary>
        <div className="mt-1">{renderRelations(secondaryRelations)}</div>
      </details>

      {mode === "edit" && onDelete && (
        <div className="mt-2.5 flex justify-end border-t border-border-subtle pt-2">
          <button
            type="button"
            onClick={onDelete}
            className="inline-flex items-center gap-1 rounded-sm border border-danger-border bg-danger-bg px-2.5 py-1 text-xs font-medium text-danger-ink hover:opacity-90 cursor-pointer"
          >
            <Trash2 size={12} aria-hidden="true" />
            <span>{locale === "zh" ? "删除连线" : "Delete Edge"}</span>
          </button>
        </div>
      )}
    </div>
  );
}
