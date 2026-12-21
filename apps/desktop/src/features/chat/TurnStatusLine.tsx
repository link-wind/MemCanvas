import { ChevronRight } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { create } from "zustand";
import type { AgentRunDetail } from "../../api/types";
import type { ThreadRun } from "../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

// Keep only disclosure state across remounts. Run contents stay with the current client.
const useExpanded = create<{ byRun: Map<string, "preview" | "all"> }>(() => ({ byRun: new Map() }));
function display(id: string, mode?: "preview" | "all") {
  useExpanded.setState((state) => {
    const byRun = new Map(state.byRun);
    if (mode) byRun.set(id, mode);
    else byRun.delete(id);
    return { byRun };
  });
}

type Props = {
  runId: string;
  running: boolean;
  startedAt?: string;
  finishedAt?: string | null;
  run?: ThreadRun;
  zh: boolean;
  children?: ReactNode;
};

export function TurnStatusLine({ runId, running, startedAt, finishedAt, run, zh, children }: Props) {
  const client = useWorkspaceStore((s) => s.client);
  const mode = useExpanded((s) => s.byRun.get(runId));
  const [now, setNow] = useState(Date.now);
  const [detail, setDetail] = useState<{ client: typeof client; data: AgentRunDetail }>();
  const open = !!mode && !running;
  useEffect(() => {
    if (!running) return;
    if (mode) display(runId);
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [running, runId, mode]);
  const loaded = detail?.client === client && detail?.data.run.id === runId ? detail.data : undefined;
  useEffect(() => {
    if (!open || loaded || !client?.getAgentRun) return;
    let current = true;
    void client
      .getAgentRun(runId)
      .then((data) => {
        if (current && data.run.id === runId) setDetail({ client, data });
      })
      .catch(() => {
        /* The local trace remains readable offline. */
      });
    return () => {
      current = false;
    };
  }, [open, loaded, runId, client]);

  const spans = loaded?.spans ?? [];
  const steps = run?.liveSteps.length
    ? run.liveSteps
    : (run?.result?.traces ?? loaded?.run.traces ?? run?.record?.traces ?? []);
  const start = Date.parse(
    startedAt || run?.startedAt || run?.record?.created_at || loaded?.run.created_at || "",
  );
  const end = running
    ? now
    : Date.parse(finishedAt || run?.finishedAt || run?.record?.finished_at || loaded?.run.finished_at || "");
  let duration = end - start;
  if (!Number.isFinite(duration) && spans.length) {
    // Nested tools overlap their parent spans, so never sum their durations.
    const starts = spans.map((span) => Date.parse(span.started_at));
    duration = Math.max(...spans.map((span, i) => starts[i] + span.duration_ms)) - Math.min(...starts);
  }
  const elapsed = Number.isFinite(duration) ? Math.max(0, Math.floor(duration / 1000)) : null;
  if (running) {
    const tool = steps.at(-1)?.tool_calls.find((call) => call.status === "running");
    const action = run?.disconnected
      ? zh
        ? "连接中断"
        : "Disconnected"
      : tool?.name || (run?.streamingText ? (zh ? "正在回复" : "Writing") : zh ? "正在处理" : "Working");
    return (
      <div className="chat-line" role="status">
        <i className="chat-dot" />
        <span>
          {action}
          {elapsed !== null && (zh ? ` · ${elapsed} 秒` : ` · ${elapsed}s`)}
        </span>
      </div>
    );
  }
  const lines = !open
    ? []
    : spans.length
      ? spans.map((s) => `${s.name} · ${Math.round(s.duration_ms)} ms · ${s.status}`)
      : steps.map((s) => `#${s.step} ${s.tool_calls.map((c) => c.name).join(" · ")}`);
  const summary =
    elapsed === null
      ? zh
        ? "工作记录"
        : "Activity"
      : zh
        ? `已工作 ${elapsed} 秒`
        : `Worked for ${elapsed}s`;
  return (
    <>
      <button
        type="button"
        className="chat-line"
        aria-expanded={open}
        onClick={() => display(runId, open ? undefined : "preview")}
      >
        <span>{summary}</span>
        <ChevronRight size={13} />
      </button>
      {open && (
        <div className="chat-detail">
          <div className={mode === "preview" && (lines.length > 4 || !!children) ? "chat-preview" : undefined}>
            {lines.join("\n") || (zh ? "暂无步骤记录" : "No steps recorded")}
          </div>
          {(!!children || lines.length > 4) && (
            <button
              type="button"
              className="chat-secondary"
              onClick={() => display(runId, mode === "all" ? "preview" : "all")}
            >
              {mode === "all" ? (zh ? "收起" : "Show less") : zh ? "显示更多" : "Show more"}
            </button>
          )}
          {mode === "all" && children}
        </div>
      )}
    </>
  );
}
