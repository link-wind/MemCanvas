import type { ButtonHTMLAttributes } from "react";

import { cn } from "./cn";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";
export type ButtonSize = "sm" | "md";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    "bg-accent-primary text-white border border-transparent hover:bg-accent-primary-hover shadow-xs",
  secondary:
    "bg-surface text-ink-primary border border-border-default hover:bg-surface-subtle hover:border-border-strong shadow-xs disabled:bg-surface-subtle disabled:text-ink-faint disabled:border-border-subtle disabled:shadow-none",
  ghost:
    "bg-transparent text-ink-secondary border border-transparent hover:bg-surface-muted hover:text-ink-primary",
  danger:
    "bg-danger-bg text-danger-ink border border-danger-border hover:bg-[#fee2e2]",
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: "h-8 min-h-8 px-3 text-[13px] gap-1.5",
  md: "h-9 min-h-9 px-3.5 text-sm gap-2",
};

export function Button({
  variant = "secondary",
  size = "md",
  type = "button",
  className,
  ...props
}: ButtonProps) {
  return (
    <button
      type={type}
      className={cn(
        "inline-flex items-center justify-center rounded-sm font-medium whitespace-nowrap select-none cursor-pointer transition-colors duration-150 disabled:opacity-45 disabled:cursor-not-allowed",
        VARIANT_CLASSES[variant],
        SIZE_CLASSES[size],
        className
      )}
      {...props}
    />
  );
}
