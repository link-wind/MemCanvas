import { motion } from "motion/react";
import { Zap } from "lucide-react";

import type { TraceImpactResult } from "../../api/types";
import { AnimatedNumber, Button, FAST_TRANSITION, SPRING_SNAPPY } from "../../components/ui";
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
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ ...SPRING_SNAPPY, opacity: FAST_TRANSITION }}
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
        <div className="mc-tabular mt-0.5 flex flex-wrap items-center gap-x-1.5 text-ink-secondary">
          {locale === "zh" ? (
            <>
              <span>
                波及 <strong className="font-mono text-ink-primary"><AnimatedNumber value={impact.affected_node_ids.length} /></strong> 个节点
              </span>
              {impact.affected_canvas_ids.length > 0 && (
                <span>
                  · 跨 <strong className="font-mono text-ink-primary"><AnimatedNumber value={impact.affected_canvas_ids.length} /></strong> 个画布
                </span>
              )}
              <span>
                · 其余 <strong className="font-mono text-ink-primary"><AnimatedNumber value={dormantPct} suffix="%" /></strong> 保持静默安全
              </span>
            </>
          ) : (
            <>
              <span>
                <strong className="font-mono text-ink-primary"><AnimatedNumber value={impact.affected_node_ids.length} /></strong> affected nodes
              </span>
              {impact.affected_canvas_ids.length > 0 && (
                <span>
                  across <strong className="font-mono text-ink-primary"><AnimatedNumber value={impact.affected_canvas_ids.length} /></strong> canvases
                </span>
              )}
              <span>
                · <strong className="font-mono text-ink-primary"><AnimatedNumber value={dormantPct} suffix="%" /></strong> untouched
              </span>
            </>
          )}
        </div>
      </div>
      <Button variant="primary" size="sm" onClick={onExit} className="shrink-0">
        {t.exitImpact}
      </Button>
    </motion.div>
  );
}
