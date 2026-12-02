import { Handle, Position, type NodeProps } from "@xyflow/react";
import {
  AlertTriangle,
  BookOpen,
  Box,
  CheckCircle2,
  HelpCircle,
  Lightbulb,
  Maximize2,
} from "lucide-react";

import type { CapsuleModel, NodeModel } from "../../api/types";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";

export interface CanvasFlowNodeData extends Record<string, unknown> {
  node: NodeModel;
  capsule?: CapsuleModel;
  highlighted?: boolean;
  locale: Locale;
  onExpandCapsule?: (capsuleId: string) => void;
  onOpenSourceRef?: (sourceRef: string) => void;
}

const KIND_STYLE: Record<NodeModel["kind"], { badgeClass: string; borderClass: string }> = {
  evidence: { badgeClass: "badge-evidence", borderClass: "card-evidence" },
  claim: { badgeClass: "badge-claim", borderClass: "card-claim" },
  decision: { badgeClass: "badge-decision", borderClass: "card-decision" },
  question: { badgeClass: "badge-question", borderClass: "card-question" },
  capsule: { badgeClass: "badge-capsule", borderClass: "card-capsule" },
};

function KindIcon({ kind }: { kind: NodeModel["kind"] }) {
  switch (kind) {
    case "evidence":
      return <BookOpen size={13} />;
    case "claim":
      return <Lightbulb size={13} />;
    case "decision":
      return <CheckCircle2 size={13} />;
    case "question":
      return <HelpCircle size={13} />;
    case "capsule":
      return <Box size={13} />;
  }
}

export function CanvasNodeCard({ data, selected }: NodeProps) {
  const { node, capsule, highlighted, locale, onExpandCapsule, onOpenSourceRef } =
    data as CanvasFlowNodeData;
  const t = TRANSLATIONS[locale || "zh"];
  const style = KIND_STYLE[node.kind];
  const caveatCount = capsule ? capsule.system_caveat_refs.length : 0;
  const capsuleId =
    capsule?.id ||
    (typeof node.metadata.capsule_id === "string" ? node.metadata.capsule_id : undefined);

  return (
    <div
      className={`mc-node-card ${style.borderClass} ${selected ? "is-selected" : ""} ${
        highlighted ? "is-highlighted" : ""
      }`}
    >
      <Handle type="target" position={Position.Top} className="mc-handle" />
      <div className="mc-node-header">
        <span className={`mc-kind-badge ${style.badgeClass}`}>
          <KindIcon kind={node.kind} />
          {t.nodeKinds[node.kind]}
        </span>
        {node.source_ref && (
          <button
            type="button"
            className="mc-source-pill mc-source-clickable nodrag"
            title={node.source_ref}
            onClick={(e) => {
              e.stopPropagation();
              onOpenSourceRef?.(node.source_ref!);
            }}
          >
            {node.source_ref}
          </button>
        )}
      </div>

      <div className="mc-node-title">{node.title}</div>
      {node.content && <div className="mc-node-body">{node.content}</div>}

      {node.kind === "capsule" && capsuleId && (
        <div className="mc-capsule-footer">
          {caveatCount > 0 ? (
            <span className="mc-caveat-badge" title={t.caveatTooltip}>
              <AlertTriangle size={12} />
              {t.caveatCount(caveatCount)}
            </span>
          ) : (
            <span className="mc-clean-badge">{t.contractClean}</span>
          )}
          <button
            type="button"
            className="mc-expand-btn nodrag"
            onClick={(e) => {
              e.stopPropagation();
              onExpandCapsule?.(capsuleId);
            }}
          >
            <Maximize2 size={12} />
            {t.expandBtn}
          </button>
        </div>
      )}
      <Handle type="source" position={Position.Bottom} className="mc-handle" />
    </div>
  );
}
