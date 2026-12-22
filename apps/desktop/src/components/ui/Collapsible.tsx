import { Collapsible as BaseCollapsible } from "@base-ui/react/collapsible";
import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "./cn";

export interface CollapsibleProps {
  title: ReactNode;
  defaultOpen?: boolean;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  trailing?: ReactNode;
  className?: string;
  children: ReactNode;
}

export function Collapsible({
  title,
  defaultOpen = false,
  open,
  onOpenChange,
  trailing,
  className,
  children,
}: CollapsibleProps) {
  return (
    <BaseCollapsible.Root
      data-slot="collapsible"
      defaultOpen={defaultOpen}
      open={open}
      onOpenChange={onOpenChange}
      className={cn("min-w-0", className)}
    >
      <div className="flex items-center gap-1">
        <BaseCollapsible.Trigger
          className={cn(
            "group flex min-w-0 flex-1 items-center gap-1.5 rounded-sm px-1.5 py-1 text-left text-xs font-medium text-ink-muted",
            "hover:bg-surface-muted hover:text-ink-primary focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-accent-link",
          )}
        >
          <ChevronRight
            size={13}
            className="shrink-0 motion-safe:transition-transform motion-safe:duration-150 group-data-[panel-open]:rotate-90"
          />
          <span className="truncate">{title}</span>
        </BaseCollapsible.Trigger>
        {trailing}
      </div>
      <BaseCollapsible.Panel className="min-w-0">{children}</BaseCollapsible.Panel>
    </BaseCollapsible.Root>
  );
}
