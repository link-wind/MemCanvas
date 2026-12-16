import { useRef, useState } from "react";

import { cn } from "./cn";

export interface ResizeHandleProps {
  ariaLabel: string;
  value: number;
  min: number;
  max: number;
  /** Direction in which increasing clientX grows the panel (+1 for left sidebar, -1 for right panel). */
  direction: 1 | -1;
  onResize: (nextWidth: number) => void;
  onReset: () => void;
}

export function ResizeHandle({
  ariaLabel,
  value,
  min,
  max,
  direction,
  onResize,
  onReset,
}: ResizeHandleProps) {
  const [dragging, setDragging] = useState(false);
  const dragOrigin = useRef<{ startX: number; startWidth: number } | null>(null);

  const clamp = (w: number) => Math.max(min, Math.min(max, Math.round(w)));

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={ariaLabel}
      aria-valuenow={value}
      aria-valuemin={min}
      aria-valuemax={max}
      tabIndex={0}
      title={ariaLabel}
      onDoubleClick={(e) => {
        e.preventDefault();
        onReset();
      }}
      onPointerDown={(e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        e.currentTarget.setPointerCapture?.(e.pointerId);
        dragOrigin.current = { startX: e.clientX, startWidth: value };
        setDragging(true);
      }}
      onPointerMove={(e) => {
        if (!dragOrigin.current) return;
        const delta = (e.clientX - dragOrigin.current.startX) * direction;
        onResize(clamp(dragOrigin.current.startWidth + delta));
      }}
      onPointerUp={(e) => {
        if (!dragOrigin.current) return;
        e.currentTarget.releasePointerCapture?.(e.pointerId);
        dragOrigin.current = null;
        setDragging(false);
      }}
      onPointerCancel={() => {
        dragOrigin.current = null;
        setDragging(false);
      }}
      onKeyDown={(e) => {
        const step = e.shiftKey ? 48 : 16;
        if (e.key === "ArrowRight") {
          e.preventDefault();
          onResize(clamp(value + step * direction));
        } else if (e.key === "ArrowLeft") {
          e.preventDefault();
          onResize(clamp(value - step * direction));
        } else if (e.key === "Home") {
          e.preventDefault();
          onResize(min);
        } else if (e.key === "End") {
          e.preventDefault();
          onResize(max);
        } else if (e.key === "Enter") {
          e.preventDefault();
          onReset();
        }
      }}
      className={cn(
        "group relative z-20 -mx-1 w-2 shrink-0 cursor-col-resize select-none focus-visible:outline-none",
        "after:pointer-events-none after:absolute after:inset-y-0 after:left-1/2 after:-translate-x-1/2 after:transition-[width,background-color] after:duration-150",
        dragging
          ? "after:w-[2.5px] after:bg-accent-link"
          : "after:w-px after:bg-transparent hover:after:w-[2px] hover:after:bg-accent-link/70 focus-visible:after:w-[2.5px] focus-visible:after:bg-accent-link"
      )}
    />
  );
}
