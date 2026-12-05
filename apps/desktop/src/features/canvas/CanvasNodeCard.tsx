import { Handle, Position, type NodeProps } from "@xyflow/react";
import {
  AlertTriangle,
  BookOpen,
  Box,
  Check,
  CheckCircle2,
  HelpCircle,
  Lightbulb,
  Maximize2,
} from "lucide-react";

import type { CapsuleModel, NodeModel } from "../../api/types";
import { Badge, Button, cn } from "../../components/ui";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";

export type NodeImpactRole = "none" | "source" | "hit" | "dimmed";

export interface CanvasFlowNodeData extends Record<string, unknown> {
  node: NodeModel;
  capsule?: CapsuleModel;
  highlighted?: boolean;
  impactRole?: NodeImpactRole;
  isLinkSource?: boolean;
  isLinkTarget?: boolean;
  locale: Locale;
  onExpandCapsule?: (capsuleId: string) => void;
  onOpenSourceRef?: (sourceRef: string) => void;
}

const TOP_BAR_CLASSES: Record<NodeModel["kind"], string> = {
  evidence: "border-t-[2.5px] border-t-evidence-accent",
  claim: "border-t-[2.5px] border-t-claim-accent",
  decision: "border-t-[2.5px] border-t-decision-accent",
  question: "border-t-[2.5px] border-t-question-accent",
  capsule: "border-capsule-border bg-gradient-to-b from-[#fafbff] to-surface",
};

function KindIcon({ kind }: { kind: NodeModel["kind"] }) {
  switch (kind) {
    case "evidence":
      return <BookOpen size={12} aria-hidden="true" />;
    case "claim":
      return <Lightbulb size={12} aria-hidden="true" />;
    case "decision":
      return <CheckCircle2 size={12} aria-hidden="true" />;
    case "question":
      return <HelpCircle size={12} aria-hidden="true" />;
    case "capsule":
      return <Box size={12} aria-hidden="true" />;
  }
}

export function CanvasNodeCard({ data, selected }: NodeProps) {
  const {
    node,
    capsule,
    highlighted,
    impactRole = "none",
    isLinkSource,
    isLinkTarget,
    locale,
    onExpandCapsule,
    onOpenSourceRef,
  } = data as CanvasFlowNodeData;
  const t = TRANSLATIONS[locale || "zh"];
  const caveatCount = capsule ? capsule.system_caveat_refs.length : 0;
  const capsuleId =
    capsule?.id ||
    (typeof node.metadata.capsule_id === "string" ? node.metadata.capsule_id : undefined);
  const isCapsule = node.kind === "capsule";

  return (
    <div
      className={cn(
        "rounded-md border bg-surface p-3 text-ink-primary shadow-xs transition-[border-color,box-shadow,opacity] duration-150",
        isCapsule ? "w-[296px]" : "w-[264px]",
        isCapsule ? TOP_BAR_CLASSES.capsule : cn("border-border-default", TOP_BAR_CLASSES[node.kind]),
        selected &&
          impactRole === "none" &&
          "border-accent-link shadow-[0_0_0_3px_rgba(37,99,235,0.12),0_4px_12px_rgba(17,24,39,0.06)]",
        highlighted &&
          !selected &&
          impactRole === "none" &&
          "border-accent-link shadow-[0_0_0_2px_rgba(37,99,235,0.16)]",
        isLinkSource && "border-accent-primary shadow-[0_0_0_3px_rgba(17,24,39,0.14)]",
        isLinkTarget && "cursor-crosshair hover:border-accent-link",
        impactRole === "source" &&
          "border-danger-ink shadow-[0_0_0_3px_rgba(220,38,38,0.16),0_4px_12px_rgba(220,38,38,0.08)]",
        impactRole === "hit" &&
          "border-question-accent shadow-[0_0_0_3px_rgba(217,119,6,0.18),0_4px_12px_rgba(217,119,6,0.08)]",
        impactRole === "dimmed" && "opacity-30"
      )}
    >
      <Handle id="top-tgt" type="target" position={Position.Top} className="mc-flow-handle" />
      <Handle
        id="top-src"
        type="source"
        position={Position.Top}
        className="mc-flow-handle opacity-0"
      />

      <div className="mb-2 flex items-center justify-between gap-2">
        <Badge tone={node.kind}>
          <KindIcon kind={node.kind} />
          <span>
            {isCapsule && capsule
              ? `${t.nodeKinds.capsule} · v${capsule.source_version}`
              : t.nodeKinds[node.kind]}
          </span>
        </Badge>

        {node.source_ref ? (
          <button
            type="button"
            className="nodrag max-w-[132px] truncate rounded-sm bg-surface-muted px-1.5 py-0.5 font-mono text-[11px] text-ink-secondary transition-colors hover:bg-evidence-bg hover:text-accent-link cursor-pointer"
            title={node.source_ref}
            onClick={(e) => {
              e.stopPropagation();
              onOpenSourceRef?.(node.source_ref!);
            }}
          >
            {node.source_ref}
          </button>
        ) : (
          <span className="truncate font-mono text-[11px] text-ink-faint">{node.id}</span>
        )}
      </div>

      <div className="text-[13px] font-semibold leading-snug text-ink-primary">{node.title}</div>

      {node.content && (
        <p className="m-0 mt-1 line-clamp-3 whitespace-pre-line text-xs leading-relaxed text-ink-secondary">
          {node.content}
        </p>
      )}

      {isCapsule && capsuleId && (
        <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-border-subtle pt-2">
          {caveatCount > 0 ? (
            <Badge tone="warning" pill title={t.caveatTooltip} className="mc-tabular">
              <AlertTriangle size={11} aria-hidden="true" />
              {t.caveatCount(caveatCount)}
            </Badge>
          ) : (
            <Badge tone="success" pill>
              <Check size={11} aria-hidden="true" />
              {t.contractClean}
            </Badge>
          )}
          <Button
            variant="primary"
            size="sm"
            className="nodrag h-6 min-h-6 px-2 text-[11px]"
            onClick={(e) => {
              e.stopPropagation();
              onExpandCapsule?.(capsuleId);
            }}
          >
            <Maximize2 size={11} aria-hidden="true" />
            {t.expandBtn}
          </Button>
        </div>
      )}

      <Handle id="bottom-src" type="source" position={Position.Bottom} className="mc-flow-handle" />
      <Handle
        id="bottom-tgt"
        type="target"
        position={Position.Bottom}
        className="mc-flow-handle opacity-0"
      />
    </div>
  );
}
