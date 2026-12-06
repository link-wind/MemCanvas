import { X } from "lucide-react";
import { useState } from "react";

import type { EdgeRelation } from "../../api/types";
import { cn, IconButton, Input } from "../../components/ui";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";

interface EdgeRelationPopoverProps {
  srcNodeId: string;
  dstNodeId: string;
  locale: Locale;
  onSelect: (relation: EdgeRelation, rationale: string) => void;
  onCancel: () => void;
}

const RELATIONS: Array<{ rel: EdgeRelation; cls: string }> = [
  {
    rel: "depends_on",
    cls: "bg-capsule-bg text-capsule-ink border-capsule-border hover:bg-[#e0e7ff]",
  },
  {
    rel: "implements",
    cls: "bg-artifact-bg text-artifact-ink border-success-border hover:bg-[#d1fae5]",
  },
  {
    rel: "references",
    cls: "bg-reference-bg text-reference-ink border-border-default hover:bg-[#e2e8f0]",
  },
  { rel: "supports", cls: "bg-claim-bg text-claim-ink border-success-border hover:bg-[#d1fae5]" },
  {
    rel: "qualifies",
    cls: "bg-warning-bg text-warning-ink border-warning-border hover:bg-[#fef3c7]",
  },
  {
    rel: "contradicts",
    cls: "bg-danger-bg text-danger-ink border-danger-border hover:bg-[#fee2e2]",
  },
  {
    rel: "supersedes",
    cls: "bg-question-bg text-question-ink border-warning-border hover:bg-[#fef3c7]",
  },
];

export function EdgeRelationPopover({
  srcNodeId,
  dstNodeId,
  locale,
  onSelect,
  onCancel,
}: EdgeRelationPopoverProps) {
  const t = TRANSLATIONS[locale];
  const [rationale, setRationale] = useState("");

  return (
    <div
      role="region"
      aria-label={t.edgePickerTitle}
      className="absolute left-1/2 top-16 z-30 w-[290px] -translate-x-1/2 rounded-md border border-border-default bg-surface p-3 shadow-md"
    >
      <div className="mb-2 flex items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="text-xs font-semibold text-ink-primary">{t.edgePickerTitle}</div>
          <div className="truncate font-mono text-[11px] text-ink-muted">
            {srcNodeId} → {dstNodeId}
          </div>
        </div>
        <IconButton aria-label={t.cancel} size="sm" onClick={onCancel}>
          <X size={14} aria-hidden="true" />
        </IconButton>
      </div>

      <Input
        value={rationale}
        onChange={(e) => setRationale(e.target.value)}
        placeholder={t.edgeRationalePlaceholder}
        className="mb-2.5 h-7"
      />

      <div className="grid grid-cols-2 gap-1.5">
        {RELATIONS.map(({ rel, cls }) => (
          <button
            key={rel}
            type="button"
            onClick={() => onSelect(rel, rationale.trim())}
            className={cn(
              "h-7 rounded-sm border px-2 text-left text-xs font-medium transition-colors cursor-pointer",
              cls
            )}
          >
            {t.edgeRelations[rel]}
          </button>
        ))}
      </div>
    </div>
  );
}
