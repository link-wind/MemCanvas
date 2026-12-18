import { Handle, Position, type NodeProps } from "@xyflow/react";
import { ArrowUpRight, Box } from "lucide-react";
import { memo } from "react";

import { cn } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import type { CanvasFlowNodeData } from "./CanvasNodeCard";
import { CAPSULE_ZONE_THEME, CHILD_DOT } from "./capsuleTheme";
import { getNodeZone } from "./layout";
import type { ChildData } from "./panoramaProjection";

function Ports({ sides }: { sides: Position[] }) {
  return sides.map((side) => (
    <span key={side}>
      <Handle id={side + "-src"} position={side} type="source" isConnectable={false} className="opacity-0" />
      <Handle id={side + "-tgt"} position={side} type="target" isConnectable={false} className="opacity-0" />
    </span>
  ));
}

export const SubsystemGroupNode = memo(function SubsystemGroupNode({ data, selected }: NodeProps) {
  const { node, capsulePreview: preview, locale, onToggleUnfoldCapsule, onOpenCapsule } = data as CanvasFlowNodeData;
  if (!preview) return null;
  const t = TRANSLATIONS[locale];
  const zone = getNodeZone(node);
  const theme = zone && CAPSULE_ZONE_THEME[zone];
  return (
    <div className={cn("relative h-full w-full rounded-xl border-2 border-dashed border-capsule-accent/60 bg-surface/80", selected && "ring-2 ring-accent-link")}>
      <Ports sides={[Position.Top, Position.Bottom, Position.Left, Position.Right]} />
      <div className={cn("flex h-12 items-center gap-2 rounded-t-xl border-b px-3 text-xs", theme?.header ?? "border-capsule-border bg-capsule-bg text-capsule-ink")}>
        <span className={cn("size-2 shrink-0 rounded-full", theme?.dot ?? "bg-capsule-accent")} />
        <Box size={14} className="shrink-0" aria-hidden="true" />
        <strong className="truncate text-sm" title={node.title}>{node.title.replace(/^\[Capsule\]\s*/i, "")}</strong>
        <span className="rounded-full bg-surface/80 px-1.5 font-mono">v{preview.source_version}</span>
        <span className="mr-auto shrink-0">{t.moduleCount(preview.node_count)}</span>
        <div className="nodrag nopan flex shrink-0 items-center gap-1" onClick={(e) => e.stopPropagation()} onDoubleClick={(e) => e.stopPropagation()}>
          <button type="button" className="cursor-pointer rounded px-2 py-1 hover:bg-surface" onClick={() => onToggleUnfoldCapsule?.(node.id)}>{t.fold}</button>
          <button type="button" className="inline-flex cursor-pointer items-center gap-1 rounded border border-border-subtle bg-surface px-2 py-1 hover:text-accent-link" onClick={() => onOpenCapsule?.(preview.source_canvas_id)}>
            {t.openEditor}<ArrowUpRight size={12} aria-hidden="true" />
          </button>
        </div>
      </div>
    </div>
  );
});

export const SubsystemChildNode = memo(function SubsystemChildNode({ data }: NodeProps) {
  const { locale, child, sourceCanvasId, onOpenCapsuleChildNode } = data as ChildData;
  const open = () => onOpenCapsuleChildNode?.(sourceCanvasId, child.id);
  return (
    <div className="relative h-full w-full">
      <Ports sides={[Position.Left, Position.Right]} />
      <button
        type="button"
        className="nodrag nopan flex h-full w-full cursor-pointer flex-col justify-center gap-1 rounded-md border border-border-default bg-surface px-2.5 text-left shadow-xs hover:border-accent-link focus:border-accent-link focus:ring-2 focus:ring-accent-link/30"
        title={[child.title, child.content, child.primary_code_ref].filter(Boolean).join("\n")}
        onClick={(event) => {
          event.stopPropagation();
          event.currentTarget.focus();
        }}
        onKeyDown={(event) => {
          if (event.key !== "Enter" && event.key !== " ") return;
          event.preventDefault();
          event.stopPropagation();
          open();
        }}
        onDoubleClick={(event) => { event.stopPropagation(); open(); }}
      >
        <span className="flex w-full items-center gap-1.5 text-[13px] font-semibold text-ink-primary">
          <span className={cn("size-2 shrink-0 rounded-full", CHILD_DOT[child.kind])} />
          <span className="truncate">{child.title}</span>
        </span>
        <span className="line-clamp-2 w-full break-words text-[11.5px] leading-4 text-ink-secondary">
          {child.content || child.primary_code_ref || TRANSLATIONS[locale].nodeKinds[child.kind]}
        </span>
      </button>
    </div>
  );
});
