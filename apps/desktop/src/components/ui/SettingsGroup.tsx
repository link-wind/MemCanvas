import type { ReactNode } from "react";
import { cn } from "./cn";

export interface SettingsGroupProps {
  title?: ReactNode;
  description?: ReactNode;
  action?: ReactNode;
  className?: string;
  children: ReactNode;
  "data-setting"?: string;
}

export function SettingsGroup({
  title,
  description,
  action,
  className,
  children,
  ...rest
}: SettingsGroupProps) {
  return (
    <section data-slot="settings-group" className={cn("mc-settings-group", className)} {...rest}>
      {(title || description || action) && (
        <div className="mc-settings-group-head">
          <div className="min-w-0">
            {title && <h3 className="mc-settings-group-title">{title}</h3>}
            {description && <p className="mc-settings-group-desc">{description}</p>}
          </div>
          {action}
        </div>
      )}
      <div className="mc-settings-card">{children}</div>
    </section>
  );
}

export interface SettingsRowProps {
  label: ReactNode;
  description?: ReactNode;
  control: ReactNode;
  className?: string;
  "data-setting"?: string;
}

export function SettingsRow({ label, description, control, className, ...rest }: SettingsRowProps) {
  return (
    <div data-slot="settings-row" className={cn("prefs-row", className)} {...rest}>
      <div className="min-w-0">
        <h3>{label}</h3>
        {description && <p>{description}</p>}
      </div>
      {control}
    </div>
  );
}
