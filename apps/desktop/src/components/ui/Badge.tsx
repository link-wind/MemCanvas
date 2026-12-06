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
  | "warning"
  | "success";

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  tone?: BadgeTone;
  pill?: boolean;
}

const TONE_CLASSES: Record<BadgeTone, string> = {
  neutral: "bg-surface-muted text-ink-secondary border-transparent",
  module: "bg-module-bg text-module-ink border-transparent",
  artifact: "bg-artifact-bg text-artifact-ink border-transparent",
  reference: "bg-reference-bg text-reference-ink border-transparent",
  evidence: "bg-evidence-bg text-evidence-ink border-transparent",
  claim: "bg-claim-bg text-claim-ink border-transparent",
  decision: "bg-decision-bg text-decision-ink border-transparent",
  question: "bg-question-bg text-question-ink border-transparent",
  capsule: "bg-capsule-bg text-capsule-ink border-capsule-border",
  danger: "bg-danger-bg text-danger-ink border-danger-border",
  warning: "bg-warning-bg text-warning-ink border-warning-border",
  success: "bg-success-bg text-success-ink border-success-border",
};

export function Badge({ tone = "neutral", pill = false, className, ...props }: BadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 border px-1.5 py-0.5 text-[11px] leading-4 font-semibold whitespace-nowrap",
        pill ? "rounded-full px-2" : "rounded-sm",
        TONE_CLASSES[tone],
        className
      )}
      {...props}
    />
  );
}
