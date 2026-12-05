import { X } from "lucide-react";

import type { ExpandResult } from "../../api/types";
import { Badge, cn, IconButton } from "../../components/ui";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";

interface ExpandCapsuleDrawerProps {
  expandedResult: ExpandResult;
  locale: Locale;
  onOpenSourceRef: (sourceRef: string) => void;
  onClose: () => void;
}

export function ExpandCapsuleDrawer({
  expandedResult,
  locale,
  onOpenSourceRef,
  onClose,
}: ExpandCapsuleDrawerProps) {
  const t = TRANSLATIONS[locale];

  return (
    <section
      aria-label={t.expandDrawerTitle}
      className="absolute bottom-4 left-4 right-4 z-30 flex max-h-[45%] flex-col overflow-hidden rounded-lg border border-capsule-border bg-surface shadow-md"
    >
      <div className="flex items-center justify-between gap-3 border-b border-border-subtle bg-[#fafbff] px-4 py-2.5 shrink-0">
        <div className="flex min-w-0 flex-wrap items-center gap-2 text-xs">
          <Badge tone="capsule">{t.expandDrawerTitle}</Badge>
          <span className="font-mono font-semibold text-ink-primary">
            {expandedResult.source_canvas_id}@v{expandedResult.source_version}
          </span>
          <span className="mc-tabular text-ink-muted">
            {t.expandDrawerMeta(
              expandedResult.depth_reached,
              expandedResult.estimated_tokens,
              expandedResult.token_budget,
              expandedResult.nodes.length
            )}
          </span>
        </div>
        <IconButton aria-label={t.dismiss} size="sm" onClick={onClose}>
          <X size={14} aria-hidden="true" />
        </IconButton>
      </div>

      <div className="flex-1 overflow-y-auto p-3.5">
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
          {expandedResult.nodes.map((n) => (
            <div
              key={`${n.canvas_id}:${n.id}`}
              className="rounded-md border border-border-subtle bg-surface-subtle p-2.5"
            >
              <div className="mb-1.5 flex items-center justify-between gap-2">
                <Badge tone={n.kind}>{t.nodeKinds[n.kind]}</Badge>
                {n.source_ref && (
                  <button
                    type="button"
                    className="max-w-[130px] truncate rounded-sm bg-surface px-1.5 py-0.5 font-mono text-[11px] text-accent-link hover:bg-evidence-bg cursor-pointer"
                    onClick={() => onOpenSourceRef(n.source_ref!)}
                  >
                    {n.source_ref}
                  </button>
                )}
              </div>
              <div className="text-xs font-semibold text-ink-primary leading-snug">{n.title}</div>
              <p className="m-0 mt-1 line-clamp-3 text-xs leading-relaxed text-ink-secondary">
                {n.content}
              </p>
            </div>
          ))}
        </div>

        {expandedResult.edges.length > 0 && (
          <div className="mt-3 border-t border-border-subtle pt-2.5">
            <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-ink-muted">
              {t.internalRelations}
            </div>
            <div className="flex flex-col gap-1">
              {expandedResult.edges.map((e) => (
                <div
                  key={e.id}
                  className={cn(
                    "flex flex-wrap items-center gap-1.5 text-xs",
                    e.relation === "contradicts"
                      ? "text-danger-ink"
                      : e.relation === "qualifies"
                        ? "text-warning-ink"
                        : "text-ink-secondary"
                  )}
                >
                  <code className="font-mono text-[11px]">{e.src_ref.split(":")[1]}</code>
                  <span>--[{t.edgeRelations[e.relation] || e.relation}]--&gt;</span>
                  <code className="font-mono text-[11px]">{e.dst_ref.split(":")[1]}</code>
                  {e.rationale && <span className="text-ink-muted">· {e.rationale}</span>}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
