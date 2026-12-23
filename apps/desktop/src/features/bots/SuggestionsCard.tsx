import { Check, LoaderCircle, ScanSearch } from "lucide-react";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import type { BotSuggestion, PatrolMode, SuggestionAction, WorkbenchBot } from "../../api/types";
import { runtimeSync } from "../../runtime/runtimeSync";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { reportError } from "../agents/dispatch";
import { Icon } from "./DeskControls";

const tags = {
  code_drift: ["代码漂移", "Code drift"],
  stale_worktree: ["工作树", "Worktree"],
  idle_item: ["闲置事项", "Idle work"],
  memory_salvage: ["决策打捞", "Decisions"],
  patrol: ["巡检", "Patrol"],
};

type Action = SuggestionAction["action"];
type Box = { rows: BotSuggestion[]; running?: boolean; quiet?: boolean; acting?: string };
const empty: Box = { rows: [] };

export function usePatrol(bot: WorkbenchBot, writable: boolean, panelOpen: boolean, goHome: () => void) {
  const client = useWorkspaceStore(s => s.client);
  const { canvas_id: cid, id: bid, home_session_id: sid, archived } = bot;
  const [state, setState] = useState<Box & { bid?: string }>(empty);
  const box = !archived && state.bid === bid ? state : empty;
  const active = useRef<symbol | undefined>(undefined);
  const sequence = useRef(0);
  const timer = useRef<number | undefined>(undefined);
  const allowed = !!client && writable && !archived;

  useEffect(() => {
    if (!client?.listBotSuggestions || archived) return;
    const scope = active.current = Symbol();
    setState({ bid, ...empty });
    let poll: number | undefined;
    const refresh = () => {
      window.clearTimeout(poll);
      const id = ++sequence.current;
      void client.listBotSuggestions(cid, bid).then(data => {
        if (active.current !== scope || id !== sequence.current) return;
        setState(prev => ({ ...prev, bid, rows: data.suggestions, running: data.running }));
        if (data.running) poll = window.setTimeout(refresh, 2000);
      }).catch(() => {
        if (active.current === scope && id === sequence.current)
          setState(prev => ({ ...prev, running: false }));
      });
    };
    refresh();
    const unsubscribe = runtimeSync.onBot(cid, refresh);
    return () => {
      active.current = undefined;
      unsubscribe();
      window.clearTimeout(poll);
      window.clearTimeout(timer.current);
    };
  }, [client, cid, bid, archived]);

  async function run(mode: PatrolMode) {
    if (!allowed || box.running) return;
    const scope = active.current;
    ++sequence.current;
    window.clearTimeout(timer.current);
    setState(prev => ({ ...prev, bid, running: true, quiet: false }));
    try {
      const data = await client.runBotLookAround(cid, bid, mode);
      if (active.current !== scope) return;
      ++sequence.current;
      setState(prev => ({ ...prev, rows: data.suggestions, running: false, quiet: data.quiet }));
      if (data.quiet) timer.current = window.setTimeout(() =>
        setState(prev => ({ ...prev, quiet: false })), 2000);
    } catch (error) {
      if (active.current !== scope) return;
      setState(prev => ({ ...prev, running: false }));
      reportError(error);
    }
  }

  async function act(row: BotSuggestion, action: Action) {
    if (!allowed || box.acting) return;
    const scope = active.current;
    setState(prev => ({ ...prev, acting: row.id }));
    try {
      const result = await client.actOnBotSuggestion(cid, bid, row.id, action);
      if (active.current !== scope) return;
      ++sequence.current;
      setState(prev => ({ ...prev, acting: undefined, rows: prev.rows.filter(r => r.id !== row.id) }));
      if (action === "start") {
        const threads = useAgentThreadsStore.getState();
        const draft = threads.draftsBySession[sid];
        threads.setDraft(sid, draft?.trim() ? draft + "\n\n" + result.ask : result.ask);
        goHome();
        requestAnimationFrame(() => {
          if (active.current === scope)
            document.querySelector<HTMLElement>(".desk-main .mc-chat-pane:not([hidden]) .mc-prompt")?.focus();
        });
      }
    } catch (error) {
      if (active.current !== scope) return;
      setState(prev => ({ ...prev, acting: undefined }));
      reportError(error);
    }
  }
  return { ...box, allowed, panelOpen, act, run };
}

export const Patrol = createContext<ReturnType<typeof usePatrol> | null>(null);

export function PatrolButton({ zh }: { zh: boolean }) {
  const patrol = useContext(Patrol);
  if (!patrol?.allowed) return null;
  const label = patrol.running ? (zh ? "巡检中" : "Inspecting")
    : patrol.quiet ? (zh ? "暂无新建议" : "Nothing new") : (zh ? "巡检" : "Look around");
  return <Icon label={label} onClick={() => void patrol.run("quick")}>
    {patrol.running ? <LoaderCircle className="motion-safe:animate-spin" /> : patrol.quiet ? <Check /> : <ScanSearch />}
  </Icon>;
}

export function SuggestionsCard({ zh, welcome = false }: { zh: boolean; welcome?: boolean }) {
  const patrol = useContext(Patrol);
  if (!patrol || (welcome && patrol.panelOpen)) return null;
  const rows = patrol.rows.filter(r => r.status === "open").slice(0, 3);
  if (!rows.length) return null;
  return (
    <section aria-label={zh ? "巡检建议" : "Suggestions"} className="my-3 grid min-w-0 gap-2 text-left">
      {rows.map(row => (
        <article key={row.id} className="min-w-0 rounded-lg border border-border-subtle px-3 py-2 text-xs text-ink-secondary">
          <span>{tags[row.source_kind][zh ? 0 : 1]}</span>
          <div className="mt-1 text-sm font-medium text-ink [overflow-wrap:anywhere]">{row.title}</div>
          <div className="my-1 truncate" title={row.why}>{row.why}</div>
          {patrol.allowed && <div className="flex flex-wrap gap-1">
            <button className="rounded-md bg-surface-muted px-2 py-1 font-medium text-ink hover:underline"
              disabled={!!patrol.acting} title={row.ask} onClick={() => void patrol.act(row, "start")}>
              {zh ? "开始处理" : "Start"}
            </button>
            <button className="rounded-md px-2 py-1 hover:bg-surface-muted hover:text-ink"
              disabled={!!patrol.acting} onClick={() => void patrol.act(row, "dismiss")}>
              {zh ? "忽略" : "Dismiss"}
            </button>
          </div>}
        </article>
      ))}
    </section>
  );
}
