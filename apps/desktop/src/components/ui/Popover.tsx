import { Popover as BasePopover } from "@base-ui/react/popover";
import type { ReactElement, ReactNode } from "react";
import { cn } from "./cn";

export interface PopoverProps {
  open?: boolean;
  onOpenChange?: BasePopover.Root.Props["onOpenChange"];
  trigger?: ReactElement;
  anchor?: BasePopover.Positioner.Props["anchor"];
  collisionPadding?: BasePopover.Positioner.Props["collisionPadding"];
  initialFocus?: BasePopover.Popup.Props["initialFocus"];
  finalFocus?: BasePopover.Popup.Props["finalFocus"];
  role?: BasePopover.Popup.Props["role"];
  children: ReactNode;
  side?: "top" | "bottom" | "left" | "right";
  align?: "start" | "center" | "end";
  sideOffset?: number;
  positionerClassName?: string;
  className?: string;
}

export function Popover({
  open,
  onOpenChange,
  trigger,
  anchor,
  collisionPadding = 8,
  initialFocus,
  finalFocus,
  role,
  children,
  side = "top",
  align = "end",
  sideOffset = 6,
  positionerClassName,
  className,
}: PopoverProps) {
  return (
    <BasePopover.Root open={open} onOpenChange={onOpenChange}>
      {trigger && <BasePopover.Trigger render={trigger} />}
      <BasePopover.Portal>
        <BasePopover.Positioner
          anchor={anchor}
          collisionPadding={collisionPadding}
          collisionAvoidance={anchor ? { side: "none", align: "shift" } : undefined}
          side={side}
          align={align}
          sideOffset={sideOffset}
          className={cn("z-50", positionerClassName)}
        >
          <BasePopover.Popup
            data-slot="popover"
            role={role}
            initialFocus={initialFocus}
            finalFocus={finalFocus}
            className={cn("mc-glass-popover rounded-xl p-2.5 text-[13px] outline-none", className)}
          >
            {children}
          </BasePopover.Popup>
        </BasePopover.Positioner>
      </BasePopover.Portal>
    </BasePopover.Root>
  );
}
