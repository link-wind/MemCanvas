import { cva, type VariantProps } from "class-variance-authority";
import type { ButtonHTMLAttributes } from "react";

import { cn } from "./cn";

export const buttonVariants = cva(
  "inline-flex items-center justify-center font-medium whitespace-nowrap select-none cursor-pointer transition-colors duration-150 disabled:opacity-45 disabled:cursor-not-allowed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-link",
  {
    variants: {
      variant: {
        primary:
          "bg-accent-primary text-accent-primary-ink border border-transparent hover:bg-accent-primary-hover shadow-xs",
        secondary:
          "bg-surface text-ink-primary border border-border-default hover:bg-surface-subtle hover:border-border-strong shadow-xs disabled:bg-surface-subtle disabled:text-ink-muted disabled:border-border-subtle disabled:shadow-none",
        ghost:
          "bg-transparent text-ink-secondary border border-transparent hover:bg-surface-muted hover:text-ink-primary",
        danger:
          "bg-danger-bg text-danger-ink border border-danger-border hover:bg-danger-bg-hover",
      },
      size: {
        xs: "h-7 min-h-7 px-2.5 text-xs gap-1",
        sm: "h-8 min-h-8 px-3 text-[13px] gap-1.5",
        md: "h-9 min-h-9 px-3.5 text-[14px] gap-2",
      },
      pill: {
        true: "rounded-full",
        false: "rounded-sm",
      },
    },
    defaultVariants: {
      variant: "secondary",
      size: "md",
      pill: false,
    },
  },
);

export type ButtonVariant = NonNullable<VariantProps<typeof buttonVariants>["variant"]>;
export type ButtonSize = NonNullable<VariantProps<typeof buttonVariants>["size"]>;

export interface ButtonProps
  extends ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {}

export function Button({
  variant,
  size,
  pill,
  type = "button",
  className,
  ...props
}: ButtonProps) {
  return (
    <button
      data-slot="button"
      type={type}
      className={cn(buttonVariants({ variant, size, pill }), className)}
      {...props}
    />
  );
}
