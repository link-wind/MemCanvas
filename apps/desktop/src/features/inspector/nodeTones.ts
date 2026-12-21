import type { EdgeRelation, NodeProgress } from "../../api/types";
import { type BadgeTone } from "../../components/ui";

export const EDGE_TONE: Record<EdgeRelation, BadgeTone> = {
  contradicts: "danger",
  qualifies: "warning",
  supersedes: "warning",
  supports: "success",
  implements: "artifact",
  references: "reference",
  depends_on: "capsule",
  cites: "neutral",
};

export const PROGRESS_DOT: Record<NodeProgress, string> = {
  planned: "bg-border-interactive",
  building: "bg-module-accent",
  verified: "bg-success-accent",
  blocked: "bg-blocked-accent",
  stale: "bg-danger-accent",
};
