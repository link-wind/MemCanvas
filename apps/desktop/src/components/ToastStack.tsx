import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";
import { useEffect, useRef, type CSSProperties } from "react";
import { Toaster, toast } from "sonner";

import type { ToastItem } from "../api/types";
import { useWorkspaceStore } from "../stores/useWorkspaceStore";
import { cn, IconButton, resolveTheme } from "./ui";

function ToastCard({ item }: { item: ToastItem }) {
  const locale = useWorkspaceStore((s) => s.locale);
  const dismissToast = useWorkspaceStore((s) => s.dismissToast);
  const isError = item.tone === "error";
  const isSuccess = item.tone === "success";

  return (
    <div
      role={isError ? "alert" : "status"}
      className={cn(
        "pointer-events-auto flex w-full items-center gap-2 rounded-md border px-3 py-2 text-xs font-medium shadow-md",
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
      <span className="flex-1 leading-snug">{item.message}</span>
      <IconButton
        aria-label={locale === "zh" ? "关闭通知" : "Dismiss notification"}
        size="xs"
        onClick={() => dismissToast(item.id)}
      >
        <X size={14} aria-hidden="true" />
      </IconButton>
    </div>
  );
}

export function ToastStack() {
  const toasts = useWorkspaceStore((s) => s.toasts);
  const dismissToast = useWorkspaceStore((s) => s.dismissToast);
  const themePreference = useWorkspaceStore((s) => s.themePreference);
  const systemTheme = useWorkspaceStore((s) => s.systemTheme);
  const resolvedTheme = resolveTheme(themePreference, systemTheme);
  const publishedIds = useRef(new Set<string>());

  useEffect(() => {
    const nextIds = new Set(toasts.map((item) => item.id));
    for (const id of publishedIds.current) {
      if (!nextIds.has(id)) toast.dismiss(id);
    }
    for (const item of toasts) {
      if (publishedIds.current.has(item.id)) continue;
      toast.custom(() => <ToastCard item={item} />, {
        id: item.id,
        duration: Infinity,
        onDismiss: () => dismissToast(item.id),
      });
    }
    publishedIds.current = nextIds;
  }, [toasts, dismissToast]);

  useEffect(() => () => {
    for (const id of publishedIds.current) toast.dismiss(id);
    publishedIds.current.clear();
  }, []);

  return (
    <Toaster
      theme={resolvedTheme}
      position="top-center"
      offset={{ top: 56 }}
      mobileOffset={{ top: 56, left: 12, right: 12 }}
      visibleToasts={4}
      gap={8}
      style={{ "--width": "min(380px, calc(100vw - 24px))" } as CSSProperties}
    />
  );
}
