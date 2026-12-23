import { createContext, useLayoutEffect, useState } from "react";
import { lastTypedAt } from "./composer/draftTools";
import { composingDraft } from "./composer/imeGuard";

export const DockCollapsed = createContext<boolean | null>(null);

export function useDockGuard(key?: string, sid?: string) {
  const [manual, set] = useState<{ key?: string; collapsed: boolean }>();
  const active = manual && manual.key === key;
  const remaining = () => sid ? Math.max(composingDraft(sid) ? 150 : 0,
    1500 - (Date.now() - (lastTypedAt.get(sid) ?? -Infinity))) : 0;
  const waiting = !active && remaining() > 0;
  const toggle = (collapsed: boolean) => set({ key, collapsed });
  useLayoutEffect(() => {
    if (active) return;
    let timer: number;
    function check() {
      const delay = remaining();
      if (delay > 0) timer = window.setTimeout(check, delay);
      else toggle(false);
    }
    check();
    return () => clearTimeout(timer);
  }, [key, sid, active]);
  return { waiting, collapsed: active ? manual.collapsed : waiting, toggle };
}
