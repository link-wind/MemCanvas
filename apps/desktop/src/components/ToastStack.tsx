import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";

import { useWorkspaceStore } from "../stores/useWorkspaceStore";
import { cn, IconButton } from "./ui";

export function ToastStack() {
  const locale = useWorkspaceStore((s) => s.locale);
  const toasts = useWorkspaceStore((s) => s.toasts);
  const dismissToast = useWorkspaceStore((s) => s.dismissToast);

  if (toasts.length === 0) return null;

  return (
    <div
      className="pointer-events-none fixed left-1/2 top-14 z-50 flex w-[min(380px,calc(100vw-24px))] -translate-x-1/2 flex-col gap-2"
      aria-live="polite"
      aria-atomic="false"
    >
      {toasts.map((toast) => {
        const isError = toast.tone === "error";
        const isSuccess = toast.tone === "success";
        return (
          <div
            key={toast.id}
            role={isError ? "alert" : "status"}
            className={cn(
              "pointer-events-auto flex items-center gap-2 rounded-md border px-3 py-2 text-xs font-medium shadow-md",
              isError
                ? "border-danger-border bg-danger-bg text-danger-ink"
                : isSuccess
                  ? "border-success-border bg-surface text-ink-primary"
                  : "border-border-default bg-surface text-ink-primary"
            )}
          >
            {isError ? (
              <AlertCircle size={14} className="shrink-0 text-danger-ink" aria-hidden="true" />
            ) : isSuccess ? (
              <CheckCircle2 size={14} className="shrink-0 text-success-ink" aria-hidden="true" />
            ) : (
              <Info size={14} className="shrink-0 text-accent-link" aria-hidden="true" />
            )}
            <span className="flex-1 leading-snug">{toast.message}</span>
            <IconButton
              aria-label={locale === "zh" ? "关闭通知" : "Dismiss notification"}
              size="xs"
              onClick={() => dismissToast(toast.id)}
            >
              <X size={14} aria-hidden="true" />
            </IconButton>
          </div>
        );
      })}
    </div>
  );
}
