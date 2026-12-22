import { cva, type VariantProps } from "class-variance-authority";
import type { HTMLAttributes } from "react";

import { cn } from "./cn";

export const badgeVariants = cva(
  "inline-flex items-center gap-1 border px-2 py-0.5 text-[11.5px] leading-4 font-medium",
  {
    variants: {
      tone: {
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
      },
      pill: {
        true: "rounded-full px-2.5",
        false: "rounded-sm",
      },
      wrap: {
        true: "max-w-full whitespace-normal break-words text-left",
        false: "whitespace-nowrap",
      },
    },
    defaultVariants: {
      tone: "neutral",
      pill: false,
      wrap: false,
    },
  },
);

export type BadgeTone = NonNullable<VariantProps<typeof badgeVariants>["tone"]>;

export interface BadgeProps
  extends HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ tone, pill, wrap, className, ...props }: BadgeProps) {
  return (
    <span
      data-slot="badge"
      className={cn(badgeVariants({ tone, pill, wrap }), className)}
      {...props}
    />
  );
}
