import { motion } from "motion/react";
import { type KeyboardEvent, type ReactNode, useId, useRef } from "react";

import { cn } from "./cn";
import { SPRING_SNAPPY } from "./motion";

export interface SegmentedOption<T extends string = string> {
  value: T;
  label: string;
  icon?: ReactNode;
}

export interface SegmentedControlProps<T extends string = string> {
  value: T;
  options: Array<SegmentedOption<T>>;
  onChange: (value: T) => void;
  ariaLabel: string;
  mode?: "tabs" | "radio";
  size?: "xs" | "sm";
  fullWidth?: boolean;
  className?: string;
}

export function SegmentedControl<T extends string = string>({
  value,
  options,
  onChange,
  ariaLabel,
  mode = "tabs",
  size = "sm",
  fullWidth = false,
  className,
}: SegmentedControlProps<T>) {
  const indicatorId = useId();
  const buttonRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const activeIdx = options.findIndex((o) => o.value === value);
  const isRadio = mode === "radio";

  const handleKeyDown = (e: KeyboardEvent<HTMLButtonElement>, idx: number) => {
    if (!options.length) return;
    let nextIdx: number | null = null;
    if (e.key === "ArrowRight" || e.key === "ArrowDown") {
      nextIdx = (idx + 1) % options.length;
    } else if (e.key === "ArrowLeft" || e.key === "ArrowUp") {
      nextIdx = (idx - 1 + options.length) % options.length;
    } else if (e.key === "Home") {
      nextIdx = 0;
    } else if (e.key === "End") {
      nextIdx = options.length - 1;
    }
    if (nextIdx === null) return;
    e.preventDefault();
    const targetOpt = options[nextIdx];
    if (targetOpt) {
      onChange(targetOpt.value);
      buttonRefs.current[nextIdx]?.focus();
    }
  };

  return (
    <div
      role={isRadio ? "radiogroup" : "tablist"}
      aria-label={ariaLabel}
      className={cn(
        "inline-flex items-center gap-0.5 rounded-sm bg-surface-muted p-0.5",
        fullWidth && "flex w-full",
        className
      )}
    >
      {options.map((opt, idx) => {
        const active = opt.value === value;
        const tabIndex = active || (activeIdx === -1 && idx === 0) ? 0 : -1;
        return (
          <button
            key={opt.value}
            ref={(el) => {
              buttonRefs.current[idx] = el;
            }}
            type="button"
            role={isRadio ? "radio" : "tab"}
            aria-selected={isRadio ? undefined : active}
            aria-checked={isRadio ? active : undefined}
            tabIndex={tabIndex}
            onClick={() => onChange(opt.value)}
            onKeyDown={(e) => handleKeyDown(e, idx)}
            className={cn(
              "relative inline-flex items-center justify-center gap-1 rounded-[4px] font-medium transition-colors select-none cursor-pointer",
              fullWidth && "flex-1",
              size === "xs" ? "h-7 px-2.5 text-xs" : "h-8 px-3 text-[13px]",
              active
                ? "text-ink-primary"
                : "bg-transparent text-ink-muted hover:text-ink-primary"
            )}
          >
            {active && (
              <motion.span
                layoutId={indicatorId}
                transition={SPRING_SNAPPY}
                aria-hidden="true"
                className="absolute inset-0 rounded-[4px] bg-surface shadow-xs"
              />
            )}
            <span className="relative z-10 inline-flex items-center gap-1 min-w-0">
              {opt.icon}
              <span className="truncate">{opt.label}</span>
            </span>
          </button>
        );
      })}
    </div>
  );
}
