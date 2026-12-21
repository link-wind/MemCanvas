import { ContextMenu } from "@base-ui/react/context-menu";
import { Tooltip } from "@base-ui/react/tooltip";
import { useRef, useState, type ReactElement, type ReactNode } from "react";
import { isImeComposing } from "./keyboard";

// Adapted from shadcn/ui base-mira context-menu & tooltip (MIT).
// Keep portals in the native modal's top layer. See DESIGN_SYSTEM.md.
export type Action = { label: string; disabled?: boolean; run: () => void };

export function ActionMenu({ trigger, items }: { trigger: ReactElement; items: Action[] }) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const popup = useRef<HTMLDivElement>(null);
  return (
    <ContextMenu.Root>
      <ContextMenu.Trigger
        render={trigger}
        ref={setAnchor}
        onKeyDown={(event) => {
          if (isImeComposing(event)) return;
          if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) {
            event.preventDefault();
            const rect = event.currentTarget.getBoundingClientRect();
            event.currentTarget.dispatchEvent(
              new MouseEvent("contextmenu", {
                bubbles: true,
                cancelable: true,
                clientX: rect.left + 24,
                clientY: rect.bottom,
                button: 2,
              }),
            );
            requestAnimationFrame(() => {
              popup.current?.querySelector<HTMLElement>('[role="menuitem"]:not([data-disabled])')?.focus();
            });
          }
        }}
      />
      <ContextMenu.Portal container={anchor?.closest<HTMLElement>("dialog, [data-overlay-root]") ?? undefined}>
        <ContextMenu.Positioner className="z-[150]" collisionPadding={8}>
          <ContextMenu.Popup
            ref={popup}
            finalFocus={anchor ? () => anchor : true}
            className="min-w-40 rounded-lg border border-border-subtle bg-surface p-1 text-[13px] text-ink-primary shadow-lg outline-none"
          >
            {items.map((item) => (
              <ContextMenu.Item
                key={item.label}
                disabled={item.disabled}
                onClick={item.run}
                className="cursor-default rounded-md px-3 py-1.5 outline-none data-[highlighted]:bg-surface-active data-[disabled]:opacity-50"
              >
                {item.label}
              </ContextMenu.Item>
            ))}
          </ContextMenu.Popup>
        </ContextMenu.Positioner>
      </ContextMenu.Portal>
    </ContextMenu.Root>
  );
}

export function Hint({ label, children }: { label: ReactNode; children: ReactElement }) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  return (
    <Tooltip.Root>
      <Tooltip.Trigger ref={setAnchor} render={children} delay={400} />
      <Tooltip.Portal container={anchor?.closest<HTMLElement>("dialog, [data-overlay-root]") ?? undefined}>
        <Tooltip.Positioner className="z-[151]" sideOffset={6}>
          <Tooltip.Popup className="rounded-md bg-ink-primary px-2 py-1 text-xs text-surface shadow-md">
            {label}
          </Tooltip.Popup>
        </Tooltip.Positioner>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}
