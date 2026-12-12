import type { HTMLAttributes } from "react";

import { cn } from "./cn";

export type BadgeTone =
  | "neutral"
  | "module"
  | "artifact"
  | "reference"
  | "evidence"
  | "claim"
  | "decision"
  | "question"
  | "capsule"
  | "danger"
  | "blocked"
  | "warning"
  | "success"
  | "info";

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  tone?: BadgeTone;
  pill?: boolean;
  wrap?: boolean;
}

const TONE_CLASSES: Record<BadgeTone, string> = {
  neutral: "bg-surface-muted text-ink-secondary border-border-subtle",
  module: "bg-module-bg text-module-ink border-module-border/75",
  artifact: "bg-artifact-bg text-artifact-ink border-artifact-border/75",
  reference: "bg-reference-bg text-reference-ink border-reference-border/75",
  evidence: "bg-evidence-bg text-evidence-ink border-evidence-border/75",
  claim: "bg-claim-bg text-claim-ink border-claim-border/75",
  decision: "bg-decision-bg text-decision-ink border-decision-border/75",
  question: "bg-question-bg text-question-ink border-question-border/75",
  capsule: "bg-capsule-bg text-capsule-ink border-capsule-border",
  danger: "bg-danger-bg text-danger-ink border-danger-border",
  blocked: "bg-blocked-bg text-blocked-ink border-blocked-border",
  warning: "bg-warning-bg text-warning-ink border-warning-border",
  success: "bg-success-bg text-success-ink border-success-border",
  info: "bg-info-bg text-info-ink border-info-border",
};

export function Badge({ tone = "neutral", pill = false, wrap = false, className, ...props }: BadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 border px-2 py-0.5 text-[11.5px] leading-4 font-medium",
        wrap ? "max-w-full whitespace-normal break-words text-left" : "whitespace-nowrap",
        pill ? "rounded-full px-2.5" : "rounded-sm",
        TONE_CLASSES[tone],
        className
      )}
      {...props}
    />
  );
}
