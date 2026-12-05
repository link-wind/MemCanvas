import { LayoutGrid, Link2, PackagePlus, Plus, Zap } from "lucide-react";

import { Button } from "../../components/ui";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";

interface CanvasBottomDockProps {
  locale: Locale;
  hasNodes: boolean;
  onAddNode: () => void;
  onStartLink: () => void;
  onAutoLayout: () => void;
  onOpenPack: () => void;
  onTraceImpact: () => void;
}

export function CanvasBottomDock({
  locale,
  hasNodes,
  onAddNode,
  onStartLink,
  onAutoLayout,
  onOpenPack,
  onTraceImpact,
}: CanvasBottomDockProps) {
  const t = TRANSLATIONS[locale];

  return (
    <div
      role="toolbar"
      aria-label="Canvas actions"
      className="absolute bottom-4 left-1/2 z-20 flex -translate-x-1/2 items-center gap-1 rounded-md border border-border-default bg-surface p-1 shadow-sm"
    >
      <Button variant="primary" size="sm" onClick={onAddNode}>
        <Plus size={14} aria-hidden="true" />
        <span>{t.newNode}</span>
      </Button>

      <Button variant="ghost" size="sm" disabled={!hasNodes} onClick={onStartLink}>
        <Link2 size={14} aria-hidden="true" />
        <span>{t.linkMode}</span>
      </Button>

      <Button variant="ghost" size="sm" disabled={!hasNodes} onClick={onAutoLayout}>
        <LayoutGrid size={14} aria-hidden="true" />
        <span className="hidden sm:inline">{t.autoLayout}</span>
      </Button>

      <div className="mx-0.5 h-4 w-px bg-border-subtle" aria-hidden="true" />

      <Button
        variant="ghost"
        size="sm"
        disabled={!hasNodes}
        onClick={onOpenPack}
        className="text-capsule-ink hover:bg-capsule-bg hover:text-capsule-ink"
      >
        <PackagePlus size={14} aria-hidden="true" />
        <span>{t.packCurrentLinter}</span>
      </Button>

      <Button
        variant="ghost"
        size="sm"
        disabled={!hasNodes}
        onClick={onTraceImpact}
        className="text-danger-ink hover:bg-danger-bg hover:text-danger-ink"
      >
        <Zap size={14} aria-hidden="true" />
        <span>{t.traceImpact}</span>
      </Button>
    </div>
  );
}
