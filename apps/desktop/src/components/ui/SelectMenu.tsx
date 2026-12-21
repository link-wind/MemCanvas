import { Check, ChevronDown } from "lucide-react";
import {
  type ReactNode,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";

import { cn } from "./cn";

export interface SelectMenuOption<T extends string = string> {
  value: T;
  label: string;
  description?: string;
  icon?: ReactNode;
  trailing?: ReactNode;
  dividerBefore?: boolean;
  disabled?: boolean;
}

export interface SelectMenuProps<T extends string = string> {
  value?: T;
  options: Array<SelectMenuOption<T>>;
  onSelect: (value: T) => void;
  placeholder?: string;
  ariaLabel: string;
  triggerLabel?: ReactNode;
  leadingIcon?: ReactNode;
  align?: "start" | "end";
  placement?: "bottom" | "top";
  size?: "xs" | "sm";
  variant?: "subtle" | "ghost" | "outline";
  showCheckmark?: boolean;
  showChevron?: boolean;
  className?: string;
  menuClassName?: string;
}

/**
 * Unified custom dropdown / action menu replacing all native browser <select> elements.
 * Supports viewport-aware edge flipping (top/bottom + horizontal clamping), Arrow/Home/End/Esc
 * keyboard navigation, and focus restoration to its trigger.
 */
export function SelectMenu<T extends string = string>({
  value,
  options,
  onSelect,
  placeholder,
  ariaLabel,
  triggerLabel,
  leadingIcon,
  align = "start",
  placement = "bottom",
  size = "sm",
  variant = "outline",
  showCheckmark = true,
  showChevron = true,
  className,
  menuClassName,
}: SelectMenuProps<T>) {
  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState<{ top: number; left: number; minWidth: number }>({
    top: 0,
    left: 0,
    minWidth: 160,
  });
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const menuId = useId();
  const triggerId = useId();

  const activeOption = options.find((o) => o.value === value);

  const reposition = useCallback(() => {
    const trigger = triggerRef.current;
    const menu = menuRef.current;
    if (!trigger) return;
    const rect = trigger.getBoundingClientRect();
    const menuWidth = Math.max(menu?.offsetWidth ?? 180, rect.width, 168);
    const menuHeight = menu?.offsetHeight ?? Math.min(options.length * 32 + 12, 260);
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const gap = 5;

    let left = align === "end" ? rect.right - menuWidth : rect.left;
    left = Math.max(8, Math.min(left, vw - menuWidth - 8));

    const fitsBelow = rect.bottom + gap + menuHeight <= vh - 8;
    const fitsAbove = rect.top - gap - menuHeight >= 8;
    let top: number;
    if (placement === "top") {
      top = fitsAbove || !fitsBelow ? Math.max(8, rect.top - gap - menuHeight) : rect.bottom + gap;
    } else {
      top = fitsBelow || !fitsAbove ? rect.bottom + gap : Math.max(8, rect.top - gap - menuHeight);
    }

    setCoords({ top, left, minWidth: Math.max(rect.width, 168) });
  }, [align, placement, options.length]);

  const focusMenuItem = useCallback(() => {
    requestAnimationFrame(() => {
      const container = menuRef.current;
      if (!container) return;
      const target =
        container.querySelector<HTMLButtonElement>("button[aria-checked='true']:not(:disabled)") ??
        container.querySelector<HTMLButtonElement>("button:not(:disabled)");
      if (target) {
        target.scrollIntoView?.({ block: "nearest" });
        target.focus({ preventScroll: true });
      }
    });
  }, []);

  useLayoutEffect(() => {
    if (!open) return;
    reposition();
    focusMenuItem();
  }, [open, reposition, focusMenuItem]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as Node | null;
      if (triggerRef.current?.contains(target) || menuRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    const onViewportChange = () => reposition();
    window.addEventListener("pointerdown", onPointerDown, true);
    window.addEventListener("keydown", onKeyDown, true);
    window.addEventListener("resize", onViewportChange);
    window.addEventListener("scroll", onViewportChange, true);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown, true);
      window.removeEventListener("keydown", onKeyDown, true);
      window.removeEventListener("resize", onViewportChange);
      window.removeEventListener("scroll", onViewportChange, true);
    };
  }, [open, reposition]);

  const handleMenuKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (!["ArrowDown", "ArrowUp", "Home", "End", "Tab"].includes(e.key)) return;
    if (e.key === "Tab") {
      setOpen(false);
      return;
    }
    const items = Array.from(
      menuRef.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? []
    );
    if (items.length === 0) return;
    const current = items.indexOf(document.activeElement as HTMLButtonElement);
    let next = 0;
    if (e.key === "Home") next = 0;
    else if (e.key === "End") next = items.length - 1;
    else if (e.key === "ArrowDown") next = current < 0 ? 0 : (current + 1) % items.length;
    else if (e.key === "ArrowUp")
      next = current < 0 ? items.length - 1 : (current - 1 + items.length) % items.length;
    e.preventDefault();
    const nextItem = items[next];
    if (nextItem) {
      nextItem.scrollIntoView?.({ block: "nearest" });
      nextItem.focus({ preventScroll: true });
    }
  };

  return (
    <>
      <button
        ref={triggerRef}
        id={triggerId}
        type="button"
        aria-label={ariaLabel}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => setOpen((v) => !v)}
        onKeyDown={(e) => {
          if ((e.key === "ArrowDown" || e.key === "ArrowUp") && !open) {
            e.preventDefault();
            setOpen(true);
          }
        }}
        className={cn(
          "inline-flex items-center justify-between gap-1.5 rounded-sm font-medium transition-colors select-none cursor-pointer",
          size === "xs" ? "h-7 min-h-7 px-2.5 text-xs" : "h-8 min-h-8 px-3 text-[13px]",
          variant === "outline" &&
            "border border-border-default bg-surface text-ink-primary hover:border-border-strong hover:bg-surface-subtle",
          variant === "subtle" &&
            "border border-border-subtle bg-surface text-ink-secondary hover:border-border-default hover:text-ink-primary",
          variant === "ghost" &&
            "border border-transparent bg-transparent text-ink-secondary hover:bg-surface-muted hover:text-ink-primary",
          open && "border-border-strong bg-surface-subtle text-ink-primary",
          className
        )}
      >
        <span className="flex min-w-0 items-center gap-1.5 truncate">
          {leadingIcon ?? activeOption?.icon}
          <span className="truncate">{triggerLabel ?? activeOption?.label ?? placeholder ?? ""}</span>
        </span>
        {showChevron && (
          <ChevronDown
            size={12}
            aria-hidden="true"
            className={cn("shrink-0 text-icon-muted transition-transform", open && "rotate-180")}
          />
        )}
      </button>

      {open &&
        createPortal(
          <div
            ref={menuRef}
            id={menuId}
            role="menu"
            aria-labelledby={triggerId}
            onKeyDown={handleMenuKeyDown}
            style={{
              top: coords.top,
              left: coords.left,
              minWidth: coords.minWidth,
              zIndex: 80,
            }}
            className={cn("mc-popover-menu", menuClassName)}
          >
            {options.map((opt) => {
              const isSelected = value !== undefined && opt.value === value;
              return (
                <div key={opt.value}>
                  {opt.dividerBefore && <hr className="my-1 border-0 border-t border-border-subtle" />}
                  <button
                    type="button"
                    role={showCheckmark ? "menuitemradio" : "menuitem"}
                    aria-checked={showCheckmark ? isSelected : undefined}
                    disabled={opt.disabled}
                    onClick={() => {
                      setOpen(false);
                      onSelect(opt.value);
                      triggerRef.current?.focus();
                    }}
                    className={cn(
                      "flex w-full items-center gap-2 rounded-sm px-2.5 py-2 text-left text-[13px] transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed",
                      isSelected
                        ? "bg-surface-muted font-medium text-ink-primary"
                        : "text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
                    )}
                  >
                    {showCheckmark && (
                      <span className="flex h-4 w-4 shrink-0 items-center justify-center text-accent-link">
                        {isSelected && <Check size={13} aria-hidden="true" />}
                      </span>
                    )}
                    {opt.icon && <span className="shrink-0 text-ink-muted">{opt.icon}</span>}
                    <span className="min-w-0 flex-1">
                      <span className="block truncate">{opt.label}</span>
                      {opt.description && (
                        <span className="block truncate text-[12px] font-normal text-ink-muted">
                          {opt.description}
                        </span>
                      )}
                    </span>
                    {opt.trailing}
                  </button>
                </div>
              );
            })}
          </div>,
          triggerRef.current?.closest("dialog, [data-overlay-root]") ?? document.body
        )}
    </>
  );
}
