import { useEffect, useRef } from "react";
import { useEntityEntry, useEntityField } from "../../../stores/keyed";
import { useAgentThreadsStore as store } from "../../../stores/useAgentThreadsStore";
import type { Picker } from "./usePickerFocusReturn";

export function ContextUsagePopover({ sessionId, zh, picker, hidden }: {
  sessionId: string; zh: boolean; picker: Picker; hidden: boolean;
}) {
  const lastId = useEntityEntry(store, "lastRunBySession", sessionId);
  const last = useEntityEntry(store, "runsById", lastId);
  const active = useEntityEntry(store, "activeRunBySession", sessionId);
  const live = useEntityField(store, "runsById", active, "context");
  const summary = last?.result?.coding_summary ?? last?.result?.cost?.coding_summary ?? last?.record?.cost?.coding_summary;
  const budget = summary?.packet_budget;
  const usage = live ?? last?.context ?? budget;
  const windowKnown = !!usage?.context_window && usage.context_window > 0 && Number.isFinite(usage.context_tokens);
  const used = windowKnown ? usage.context_tokens : budget?.compiled_context_tokens;
  const total = windowKnown ? usage.context_window : budget?.context_budget;
  const known = total != null && total > 0 && used != null && Number.isFinite(used);
  const percent = known ? Math.min(100, Math.max(0, 100 * used / total)) : 0;
  const title = zh ? "上下文用量" : "Context usage";
  const label = known ? title + " · " + used + " / " + total + " tokens"
    : zh ? "暂无上下文用量数据" : "Context usage unavailable";
  const timer = useRef<number>(undefined);
  const pinned = useRef(false);
  const visible = picker.panel === "usage";
  const cancel = () => window.clearTimeout(timer.current);
  useEffect(() => {
    if (!visible) pinned.current = false;
    return cancel;
  }, [visible, picker.panel]);
  const toggle = () => {
    cancel();
    if (visible && pinned.current) picker.close();
    else {
      pinned.current = true;
      picker.open("usage");
    }
  };
  const hover = {
    onMouseEnter() {
      cancel();
      if (!picker.panel && !hidden) timer.current = window.setTimeout(() => picker.open("usage"), 150);
    },
    onMouseLeave() {
      cancel();
      if (visible && !pinned.current) timer.current = window.setTimeout(() => picker.open(undefined), 100);
    },
    onMouseDown(e: React.MouseEvent) { e.preventDefault(); },
  };
  const ring = <svg role="img" aria-label={label} className="chat-ring" viewBox="0 0 20 20">
    <circle cx="10" cy="10" r="7" opacity=".25" />
    <circle cx="10" cy="10" r="7" pathLength="100" transform="rotate(-90 10 10)"
      strokeDasharray={percent + " 100"} />
  </svg>;
  if (!known) return null;
  return <>
    {(!hidden || picker.panel === "more") && <span className="mc-usage" data-priority="0"
      data-high={percent >= 70 || undefined} {...hover}
      role="button" tabIndex={0} aria-expanded={visible} aria-label={title}
      onClick={toggle} onKeyDown={e => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); }
      }}>{ring}{hidden && title}</span>}
    {visible && <div className="mc-float mc-budget" {...hover}>
      <strong>{label}</strong>
      {known && <progress max={100} value={percent} aria-label={title} />}
      {budget && <>
        <p>{zh ? "上轮编译上下文" : "Last compiled context"}</p>
        <dl>{[
          [zh ? "记忆" : "Memory", budget.memory_tokens],
          [zh ? "代码引用" : "Code references", budget.code_ref_tokens],
          [zh ? "约束提醒" : "Caveats", budget.caveat_tokens],
          [zh ? "系统开销" : "System overhead", budget.overhead_tokens],
        ].map(([name, tokens]) => <div key={name}><dt>{name}</dt><dd>{tokens}</dd></div>)}</dl>
      </>}
    </div>}
  </>;
}
