import { ArrowRightLeft, RotateCcw } from "lucide-react";
import type { AgentSession, BotEvent, HandoffMetadata } from "../../api/types";
import { useEntityField } from "../../stores/keyed";
import { useAgentThreadsStore as store, type ThreadRun } from "../../stores/useAgentThreadsStore";

const names: Record<string, string> = {
  codex: "Codex", claude: "Claude Code", agy: "Antigravity", gemini: "Gemini CLI", builtin: "MemCanvas",
};
const label = (agent: string) => names[agent] ?? agent;
const key = (agent: string, instance?: string | null) => agent === "codex" ? agent : instance || agent;

export function usePreviousTurn(sid: string, active?: string) {
  const id = store(s => active || s.lastRunBySession[sid]);
  const record = useEntityField(store, "runsById", id, "record");
  const live = useEntityField(store, "runsById", id, "selection");
  const config = record?.config ?? live;
  if (!config || record?.status === "rewound") return;
  const agent = String(config.coding_agent ?? "builtin");
  const instance = String(config.provider_instance_id || agent);
  return {
    agent, instance, model: config.model || "", effort: config.reasoning_effort || "",
    foreign: (s: AgentSession) => key(agent, instance) !== key(s.executor, s.provider_instance_id),
  };
}

type Preview = {
  previous: ReturnType<typeof usePreviousTurn>;
  session: AgentSession;
  model: string;
  effort?: string | null;
  zh: boolean;
  reset: boolean;
  onCancel: () => void;
};

const banner = "chat-column flex min-w-0 items-center gap-2 pb-2 text-xs text-ink-secondary";
const note = "min-w-0 flex-1 [overflow-wrap:anywhere]";

export function ContextPreview({ previous, session, model, effort, zh, reset, onCancel }: Preview) {
  if (reset) return <div role="status" className={banner} data-context="reset">
    <RotateCcw size={14} aria-hidden />
    <span className={note}>{zh ? "下条消息将开启全新上下文" : "The next message will start a fresh context"}</span>
    <button type="button" className="chat-secondary" onClick={onCancel}>{zh ? "取消" : "Cancel"}</button>
  </div>;
  if (!previous) return null;
  if (previous.foreign(session)) {
    const shared = previous.agent === session.executor;
    return <HandoffRow pending zh={zh}
      fromAgent={shared ? previous.instance : previous.agent}
      toAgent={shared ? session.provider_instance_id || session.executor : session.executor} />;
  }
  if (previous.model === model && previous.effort === (effort || "")) return null;
  return <div className={banner} role="status" data-context="switch">
    <span className={note}>{zh ? "下轮使用" : "Next turn"} · {[model, effort].filter(Boolean).join(" · ") || label(session.executor)}</span>
  </div>;
}

function HandoffRow({ fromAgent, toAgent, zh, ...props }: {
  fromAgent: string; toAgent: string; zh: boolean;
} & ({ pending: true } | { pending: false; data: HandoffMetadata })) {
  const from = label(fromAgent);
  const to = label(toAgent);
  if (props.pending) return <div className={banner} role="status" data-context="pending">
    <ArrowRightLeft size={15} aria-hidden />
    <span className={note}>{zh ? "发送后交接上下文" : "Handoff on send"} · {from} → {to}</span>
  </div>;
  const data = props.data;
  const count = data.turn_count;
  return <details className="min-w-0 text-center [overflow-wrap:anywhere]" data-context="handoff">
    <summary className="cursor-pointer">
      {data.status === "pending"
        ? (zh ? `正在交接至 ${to}` : `Handing off to ${to}`)
        : (zh ? `已将 ${count} 轮上下文交接至 ${to}` : `Handed off ${count} turn(s) to ${to}`)}
    </summary>
    <p className="mt-1">{from} → {to} · {data.status}</p>
    <p>{zh ? `已纳入 ${data.included_count} 项 · 省略 ${data.omitted_count} 项`
      : `${data.included_count} included · ${data.omitted_count} omitted`}</p>
  </details>;
}

export function TimelineSystemDivider({ run, saved, zh }: { run?: ThreadRun; saved?: BotEvent; zh: boolean }) {
  const config = run?.record?.config;
  const reset = run?.selection?.reset_context || saved?.context_reset || config?.context_reset;
  const handoff = run?.result?.coding_summary?.handoff ?? run?.result?.cost?.coding_summary?.handoff ??
    run?.record?.cost?.coding_summary?.handoff ?? (run?.handoff?.status !== "pending" ? run?.handoff : undefined) ?? saved?.handoff ?? run?.handoff ??
    (config?.handoff as HandoffMetadata | undefined);
  const switched = run?.modelSwitch || saved?.model_switch || config?.model_switch;
  if (!reset && !handoff && !switched) return null;
  return <div className="my-3 flex min-w-0 items-center gap-3 text-xs text-ink-secondary">
    <span className="flex-1 border-t border-border-subtle" />
    {reset ? <span>{zh ? "上下文已重置" : "Context reset"}</span> : handoff ?
      <HandoffRow pending={false} zh={zh} fromAgent={handoff.from_agent} toAgent={handoff.to_agent} data={handoff} /> :
      <span className="min-w-0 [overflow-wrap:anywhere]">{zh ? "已切换至" : "Switched to"} {String(switched)}</span>}
    <span className="flex-1 border-t border-border-subtle" />
  </div>;
}
