import { LayoutGrid, Link2, PackagePlus, Plus, Redo2, Undo2, Zap } from "lucide-react";

import { Button, IconButton } from "../../components/ui";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";

import { useCanvasStore } from "../../stores/useCanvasStore";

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
  const canUndo = useCanvasStore((s) => s.canUndo);
  const canRedo = useCanvasStore((s) => s.canRedo);
  const applying = useCanvasStore((s) => s.isApplyingHistory);
  const undo = useCanvasStore((s) => s.undo);
  const redo = useCanvasStore((s) => s.redo);
  const undoLabel = locale === "zh" ? "撤销" : "Undo";
  const redoLabel = locale === "zh" ? "重做" : "Redo";

  const addLabel = locale === "zh" ? "新建" : "Add";
  const layoutLabel = locale === "zh" ? "整理" : "Layout";
  const packLabel = locale === "zh" ? "打包" : "Pack";
  const impactLabel = locale === "zh" ? "波及" : "Impact";

  return (
    <div
      role="toolbar"
      aria-label={locale === "zh" ? "画布操作栏" : "Canvas actions"}
      className="absolute bottom-5 left-1/2 z-20 flex max-w-[calc(100%-96px)] -translate-x-1/2 items-center gap-1 overflow-x-auto rounded-full border border-border-default bg-surface p-1.5 shadow-sm"
    >
      <IconButton size="sm" pill className="shrink-0" aria-label={undoLabel} title={undoLabel}
        disabled={!canUndo || applying} onClick={() => void undo()}>
        <Undo2 size={15} aria-hidden="true" />
      </IconButton>
      <IconButton size="sm" pill className="shrink-0" aria-label={redoLabel} title={redoLabel}
        disabled={!canRedo || applying} onClick={() => void redo()}>
        <Redo2 size={15} aria-hidden="true" />
      </IconButton>
      <div className="mx-0.5 hidden h-4 w-px shrink-0 bg-border-subtle @[580px]/canvas:block" aria-hidden="true" />

      <Button
        variant="primary"
        size="sm"
        pill
        onClick={onAddNode}
        aria-label={addLabel}
        title={addLabel}
        className="shrink-0 px-2.5 @[620px]/canvas:px-3.5"
      >
        <Plus size={15} aria-hidden="true" />
        <span className="hidden @[540px]/canvas:inline">{addLabel}</span>
      </Button>

      <Button
        variant="ghost"
        size="sm"
        pill
        disabled={!hasNodes}
        onClick={onStartLink}
        aria-label={t.linkMode}
        title={t.linkMode}
        className="shrink-0 px-2 @[720px]/canvas:px-3"
      >
        <Link2 size={15} aria-hidden="true" />
        <span className="hidden @[720px]/canvas:inline">{t.linkMode}</span>
      </Button>

      <Button
        variant="ghost"
        size="sm"
        pill
        disabled={!hasNodes}
        onClick={onAutoLayout}
        aria-label={layoutLabel}
        title={
          locale === "zh"
            ? "按架构层级自动整理（左侧自顶向下排列模块，右侧对齐决策与依据）"
            : "Arrange by architecture layers (modules top-down on the left, decisions & evidence on the right)"
        }
        className="shrink-0 px-2 @[720px]/canvas:px-3"
      >
        <LayoutGrid size={15} aria-hidden="true" />
        <span className="hidden @[720px]/canvas:inline">{layoutLabel}</span>
      </Button>

      <div className="mx-0.5 hidden h-4 w-px shrink-0 bg-border-subtle @[580px]/canvas:block" aria-hidden="true" />

      <Button
        variant="ghost"
        size="sm"
        pill
        disabled={!hasNodes}
        onClick={onOpenPack}
        aria-label={packLabel}
        title={packLabel}
        className="shrink-0 px-2 text-ink-secondary hover:bg-surface-muted hover:text-ink-primary @[720px]/canvas:px-3"
      >
        <PackagePlus size={15} aria-hidden="true" />
        <span className="hidden @[720px]/canvas:inline">{packLabel}</span>
      </Button>

      <Button
        variant="ghost"
        size="sm"
        pill
        disabled={!hasNodes}
        onClick={onTraceImpact}
        aria-label={impactLabel}
        title={impactLabel}
        className="shrink-0 px-2 text-ink-secondary hover:bg-impact-source-bg hover:text-impact-source-ink @[720px]/canvas:px-3"
      >
        <Zap size={15} aria-hidden="true" />
        <span className="hidden @[720px]/canvas:inline">{impactLabel}</span>
      </Button>
    </div>
  );
}
