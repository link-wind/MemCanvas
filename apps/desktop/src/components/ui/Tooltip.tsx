import { Tooltip as BaseTooltip } from "@base-ui/react/tooltip";
import type { ReactElement, ReactNode } from "react";

export function TooltipProvider({ children }: { children: ReactNode }) {
  return (
    <BaseTooltip.Provider delay={450} closeDelay={80}>
      {children}
    </BaseTooltip.Provider>
  );
}

export function Tooltip({ children, content }: { children: ReactElement; content: ReactNode }) {
  return (
    <BaseTooltip.Root>
      <BaseTooltip.Trigger render={children} />
      <BaseTooltip.Portal>
        <BaseTooltip.Positioner side="top" sideOffset={6} collisionPadding={8} className="z-50">
          <BaseTooltip.Popup role="tooltip" className="mc-glass-popover max-w-64 rounded-lg px-2.5 py-1.5 text-xs text-ink-primary">
            {content}
          </BaseTooltip.Popup>
        </BaseTooltip.Positioner>
      </BaseTooltip.Portal>
    </BaseTooltip.Root>
  );
}
