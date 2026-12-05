import type { ReactNode } from "react";

import { cn } from "./cn";

export interface EmptyStateProps {
  icon?: ReactNode;
  title: string;
  description?: string;
  action?: ReactNode;
  className?: string;
}

export function EmptyState({ icon, title, description, action, className }: EmptyStateProps) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center text-center px-6 py-10 text-ink-muted",
        className
      )}
    >
      {icon && (
        <div className="mb-2.5 flex h-9 w-9 items-center justify-center rounded-md bg-surface-muted text-ink-secondary">
          {icon}
        </div>
      )}
      <p className="m-0 text-xs font-medium text-ink-primary">{title}</p>
      {description && (
        <p className="m-0 mt-1 max-w-[290px] text-xs text-ink-muted leading-relaxed">
          {description}
        </p>
      )}
      {action && <div className="mt-3.5">{action}</div>}
    </div>
  );
}
