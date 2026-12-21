import { MarkerType } from "@xyflow/react";

import type { EdgeRelation, NodeKind, NodeZone } from "../../api/types";
import { CanvasNodeCard } from "./CanvasNodeCard";
import { SubsystemChildNode, SubsystemGroupNode } from "./SubsystemNodes";
import { SmartAvoidEdge } from "./SmartAvoidEdge";

export const SECONDARY_RELATIONS = new Set<EdgeRelation>(["implements", "references", "cites"]);

export const EDGE_STYLE_MAP: Record<
  EdgeRelation,
  {
    stroke: string;
    labelInk: string;
    labelBg: string;
    dasharray?: string;
    marker?: MarkerType;
    animated?: boolean;
  }
> = {
  contradicts: {
    stroke: "var(--color-edge-contradicts)",
    labelInk: "var(--color-danger-ink)",
    labelBg: "var(--color-danger-bg)",
    dasharray: "5 3",
    marker: MarkerType.ArrowClosed,
    animated: true,
  },
  qualifies: {
    stroke: "var(--color-edge-qualifies)",
    labelInk: "var(--color-warning-ink)",
    labelBg: "var(--color-warning-bg)",
    dasharray: "6 3",
    marker: MarkerType.Arrow,
  },
  supports: {
    stroke: "var(--color-edge-supports)",
    labelInk: "var(--color-success-ink)",
    labelBg: "var(--color-success-bg)",
    marker: MarkerType.ArrowClosed,
  },
  supersedes: {
    stroke: "var(--color-edge-supersedes)",
    labelInk: "var(--color-warning-ink)",
    labelBg: "var(--color-warning-bg)",
    dasharray: "8 3 2 3",
    marker: MarkerType.ArrowClosed,
  },
  depends_on: {
    stroke: "var(--color-edge-depends)",
    labelInk: "var(--color-capsule-ink)",
    labelBg: "var(--color-capsule-bg)",
    marker: MarkerType.ArrowClosed,
  },
  implements: {
    stroke: "var(--color-edge-implements)",
    labelInk: "var(--color-artifact-ink)",
    labelBg: "var(--color-artifact-bg)",
    dasharray: "8 3",
    marker: MarkerType.ArrowClosed,
  },
  references: {
    stroke: "var(--color-edge-references)",
    labelInk: "var(--color-ink-secondary)",
    labelBg: "var(--color-surface-subtle)",
    dasharray: "4 3",
    marker: MarkerType.Arrow,
  },
  cites: {
    stroke: "var(--color-edge-cites)",
    labelInk: "var(--color-ink-secondary)",
    labelBg: "var(--color-surface-subtle)",
    dasharray: "2 3",
    marker: MarkerType.Arrow,
  },
};

export const MINIMAP_NODE_COLOR: Record<NodeKind, string> = {
  capsule: "var(--color-capsule-accent)",
  module: "var(--color-module-accent)",
  artifact: "var(--color-artifact-accent)",
  reference: "var(--color-reference-accent)",
  evidence: "var(--color-evidence-accent)",
  claim: "var(--color-claim-accent)",
  decision: "var(--color-decision-accent)",
  question: "var(--color-question-accent)",
};

export function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export const BLUEPRINT_ZONE_META: Record<
  NodeZone,
  {
    zh: string;
    zhSub: string;
    en: string;
    enSub: string;
    boxClass: string;
    inkClass: string;
    dotClass: string;
    dividerClass: string;
    foundation?: boolean;
  }
> = {
  entry: {
    zh: "入口与交互",
    zhSub: "界面 · 渠道 · 交互入口",
    en: "Entry",
    enSub: "UI · Channels · Endpoints",
    boxClass: "border-zone-entry-border bg-zone-entry-bg",
    inkClass: "text-zone-entry-ink",
    dotClass: "bg-zone-entry-accent",
    dividerClass: "border-zone-entry-border/80",
  },
  core: {
    zh: "核心架构域",
    zhSub: "主链路 · 编排 · 子系统胶囊",
    en: "Core Domain",
    enSub: "Orchestration · Capsules",
    boxClass: "border-zone-core-border bg-zone-core-bg",
    inkClass: "text-zone-core-ink",
    dotClass: "bg-zone-core-accent",
    dividerClass: "border-zone-core-border/80",
  },
  external: {
    zh: "外部源与服务",
    zhSub: "业务系统 · 模型 · 外部存储",
    en: "External Systems",
    enSub: "APIs · Models · Storage",
    boxClass: "border-zone-external-border bg-zone-external-bg",
    inkClass: "text-zone-external-ink",
    dotClass: "bg-zone-external-accent",
    dividerClass: "border-zone-external-border/80",
  },
  crosscutting: {
    zh: "横向工程基座",
    zhSub: "安全审批 · 观测追踪 · 质量门禁",
    en: "Cross-Cutting Baseline",
    enSub: "Security · Observability · Quality Gates",
    boxClass: "border-zone-cross-border border-t-2 border-t-zone-cross-accent bg-zone-cross-bg",
    inkClass: "text-zone-cross-ink",
    dotClass: "bg-zone-cross-accent",
    dividerClass: "border-zone-cross-border/80",
    foundation: true,
  },
};

export const nodeTypes = { memNode: CanvasNodeCard, subsystemGroup: SubsystemGroupNode, subsystemChild: SubsystemChildNode };
export const edgeTypes = { smartAvoid: SmartAvoidEdge };
export const MULTI_SELECT_KEYS = ["Meta", "Control", "Shift"];
export const PRO_OPTIONS = { hideAttribution: true };
