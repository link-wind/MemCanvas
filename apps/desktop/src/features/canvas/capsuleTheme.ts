import type { CapsulePreviewNode, NodeKind, NodeZone } from "../../api/types";

export const CAPSULE_ZONE_THEME: Record<NodeZone, { header: string; accentLeft: string; dot: string }> = {
  entry: {
    header: "bg-zone-entry-bg text-zone-entry-ink border-zone-entry-border",
    accentLeft: "border-l-zone-entry-accent",
    dot: "bg-zone-entry-accent",
  },
  core: {
    header: "bg-zone-core-bg text-zone-core-ink border-zone-core-border",
    accentLeft: "border-l-zone-core-accent",
    dot: "bg-zone-core-accent",
  },
  external: {
    header: "bg-zone-external-bg text-zone-external-ink border-zone-external-border",
    accentLeft: "border-l-zone-external-accent",
    dot: "bg-zone-external-accent",
  },
  crosscutting: {
    header: "bg-zone-cross-bg text-zone-cross-ink border-zone-cross-border",
    accentLeft: "border-l-zone-cross-accent",
    dot: "bg-zone-cross-accent",
  },
};

export const CHILD_DOT: Record<NodeKind, string> = {
  module: "bg-module-accent",
  capsule: "bg-capsule-accent",
  artifact: "bg-artifact-accent",
  decision: "bg-warning-accent",
  evidence: "bg-success-accent",
  reference: "bg-ink-muted",
  claim: "bg-claim-accent",
  question: "bg-question-accent",
};

export function previewPriority(node: CapsulePreviewNode) {
  if (node.exported) return 0;
  if (node.kind === "module" || node.kind === "capsule" || node.kind === "artifact") return 1;
  return node.kind === "decision" ? 2 : 3;
}
