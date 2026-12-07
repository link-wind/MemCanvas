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

  return (
    <div
      role="toolbar"
      aria-label="Canvas actions"
      className="absolute bottom-5 left-1/2 z-20 flex -translate-x-1/2 items-center gap-1 rounded-full border border-border-default bg-surface p-1.5 shadow-sm"
    >
      <IconButton size="sm" className="rounded-full" aria-label={undoLabel} title={undoLabel}
        disabled={!canUndo || applying} onClick={() => void undo()}>
        <Undo2 size={15} aria-hidden="true" />
      </IconButton>
      <IconButton size="sm" className="rounded-full" aria-label={redoLabel} title={redoLabel}
        disabled={!canRedo || applying} onClick={() => void redo()}>
        <Redo2 size={15} aria-hidden="true" />
      </IconButton>
      <div className="mx-0.5 h-4 w-px bg-border-subtle" aria-hidden="true" />

      <Button variant="primary" size="sm" onClick={onAddNode} className="rounded-full px-3.5">
        <Plus size={15} aria-hidden="true" />
        <span>{locale === "zh" ? "新建" : "Add"}</span>
      </Button>

      <Button variant="ghost" size="sm" disabled={!hasNodes} onClick={onStartLink} className="rounded-full">
        <Link2 size={15} aria-hidden="true" />
        <span>{t.linkMode}</span>
      </Button>

      <Button
        variant="ghost"
        size="sm"
        disabled={!hasNodes}
        onClick={onAutoLayout}
        title={
          locale === "zh"
            ? "按架构层级自动整理（左侧自顶向下排列模块，右侧对齐决策与依据）"
            : "Arrange by architecture layers (modules top-down on the left, decisions & evidence on the right)"
        }
        className="rounded-full"
      >
        <LayoutGrid size={15} aria-hidden="true" />
        <span className="hidden sm:inline">{locale === "zh" ? "整理" : "Layout"}</span>
      </Button>

      <div className="mx-0.5 h-4 w-px bg-border-subtle" aria-hidden="true" />

      <Button
        variant="ghost"
        size="sm"
        disabled={!hasNodes}
        onClick={onOpenPack}
        className="rounded-full text-capsule-ink hover:bg-capsule-bg hover:text-capsule-ink"
      >
        <PackagePlus size={15} aria-hidden="true" />
        <span>{locale === "zh" ? "打包" : "Pack"}</span>
      </Button>

      <Button
        variant="ghost"
        size="sm"
        disabled={!hasNodes}
        onClick={onTraceImpact}
        className="rounded-full text-danger-ink hover:bg-danger-bg hover:text-danger-ink"
      >
        <Zap size={15} aria-hidden="true" />
        <span>{locale === "zh" ? "波及" : "Impact"}</span>
      </Button>
    </div>
  );
}
