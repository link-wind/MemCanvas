import { useLayoutEffect, useRef, useState } from "react";
import type { AgentModelCatalogEntry, AgentModelOption } from "../../../api/types";

const labels = new Map<string, [string, string]>([
  ["none", ["关闭", "Off"]], ["off", ["关闭", "Off"]], ["minimal", ["极简", "Minimal"]],
  ["low", ["低", "Low"]], ["medium", ["中", "Medium"]], ["high", ["高", "High"]],
  ["xhigh", ["超高", "Extra High"]], ["max", ["最大", "Max"]], ["ultra", ["极致", "Ultra"]],
  ["persistent", ["持久", "Persistent"]],
]);
const order = [...labels.keys()];
const rank = (value: string) => labels.has(value) ? order.indexOf(value) : order.length;

export function effortLabel(value: string, zh: boolean) {
  return labels.get(value)?.[zh ? 0 : 1] ?? (value || "—");
}

export function effortStops(model?: AgentModelOption, zh = true) {
  return [...new Set(model?.efforts.filter(Boolean))].sort((a, b) => rank(a) - rank(b))
    .map(value => ({ value, label: effortLabel(value, zh) }));
}

export function defaultEffort(entry?: AgentModelCatalogEntry, model?: AgentModelOption) {
  for (const value of [entry?.configured_effort, model?.default_effort]) {
    if (value && model?.efforts.includes(value)) return value;
  }
  return effortStops(model)[0]?.value ?? null;
}

const steps = new Map([
  ["ArrowLeft", -1], ["ArrowDown", -1], ["PageDown", -1],
  ["ArrowRight", 1], ["ArrowUp", 1], ["PageUp", 1],
]);
const thumb = 22;

type Drag = {
  pointer: number;
  start: number;
  held: string;
  fraction?: number;
  stopsKey: string;
};

export function EffortSlider({ zh, stops, value, onValueChange, disabled, busy, autoFocus, commitUnchanged }: {
  zh: boolean;
  stops: ReturnType<typeof effortStops>;
  value: string | null;
  onValueChange: (value: string) => void;
  disabled?: boolean;
  busy?: boolean;
  autoFocus?: boolean;
  commitUnchanged?: boolean;
}) {
  const track = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [picked, setPicked] = useState<{ from: string | null; next: string }>();
  const off = disabled || !stops.length;
  const last = Math.max(0, stops.length - 1);
  const stopsKey = stops.map(s => s.value).join("\0");
  const applied = busy && picked?.from === value ? picked.next : value;
  const rest = stops.findIndex(s => s.value === applied);
  const held = stops.findIndex(s => s.value === drag?.held);
  const index = held < 0 ? rest : held;
  const current = stops[index];
  const fraction = (i: number) => last > 0 ? Math.max(0, i) / last : 0;
  const f = held >= 0 && drag?.stopsKey === stopsKey && drag.fraction != null
    ? drag.fraction : fraction(index);
  const fillWidth = { width: `calc(11px + ${f} * (100% - 22px))` };
  const thumbLeft = { left: `calc(${f} * (100% - 22px))` };
  const reason = zh ? "当前模型不支持调节推理强度" : "Reasoning effort unavailable for this model";
  const caption = zh ? "推理" : "Effort";

  useLayoutEffect(() => {
    if (autoFocus && !off) track.current?.focus({ preventScroll: true });
  }, [autoFocus, off]);

  function point(x: number) {
    const rect = track.current!.getBoundingClientRect();
    const raw = rect.width > thumb ? (x - rect.left - thumb / 2) / (rect.width - thumb) : 0;
    const fraction = Math.min(1, Math.max(0, raw));
    return { fraction, held: stops[Math.round(fraction * last)].value, stopsKey };
  }

  function commit(i: number) {
    if (off || busy || !stops[i] || (!commitUnchanged && i === rest)) return;
    setPicked({ from: value, next: stops[i].value });
    onValueChange(stops[i].value);
  }

  return (
    <div className="mc-effort-tray" title={off ? reason : undefined}>
      <small aria-hidden="true">{caption}</small>
      <span className="mc-effort-label" aria-hidden="true">
        {order.map(v => <span key={v}>{effortLabel(v, zh)}</span>)}
        <b>{current?.label ?? "—"}</b>
      </span>
      <div
        ref={track}
        className="mc-effort-track"
        role="slider"
        aria-label={zh ? "推理强度" : "Reasoning effort"}
        aria-orientation="horizontal"
        aria-disabled={off || undefined}
        aria-busy={busy || undefined}
        aria-valuemin={0}
        aria-valuemax={last}
        aria-valuenow={Math.max(0, index)}
        aria-valuetext={current?.label ?? (off ? reason : "—")}
        title={off ? reason : undefined}
        tabIndex={off ? -1 : 0}
        data-dragging={drag?.fraction != null || undefined}
        onPointerDown={e => {
          if (off || busy || drag || e.button !== 0) return;
          e.preventDefault();
          e.currentTarget.focus({ preventScroll: true });
          try { e.currentTarget.setPointerCapture(e.pointerId); } catch { /* Synthetic pointer. */ }
          setDrag({ pointer: e.pointerId, start: e.clientX, held: point(e.clientX).held, stopsKey });
        }}
        onPointerMove={e => {
          if (off || busy || !drag || drag.pointer !== e.pointerId) return;
          if (drag.fraction == null && Math.abs(e.clientX - drag.start) < 3) return;
          setDrag({ ...drag, ...point(e.clientX) });
        }}
        onPointerUp={e => {
          if (!drag || drag.pointer !== e.pointerId) return;
          setDrag(null);
          // Resolve by value in case a catalog refresh reordered the stops during the drag.
          commit(held);
        }}
        onPointerCancel={e => { if (drag?.pointer === e.pointerId) setDrag(null); }}
        onLostPointerCapture={e => { if (drag?.pointer === e.pointerId) setDrag(null); }}
        onKeyDown={e => {
          if (off) return;
          const delta = steps.get(e.key);
          const next = e.key === "Home" ? 0 : e.key === "End" ? last : delta ? rest + delta : null;
          if (next === null) return;
          e.preventDefault();
          setDrag(null);
          commit(Math.max(0, Math.min(last, next)));
        }}
      >
        <span className="mc-effort-capsule" aria-hidden="true">
          {current && <span className="mc-effort-fill" style={fillWidth} />}
        </span>
        {stops.map((stop, i) => (
          <span key={stop.value} aria-hidden="true" data-effort-stop={stop.value}
            data-on={!!current && fraction(i) <= f + 0.001}
            style={{ left: `calc(11px + ${fraction(i)} * (100% - 22px))` }} />
        ))}
        {current && <span data-effort-thumb="" aria-hidden="true" style={thumbLeft} />}
      </div>
    </div>
  );
}
