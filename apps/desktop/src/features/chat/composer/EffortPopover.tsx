import { Check, ChevronDown } from "lucide-react";
import { useLayoutEffect, useRef } from "react";
import type { EffortOption } from "../../../api/types";
import { resolveModel } from "../../modelCatalog";
import type { ModelChoice } from "./AgentModelPopover";
import { useAgentCatalogEntry } from "./useCatalogCache";
import type { Picker } from "./usePickerFocusReturn";

export interface EffortPopoverProps extends ModelChoice {
  zh: boolean;
  supportsModel: boolean;
  changing: boolean;
  hidden: boolean;
  picker: Picker;
  save: (choice: ModelChoice) => Promise<boolean>;
}

type Level = [number, string, string, string, string];
const off: Level = [0, "关闭", "Off", "直接响应，不额外推理", "Respond without extra reasoning"];
const levels = new Map<string, Level>([
  ["none", off], ["off", off],
  ["minimal", [1, "极简", "Minimal", "以最少推理完成简单任务", "Minimal reasoning for simple tasks"]],
  ["low", [1, "低", "Low", "快速响应，适合简单问答", "Fast responses for simple questions"]],
  ["medium", [2, "中", "Medium", "速度与准确度的日常平衡", "Balance speed and accuracy"]],
  ["high", [3, "高", "High", "深度分析，适合复杂推理与编码", "Deep analysis for reasoning and coding"]],
  ["xhigh", [4, "超高", "Extra High", "超高深度推理，处理高难度问题", "Extra depth for difficult problems"]],
  ["max", [4, "最大", "Max", "最大思考预算，攻克棘手难题", "Maximum budget for hard problems"]],
  ["ultra", [4, "极致", "Ultra", "极致推理并自动拆解复杂任务", "Break down complex tasks in depth"]],
  ["persistent", [4, "持久", "Persistent", "面向长周期任务的持续深度思考", "Sustained reasoning for long tasks"]],
]);

function EffortBars({ value }: { value: string }) {
  const count = levels.get(value)?.[0];
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" fill="currentColor">
      {[0, 1, 2, 3].map(i => (
        <rect key={i} x={1 + i * 4} y={11 - i * 3} width="2.3" height={3 + i * 3} rx="1"
          opacity={count == null ? 0.45 : i >= count ? 0.2 : count === 4 ? 1 : 0.8 + i * 0.08} />
      ))}
      {count === 0 && <path d="M2 2L14 14" stroke="currentColor" strokeWidth="1.5" />}
    </svg>
  );
}

export function EffortPopover({
  zh, executor, model, reasoning_effort, supportsModel, changing, hidden, picker, save,
}: EffortPopoverProps) {
  const active = picker.panel === "effort";
  const entry = useAgentCatalogEntry(executor);
  const selected = resolveModel(entry, model);
  const menu = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!active) return;
    const item = menu.current?.querySelector<HTMLButtonElement>('button[aria-checked=true]')
      ?? menu.current?.querySelector("button");
    item?.focus({ preventScroll: true });
    item?.scrollIntoView?.({ block: "nearest" });
  }, [active]);

  if (!supportsModel || !selected?.efforts.length) return null;
  const options: EffortOption[] = selected.effort_options?.length
    ? selected.effort_options : selected.efforts.map(value => ({ value }));
  const configured = entry?.configured_effort;
  const fallback = configured && selected.efforts.includes(configured) ? configured : selected.default_effort;
  const current = reasoning_effort ?? fallback ?? "";
  const title = zh ? "思考深度" : "Reasoning";
  const label = (value: string) => levels.get(value)?.[zh ? 1 : 2] ?? (value || (zh ? "默认" : "Default"));
  const follow = zh ? "跟随 CLI" : "Follow CLI";

  async function choose(effort: string | null) {
    if (changing) return;
    if (effort !== reasoning_effort && !await save({ executor, model, reasoning_effort: effort })) return;
    if (menu.current) picker.close();
  }

  function row(value: string | null, description?: string | null) {
    const checked = reasoning_effort === value;
    const name = value ? label(value) : follow;
    const level = value && levels.get(value);
    const hint = level && zh && !/\p{Script=Han}/u.test(description ?? "")
      ? level[3] : description || (level && level[4]);
    return (
      <button key={value ?? ""} type="button" role="menuitemradio"
        aria-label={name} aria-description={hint || undefined} aria-checked={checked}
        disabled={changing} onClick={() => void choose(value)}>
        <EffortBars value={value ?? fallback ?? ""} />
        <span>{name}{hint && <small className="truncate" title={hint}>{hint}</small>}</span>
        {checked && <Check size={15} aria-hidden="true" />}
      </button>
    );
  }

  return (
    <>
      {(!hidden || picker.panel === "more") && (
        <button type="button" className="chat-secondary mc-effort-trigger"
          aria-label={title} title={title + " · " + label(current)}
          aria-expanded={active} aria-haspopup="menu" disabled={changing} data-priority="4"
          onMouseDown={e => e.preventDefault()} onClick={() => active ? picker.close() : picker.open("effort")}>
          <EffortBars value={current} />
          <span className="mc-label">{hidden ? title + " · " : ""}{label(current)}</span>
          {!hidden && <ChevronDown size={12} />}
        </button>
      )}
      {active && (
        <div ref={menu} className="mc-float mc-glass-popover mc-effort-menu"
          role="menu" data-open aria-label={title} onKeyDown={e => {
            const items = Array.from(e.currentTarget.querySelectorAll("button"));
            const i = items.indexOf(document.activeElement as HTMLButtonElement);
            const next = e.key === "Home" ? 0 : e.key === "End" ? items.length - 1
              : e.key === "ArrowDown" ? (i + 1) % items.length
              : e.key === "ArrowUp" ? (i + items.length - 1) % items.length : null;
            if (next !== null) {
              e.preventDefault();
              items[next].focus();
            } else if (i >= 0 && (e.key === "Enter" || e.key === " ")) {
              e.preventDefault();
              if (!e.repeat) items[i].click();
            }
          }}>
          <strong>{title}<small className="truncate">{selected.label}</small></strong>
          {row(null, fallback ? (zh ? "默认 · " : "Default · ") + label(fallback) : null)}
          {options.map(option => row(option.value, option.description))}
        </div>
      )}
    </>
  );
}
