import { Tooltip as BaseTooltip } from "@base-ui/react/tooltip";
import type { ReactNode } from "react";

export function SharedTooltipProvider({ children }: { children: ReactNode }) {
  return (
    <BaseTooltip.Provider delay={300} closeDelay={80}>
      {children}
    </BaseTooltip.Provider>
  );
}
