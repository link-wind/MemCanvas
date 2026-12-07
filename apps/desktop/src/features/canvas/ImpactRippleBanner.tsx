import { Zap } from "lucide-react";

import type { TraceImpactResult } from "../../api/types";
import { Button } from "../../components/ui";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";

interface ImpactRippleBannerProps {
  impact: TraceImpactResult;
  locale: Locale;
  onExit: () => void;
}

export function ImpactRippleBanner({ impact, locale, onExit }: ImpactRippleBannerProps) {
  const t = TRANSLATIONS[locale];
  const dormantPct = Math.round(impact.dormant_ratio * 100);
  const title = impact.source_node_ids?.length
    ? locale === "zh" ? "漂移影响" : "Drift impact"
    : t.impactTitle(impact.source_node_id || impact.source_canvas_id);

  return (
    <div
      role="status"
      aria-live="polite"
      className="absolute bottom-4 left-1/2 z-30 flex max-w-[92%] -translate-x-1/2 items-center gap-3.5 rounded-lg border border-warning-border bg-surface px-4 py-2.5 shadow-md"
    >
      <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-sm bg-danger-bg text-danger-ink">
        <Zap size={14} aria-hidden="true" />
      </div>
      <div className="min-w-0 text-xs">
        <div className="font-semibold text-ink-primary whitespace-nowrap">
          {title}
        </div>
        <div className="mc-tabular mt-0.5 text-ink-secondary whitespace-nowrap">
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
