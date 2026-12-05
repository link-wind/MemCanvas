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
        size === "sm" ? "h-7 w-7 min-h-7 min-w-7" : "h-8 w-8 min-h-8 min-w-8",
        active
          ? "bg-surface-muted text-ink-primary"
          : "bg-transparent text-ink-muted hover:bg-surface-muted hover:text-ink-primary",
        className
      )}
      {...props}
    />
  );
}
