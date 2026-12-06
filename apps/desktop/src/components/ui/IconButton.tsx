import type { ButtonHTMLAttributes } from "react";

import { cn } from "./cn";

export interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  "aria-label": string;
  size?: "sm" | "md";
  active?: boolean;
}

export function IconButton({
  size = "sm",
  active = false,
  type = "button",
  className,
  ...props
}: IconButtonProps) {
  return (
    <button
      type={type}
      className={cn(
        "inline-flex items-center justify-center rounded-sm border border-transparent transition-colors duration-150 cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed",
        size === "sm" ? "h-8 w-8 min-h-8 min-w-8" : "h-9 w-9 min-h-9 min-w-9",
        active
          ? "bg-surface-muted text-ink-primary"
          : "bg-transparent text-ink-muted hover:bg-surface-muted hover:text-ink-primary",
        className
      )}
      {...props}
    />
  );
}
