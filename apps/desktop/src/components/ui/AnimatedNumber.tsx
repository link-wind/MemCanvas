import NumberFlow from "@number-flow/react";

import { cn } from "./cn";
import { prefersReducedMotion } from "./theme";

export interface AnimatedNumberProps {
  value: number;
  prefix?: string;
  suffix?: string;
  className?: string;
}

function canUseNumberFlow(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof customElements !== "undefined" &&
    typeof HTMLElement !== "undefined" &&
    typeof HTMLElement.prototype.attachInternals === "function" &&
    !prefersReducedMotion()
  );
}

/**
 * Rolling numeric counter powered by @number-flow/react.
 * Automatically falls back to static tabular numerals when reduced motion is active
 * or in headless DOM test runtimes without ElementInternals.
 */
export function AnimatedNumber({ value, prefix, suffix, className }: AnimatedNumberProps) {
  if (!canUseNumberFlow()) {
    return (
      <span className={cn("mc-tabular", className)}>
        {prefix}
        {Number.isFinite(value) ? value.toLocaleString() : value}
        {suffix}
      </span>
    );
  }

  return (
    <NumberFlow
      value={value}
      prefix={prefix}
      suffix={suffix}
      respectMotionPreference
      className={cn("mc-tabular", className)}
    />
  );
}
