import { Zap } from "lucide-react";

import type { TraceImpactResult } from "../../api/types";
import { Button } from "../../components/ui";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";

interface ImpactRippleBannerProps {
  impact: TraceImpactResult;
  sourceTitle?: string;
  locale: Locale;
  onExit: () => void;
}

export function ImpactRippleBanner({ impact, sourceTitle, locale, onExit }: ImpactRippleBannerProps) {
  const t = TRANSLATIONS[locale];
  const dormantPct = Math.round(impact.dormant_ratio * 100);
  const title = impact.source_node_ids?.length
    ? locale === "zh" ? "漂移影响" : "Drift impact"
    : t.impactTitle(sourceTitle || impact.source_node_id || impact.source_canvas_id);

  return (
    <div
      role="status"
      aria-live="polite"
      className="absolute bottom-4 left-1/2 z-30 flex max-w-[92%] -translate-x-1/2 flex-wrap items-center gap-3 rounded-lg border border-impact-source-border/40 bg-surface px-4 py-2.5 shadow-md"
    >
      <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-sm bg-impact-source-bg text-impact-source-ink">
        <Zap size={14} aria-hidden="true" />
      </div>
      <div className="min-w-0 flex-1 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="truncate font-semibold text-ink-primary">{title}</span>
          <span className="inline-flex items-center gap-1 rounded-[3px] border border-impact-source-border/40 bg-impact-source-bg px-1.5 py-0.5 text-[11px] font-medium text-impact-source-ink">
            {locale === "zh" ? "波及源" : "Source"}
          </span>
          <span className="inline-flex items-center gap-1 rounded-[3px] border border-impact-hit-border/40 bg-impact-hit-bg px-1.5 py-0.5 text-[11px] font-medium text-impact-hit-ink">
            {locale === "zh" ? "下游受影响" : "Impacted"}
          </span>
        </div>
        <div className="mc-tabular mt-0.5 text-ink-secondary">
          {t.impactSummary(
            impact.affected_node_ids.length,
            impact.affected_canvas_ids.length,
            dormantPct
          )}
        </div>
      </div>
      <Button variant="primary" size="sm" onClick={onExit} className="shrink-0">
        {t.exitImpact}
      </Button>
    </div>
  );
}
