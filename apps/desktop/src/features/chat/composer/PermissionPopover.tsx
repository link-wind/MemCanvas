import { Eye, ShieldCheck, ShieldQuestion } from "lucide-react";
import type { CodingPermissionMode } from "../../../api/types";
import type { Picker } from "./usePickerFocusReturn";

const icons = { "read-only": Eye, ask: ShieldQuestion, auto: ShieldCheck };

export function PermissionPopover({ zh, picker, permission, permissions, agent, notes, running, select, hidden }: {
  zh: boolean;
  picker: Picker;
  permission: CodingPermissionMode;
  permissions: CodingPermissionMode[];
  agent: string;
  notes?: string | null;
  running: boolean;
  select: (value: CodingPermissionMode) => void;
  hidden: boolean;
}) {
  const title = zh ? "权限" : "Permission";
  const labels = zh ? { "read-only": "只读", ask: "询问", auto: "自动" } :
    { "read-only": "read-only", ask: "ask", auto: "auto" };
  const descriptions = {
    "read-only": zh ? "限制写入，仅检查项目" : "Inspect the project with writes restricted",
    ask: zh ? "需要授权时先请求确认" : "Request confirmation for actions requiring approval",
    auto: zh ? "允许自动执行和修改工作区" : "Allow automatic execution and workspace edits",
  };
  const Icon = icons[permission];
  const active = picker.panel === "permission";
  return <>
    {(!hidden || picker.panel === "more") &&
      <button className="chat-secondary" aria-label={title} title={labels[permission]} data-priority="5"
        aria-expanded={active} aria-haspopup="menu" onMouseDown={e => e.preventDefault()}
        onClick={() => active ? picker.close() : picker.open("permission")}>
        <Icon size={16} /><span className="mc-label">{hidden ? title : labels[permission]}</span>
      </button>}
    {active && <div className="mc-float mc-permissions" role="menu" data-open aria-label={title}
      onKeyDown={e => {
        if (!["ArrowDown", "ArrowUp"].includes(e.key)) return;
        e.preventDefault();
        const items = Array.from(e.currentTarget.querySelectorAll("button"));
        const index = items.indexOf(document.activeElement as HTMLButtonElement);
        items[(index + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length].focus();
      }}>
      <strong>{agent} · {title}</strong>
      {running && <p>{zh ? "下一回合生效" : "Applies next turn"}</p>}
      {permissions.map(value => {
        const Glyph = icons[value];
        return <button key={value} role="menuitemradio" aria-label={labels[value]}
          aria-checked={permission === value} autoFocus={permission === value}
          onClick={() => { select(value); picker.close(); }}>
          <Glyph size={16} /><span>{labels[value]}<small>{descriptions[value]}</small></span>
        </button>;
      })}
      {notes && <p>{notes}</p>}
    </div>}
  </>;
}
