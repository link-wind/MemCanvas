import type { InputHTMLAttributes, TextareaHTMLAttributes } from "react";

import { cn } from "./cn";

export type InputFieldSize = "xs" | "sm" | "md";

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  fieldSize?: InputFieldSize;
}

const FIELD_BASE =
  "rounded-sm border border-border-default bg-surface-subtle text-ink-primary placeholder:text-ink-placeholder transition-colors duration-150 focus:bg-surface focus:border-border-interactive focus:outline-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-interactive/30";

const INPUT_SIZE_CLASSES: Record<InputFieldSize, string> = {
  xs: "h-7 px-2 text-xs",
  sm: "h-8 px-2.5 text-xs",
  md: "h-9 px-3 text-[13.5px]",
};

export function Input({ fieldSize = "md", className, ...props }: InputProps) {
  const hasExplicitWidth = /\b(?:!)?w-/.test(className ?? "");
  return (
    <input
      className={cn(!hasExplicitWidth && "w-full", FIELD_BASE, INPUT_SIZE_CLASSES[fieldSize], className)}
      {...props}
    />
  );
}

export function Textarea({ className, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const hasExplicitWidth = /\b(?:!)?w-/.test(className ?? "");
  return (
    <textarea
      className={cn(
        !hasExplicitWidth && "w-full",
        FIELD_BASE,
        "px-2.5 py-2 text-[13.5px] leading-relaxed resize-y",
        className
      )}
      {...props}
    />
  );
}
