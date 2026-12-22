import { Switch as BaseSwitch } from "@base-ui/react/switch";
import { cn } from "./cn";

export interface SwitchProps {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  disabled?: boolean;
  "aria-label": string;
  className?: string;
}

export function Switch({
  checked,
  onCheckedChange,
  disabled = false,
  className,
  ...props
}: SwitchProps) {
  return (
    <BaseSwitch.Root
      data-slot="switch"
      checked={checked}
      disabled={disabled}
      onCheckedChange={onCheckedChange}
      className={cn(
        "inline-flex h-5 w-8.5 shrink-0 cursor-pointer items-center rounded-full p-0.5 transition-colors duration-150",
        "bg-[var(--switch-track-off)] data-[checked]:bg-accent-primary disabled:cursor-not-allowed disabled:opacity-45",
        "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-link",
        className,
      )}
      {...props}
    >
      <BaseSwitch.Thumb
        className={cn(
          "block size-4 rounded-full bg-[var(--switch-thumb-off)] data-[checked]:bg-accent-primary-ink shadow-xs",
          "motion-safe:transition-transform motion-safe:duration-150",
          "translate-x-0 data-[checked]:translate-x-3.5",
        )}
      />
    </BaseSwitch.Root>
  );
}
