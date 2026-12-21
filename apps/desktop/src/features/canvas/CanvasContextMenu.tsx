import { isCanvasVisible } from "../../stores/useWorkspaceStore";
import { motion } from "motion/react";
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";

import { cn, FAST_TRANSITION, SPRING_SNAPPY } from "../../components/ui";

export interface ContextMenuItem {
  id: string;
  label: string;
  icon?: ReactNode;
  shortcut?: string;
  tone?: "default" | "danger";
  disabled?: boolean;
  dividerBefore?: boolean;
  onSelect: () => void;
}

interface CanvasContextMenuProps {
  x: number;
  y: number;
  ariaLabel: string;
  items: ContextMenuItem[];
  onClose: () => void;
}

export function CanvasContextMenu({
  x,
  y,
  ariaLabel,
  items,
  onClose,
}: CanvasContextMenuProps) {
  const menuRef = useRef<HTMLDivElement | null>(null);
  const [pos, setPos] = useState({ left: x, top: y });

  useLayoutEffect(() => {
    const el = menuRef.current;
    const width = el?.offsetWidth ?? 210;
    const height = el?.offsetHeight ?? Math.min(items.length * 34 + 12, 320);
    const left = Math.max(8, Math.min(x, window.innerWidth - width - 8));
    const top = Math.max(8, Math.min(y, window.innerHeight - height - 8));
    setPos({ left, top });
    el?.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus({ preventScroll: true });
  }, [x, y, items.length]);

  useEffect(() => {
    const onPointerDown = (e: PointerEvent) => {
      if (menuRef.current?.contains(e.target as Node)) return;
      onClose();
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (!isCanvasVisible()) return;
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        onClose();
      }
    };
    const onBlur = () => onClose();
    window.addEventListener("pointerdown", onPointerDown, true);
    window.addEventListener("keydown", onKeyDown, true);
    window.addEventListener("blur", onBlur);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown, true);
      window.removeEventListener("keydown", onKeyDown, true);
      window.removeEventListener("blur", onBlur);
    };
  }, [onClose]);

  const handleMenuKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) return;
    const buttons = Array.from(
      menuRef.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? []
    );
    if (!buttons.length) return;
    const idx = buttons.indexOf(document.activeElement as HTMLButtonElement);
    let next = 0;
    if (e.key === "Home") next = 0;
    else if (e.key === "End") next = buttons.length - 1;
    else if (e.key === "ArrowDown") next = idx < 0 ? 0 : (idx + 1) % buttons.length;
    else if (e.key === "ArrowUp") next = idx < 0 ? buttons.length - 1 : (idx - 1 + buttons.length) % buttons.length;
    e.preventDefault();
    buttons[next]?.focus({ preventScroll: true });
  };

  return (
    <motion.div
      ref={menuRef}
      role="menu"
      aria-label={ariaLabel}
      data-mc-overlay="true"
      initial={{ opacity: 0, scale: 0.96, y: -4 }}
      animate={{ opacity: 1, scale: 1, y: 0 }}
      transition={{ ...SPRING_SNAPPY, opacity: FAST_TRANSITION }}
      onKeyDown={handleMenuKeyDown}
      onContextMenu={(e) => e.preventDefault()}
      style={{ position: "fixed", left: pos.left, top: pos.top, zIndex: 80 }}
      className="min-w-[196px] rounded-md border border-border-default bg-surface p-1 shadow-md"
    >
      {items.map((item) => (
        <div key={item.id}>
          {item.dividerBefore && <hr className="my-1 border-0 border-t border-border-subtle" />}
          <button
            type="button"
            role="menuitem"
            disabled={item.disabled}
            onClick={() => {
              onClose();
              item.onSelect();
            }}
            className={cn(
              "flex w-full items-center justify-between gap-3 rounded-sm px-2.5 py-1.5 text-left text-[13px] font-medium transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed",
              item.tone === "danger"
                ? "text-danger-ink hover:bg-danger-bg"
                : "text-ink-primary hover:bg-surface-muted"
            )}
          >
            <span className="inline-flex min-w-0 items-center gap-2">
              {item.icon && (
                <span
                  className={cn(
                    "shrink-0",
                    item.tone === "danger" ? "text-danger-ink" : "text-ink-muted"
                  )}
                >
                  {item.icon}
                </span>
              )}
              <span className="truncate">{item.label}</span>
            </span>
            {item.shortcut && (
              <kbd className="shrink-0 font-mono text-[11px] font-normal text-ink-muted">
                {item.shortcut}
              </kbd>
            )}
          </button>
        </div>
      ))}
    </motion.div>
  );
}
