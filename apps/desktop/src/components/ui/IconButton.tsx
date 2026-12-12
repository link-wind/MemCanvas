import type { ButtonHTMLAttributes } from "react";

import { cn } from "./cn";

export interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  "aria-label": string;
  size?: "xs" | "sm" | "md";
  pill?: boolean;
  tone?: "default" | "danger";
  active?: boolean;
}

const ICON_SIZE_CLASSES = {
  xs: "h-6 w-6 min-h-6 min-w-6",
  sm: "h-8 w-8 min-h-8 min-w-8",
  md: "h-9 w-9 min-h-9 min-w-9",
} as const;

export function IconButton({
  size = "sm",
  pill = false,
  tone = "default",
  active = false,
  type = "button",
  className,
  ...props
}: IconButtonProps) {
  return (
    <button
      type={type}
      className={cn(
        "inline-flex items-center justify-center border border-transparent transition-colors duration-150 cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed",
        pill ? "rounded-full" : "rounded-sm",
        ICON_SIZE_CLASSES[size],
        tone === "danger"
          ? "bg-transparent text-ink-muted hover:border-danger-border hover:bg-danger-bg hover:text-danger-ink"
          : active
            ? "bg-surface-muted text-ink-primary"
            : "bg-transparent text-ink-muted hover:bg-surface-muted hover:text-ink-primary",
        className
      )}
      {...props}
    />
  );
}
