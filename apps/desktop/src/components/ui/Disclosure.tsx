import { ChevronRight } from "lucide-react";
import { useCallback, useRef, type ComponentProps, type ReactNode } from "react";

import { cn } from "./cn";

export interface DisclosureProps {
  summary: ReactNode;
  trailing?: ReactNode;
  open?: boolean;
  defaultOpen?: boolean;
  onToggle?: ComponentProps<"details">["onToggle"];
  className?: string;
  summaryClassName?: string;
  contentClassName?: string;
  children: ReactNode;
}

export function Disclosure({
  summary,
  trailing,
  open,
  defaultOpen,
  onToggle,
  className,
  summaryClassName,
  contentClassName,
  children,
}: DisclosureProps) {
  const initiallyOpen = useRef(open === undefined && defaultOpen === true);
  const setDetailsRef = useCallback((el: HTMLDetailsElement | null) => {
    if (el && initiallyOpen.current) {
      el.open = true;
      initiallyOpen.current = false;
    }
  }, []);

  return (
    <details
      ref={setDetailsRef}
      className={cn("mc-disclosure", className)}
      open={open}
      onToggle={onToggle}
    >
      <summary className={cn("flex items-center gap-1.5 cursor-pointer", summaryClassName)}>
        <ChevronRight size={13} className="mc-chevron shrink-0 text-icon-muted" aria-hidden="true" />
        {summary}
        {trailing}
      </summary>
      <div className={contentClassName}>{children}</div>
    </details>
  );
}
