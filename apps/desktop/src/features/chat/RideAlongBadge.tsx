import { ChevronDown, ChevronUp } from "lucide-react";
import { useState } from "react";
import type { RideAlongEntry } from "../../api/types";

export function RideAlongBadge({ entries, zh }: { entries: RideAlongEntry[]; zh: boolean }) {
  const [open, setOpen] = useState(false);
  if (!entries.length) return null;
  return <div className="min-w-0">
    <button type="button" className="chat-line" aria-expanded={open} onClick={() => setOpen(!open)}>
      {zh ? `已随行同步 ${entries.length} 条项目变更` : `Shared project updates · ${entries.length}`}
      <span aria-hidden>{open ? <ChevronUp size={13} /> : <ChevronDown size={13} />}</span>
    </button>
    {open && <ul className="chat-detail [overflow-wrap:anywhere]">
      {entries.map(({ kind, summary }, i) => <li key={i}>{{
        memory_updated: zh ? "记忆" : "Memory", code_drift: zh ? "代码漂移" : "Code drift",
        handoff: zh ? "交接" : "Handoff", mcp_changed: "MCP",
      }[kind]} · {summary}</li>)}
    </ul>}
  </div>;
}
