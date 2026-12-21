import { X } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";

import { cn } from "./cn";
import { IconButton } from "./IconButton";

export interface DialogProps {
  open: boolean;
  onClose: () => void;
  title: string;
  closeLabel?: string;
  description?: string;
  size?: "sm" | "md" | "lg";
  drawer?: boolean;
  children: ReactNode;
  footer?: ReactNode;
}

const SIZE_CLASSES: Record<NonNullable<DialogProps["size"]>, string> = {
  sm: "w-[min(460px,calc(100vw-32px))]",
  md: "w-[min(640px,calc(100vw-32px))]",
  lg: "w-[min(780px,calc(100vw-32px))]",
};

function activeDialogAnimations(el: HTMLDialogElement): Animation[] {
  if (typeof el.getAnimations !== "function") return [];
  // Resolve style changes before looking for newly created CSS transitions.
  void getComputedStyle(el).opacity;
  return el.getAnimations({ subtree: true }).filter((animation) => {
    const target = (animation.effect as KeyframeEffect | null)?.target;
    return (!target || target === el) && (animation.pending || animation.playState === "running");
  });
}

function closeDialog(el: HTMLDialogElement) {
  if (typeof el.close === "function") {
    el.close();
  } else {
    el.removeAttribute("open");
    el.dispatchEvent(new Event("close"));
  }
}

function requestCloseAnimated(el: HTMLDialogElement) {
  if (!el.open || el.hasAttribute("data-closing")) return;
  const supportsTopLayerTransitions =
    typeof CSS !== "undefined" && typeof CSS.supports === "function" &&
    CSS.supports("overlay", "auto") &&
    CSS.supports("transition-behavior", "allow-discrete");

  if (supportsTopLayerTransitions) {
    closeDialog(el);
    return;
  }

  el.setAttribute("data-closing", "");
  const animations = activeDialogAnimations(el);
  if (animations.length === 0) {
    closeDialog(el);
    el.removeAttribute("data-closing");
    return;
  }

  void Promise.race([
    Promise.allSettled(animations.map((animation) => animation.finished)),
    new Promise<void>((resolve) => window.setTimeout(resolve, 400)),
  ]).then(() => {
    if (el.isConnected && el.open && el.hasAttribute("data-closing")) closeDialog(el);
    el.removeAttribute("data-closing");
  });
}

/**
 * Native <dialog> modal primitive following Modern Web Guidance:
 * - Uses showModal() for built-in top layer, inert background, Esc dismiss, and focus return.
 * - Uses closedby="any" with a pointerdown+pointerup outside-click fallback for Safari/WKWebView.
 * - Omits redundant role="dialog" / aria-modal and uses a level-1 heading linked by aria-labelledby.
 */
export function Dialog({
  open,
  onClose,
  title,
  closeLabel = "Close dialog",
  description,
  size = "md",
  drawer = false,
  children,
  footer,
}: DialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const descId = useId();
  const pressedOutsideRef = useRef(false);
  const [present, setPresent] = useState(open);

  useEffect(() => {
    const el = dialogRef.current;
    if (!el) return;
    if (open) {
      setPresent(true);
      if (!el.open) {
        if (typeof el.showModal === "function") {
          el.showModal();
        } else {
          el.setAttribute("open", "");
        }
      }
      return;
    }

    if (el.open) closeDialog(el);
    const animations = activeDialogAnimations(el);
    if (animations.length === 0) {
      setPresent(false);
      return;
    }

    // Keep the element in the DOM while the native top-layer exit finishes.
    let cancelled = false;
    void Promise.race([
      Promise.allSettled(animations.map((animation) => animation.finished)),
      new Promise<void>((resolve) => window.setTimeout(resolve, 400)),
    ]).then(() => {
      if (!cancelled) setPresent(false);
    });
    return () => { cancelled = true; };
  }, [open]);

  useEffect(() => {
    const el = dialogRef.current;
    if (!el) return;

    const handleClose = () => {
      el.returnValue = "";
      if (open) onClose();
    };

    const handleCancel = (event: Event) => {
      event.preventDefault();
      requestCloseAnimated(el);
    };

    const isOutside = (ev: PointerEvent): boolean => {
      const r = el.getBoundingClientRect();
      return (
        ev.clientX < r.left ||
        ev.clientX > r.right ||
        ev.clientY < r.top ||
        ev.clientY > r.bottom
      );
    };

    const handlePointerDown = (ev: PointerEvent) => {
      pressedOutsideRef.current = ev.target === el && isOutside(ev);
    };

    const handlePointerUp = (ev: PointerEvent) => {
      if (pressedOutsideRef.current && ev.target === el && isOutside(ev) && el.open) {
        requestCloseAnimated(el);
      }
      pressedOutsideRef.current = false;
    };

    el.addEventListener("close", handleClose);
    el.addEventListener("cancel", handleCancel);
    const supportsClosedBy =
      typeof HTMLDialogElement !== "undefined" && "closedBy" in HTMLDialogElement.prototype;
    if (!supportsClosedBy) {
      el.addEventListener("pointerdown", handlePointerDown);
      el.addEventListener("pointerup", handlePointerUp);
    }

    return () => {
      el.removeEventListener("close", handleClose);
      el.removeEventListener("cancel", handleCancel);
      if (!supportsClosedBy) {
        el.removeEventListener("pointerdown", handlePointerDown);
        el.removeEventListener("pointerup", handlePointerUp);
      }
    };
  }, [open, onClose]);

  if (!open && !present) {
    return null;
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      aria-describedby={description ? descId : undefined}
      className={cn("mc-dialog", SIZE_CLASSES[size])}
      data-drawer={drawer || undefined}
      {...({ closedby: "any" } as Record<string, string>)}
    >
      <div className="flex items-start justify-between gap-3 border-b border-border-subtle px-5 py-3.5 shrink-0">
        <div className="min-w-0">
          <h1 id={titleId} className="m-0 text-sm font-semibold text-ink-primary leading-snug">
            {title}
          </h1>
          {description && (
            <p id={descId} className="m-0 mt-0.5 text-xs text-ink-muted leading-normal">
              {description}
            </p>
          )}
        </div>
        <IconButton aria-label={closeLabel} size="sm" onClick={() => {
          if (dialogRef.current) requestCloseAnimated(dialogRef.current);
        }}>
          <X size={14} aria-hidden="true" />
        </IconButton>
      </div>

      <div className="min-h-0 flex-auto overflow-y-auto">{children}</div>

      {footer && (
        <div className="flex items-center justify-end gap-2 border-t border-border-subtle bg-surface px-5 py-3 shrink-0">
          {footer}
        </div>
      )}
    </dialog>
  );
}
