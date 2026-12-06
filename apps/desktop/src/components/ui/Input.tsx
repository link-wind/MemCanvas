import type { InputHTMLAttributes, SelectHTMLAttributes, TextareaHTMLAttributes } from "react";

import { cn } from "./cn";

const FIELD_BASE =
  "w-full rounded-sm border border-border-default bg-surface-subtle text-ink-primary placeholder:text-ink-faint text-[13.5px] transition-colors duration-150 focus:bg-surface focus:border-accent-link";

export function Input({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={cn(FIELD_BASE, "h-9 px-3", className)} {...props} />;
}

export function Textarea({ className, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <textarea
      className={cn(FIELD_BASE, "px-2.5 py-2 leading-relaxed resize-y", className)}
      {...props}
    />
  );
}

export function Select({ className, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className={cn(FIELD_BASE, "h-8 px-2 cursor-pointer", className)} {...props} />;
}
