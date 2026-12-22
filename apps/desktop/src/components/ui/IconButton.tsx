import { cva, type VariantProps } from "class-variance-authority";
import type { ButtonHTMLAttributes } from "react";

import { cn } from "./cn";

export const iconButtonVariants = cva(
  "inline-flex items-center justify-center border border-transparent transition-colors duration-150 cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-link",
  {
    variants: {
      size: {
        xs: "h-6 w-6 min-h-6 min-w-6",
        sm: "h-8 w-8 min-h-8 min-w-8",
        md: "h-9 w-9 min-h-9 min-w-9",
      },
      pill: {
        true: "rounded-full",
        false: "rounded-sm",
      },
      tone: {
        default: "bg-transparent text-ink-muted hover:bg-surface-muted hover:text-ink-primary",
        danger: "bg-transparent text-ink-muted hover:border-danger-border hover:bg-danger-bg hover:text-danger-ink",
      },
      active: {
        true: "bg-surface-muted text-ink-primary",
        false: "",
      },
    },
    compoundVariants: [
      {
        tone: "danger",
        active: true,
        className: "bg-danger-bg text-danger-ink border-danger-border",
      },
    ],
    defaultVariants: {
      size: "sm",
      pill: false,
      tone: "default",
      active: false,
    },
  },
);

export interface IconButtonProps
  extends ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof iconButtonVariants> {
  "aria-label": string;
}

export function IconButton({
  size,
  pill,
  tone,
  active,
  type = "button",
  className,
  ...props
}: IconButtonProps) {
  return (
    <button
      data-slot="icon-button"
      type={type}
      className={cn(iconButtonVariants({ size, pill, tone, active }), className)}
      {...props}
    />
  );
}
