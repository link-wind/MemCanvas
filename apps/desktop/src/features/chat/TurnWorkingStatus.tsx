import { useContext } from "react";
import { FindActive, revealOnMatch } from "./useThreadFind";
import { ReasoningRow } from "./ReasoningRow";
import { ToolRunRow } from "./ToolRunRow";
import { ChevronRight } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { useChatDisclosure } from "./useChatDisclosure";
import { elapsedRef, pauseOffscreen } from "./domTimer";
import { useLiveStream } from "../../stores/useStreamingTextStore";
import type { AgentRunDetail, BotEvent } from "../../api/types";
import type { ThreadRun } from "../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

const phases: Record<string, [string, string]> = {
  connecting: ["连接本机 CLI…", "Connecting to local CLI…"],
  initializing: ["初始化协议…", "Initializing protocol…"],
  resuming_thread: ["恢复线程…", "Resuming thread…"],
  injecting_handoff: ["注入交接上下文…", "Injecting handoff…"],
  starting_turn: ["启动回合…", "Starting turn…"],
  waiting_first_token: ["等待首字输出…", "Waiting for first token…"],
};

type Props = {
  runId: string;
  running: boolean;
  status?: string;
  startedAt?: string;
  finishedAt?: string | null;
  run?: ThreadRun;
  saved?: BotEvent;
  zh: boolean;
  children?: ReactNode;
};

function verdictLabel(status: string, elapsed: number | null, zh: boolean): string {
  if (status === "cancelled" || status === "interrupted") {
    return elapsed !== null
      ? (zh ? `已停止 · ${elapsed}s` : `Stopped · ${elapsed}s`)
      : (zh ? "已停止" : "Stopped");
  }
  if (status === "failed") {
    return elapsed !== null
      ? (zh ? `失败 · ${elapsed}s` : `Failed · ${elapsed}s`)
      : (zh ? "失败" : "Failed");
  }
  if (elapsed === null) return (zh ? "工作记录" : "Activity");
  return (zh ? `已用时 ${elapsed}s` : `Worked for ${elapsed}s`);
}

export function TurnWorkingStatus({ runId, running, status, startedAt, finishedAt, run, saved, zh, children }: Props) {
  const client = useWorkspaceStore((s) => s.client);
  const [expanded, setExpanded] = useChatDisclosure("work", runId);
  const [all, setAll] = useChatDisclosure("work-all", runId);
  const phase = useLiveStream(running, s => s.phaseByRun[runId]);
  const writing = useLiveStream(running, s => !!s.textByRun[runId]);
  const thinking = useLiveStream(running, s => s.timingByRun[runId]?.start != null);
  const [detail, setDetail] = useState<{ client: typeof client; data: AgentRunDetail }>();
  const finding = useContext(FindActive);
  const open = expanded && !running;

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
  const calls = (run?.result?.traces ?? run?.record?.traces ?? []).flatMap(s => s.tool_calls);
  const allCalls = calls.length ? calls : saved?.tool_calls?.length ? saved.tool_calls : steps.flatMap(s => s.tool_calls);
  const coding = run?.result?.coding_summary ?? run?.result?.cost?.coding_summary ??
    run?.record?.cost?.coding_summary ?? loaded?.run.cost?.coding_summary;
  const reasoning = coding?.reasoning_text || saved?.reasoning_text || run?.streamingReasoning;
  const thought = (running || reasoning) && <ReasoningRow running={running} runId={runId} text={reasoning ?? ""} zh={zh}
    started={running ? run?.reasoningStart : undefined}
    duration={coding?.reasoning_duration_ms ?? saved?.reasoning_duration_ms ?? run?.reasoningDuration} />;
  const start = Date.parse(
    startedAt || run?.startedAt || run?.record?.created_at || loaded?.run.created_at || "",
  );
  const end = running
    ? Date.now()
    : Date.parse(finishedAt || run?.finishedAt || run?.record?.finished_at || loaded?.run.finished_at || "");
  let duration = end - start;
  if (!Number.isFinite(duration) && spans.length) {
    // Nested tools overlap their parent spans, so never sum their durations.
    const starts = spans.map((span) => Date.parse(span.started_at));
    duration = Math.max(...spans.map((span, i) => starts[i] + span.duration_ms)) - Math.min(...starts);
  }
  const elapsed = Number.isFinite(duration) ? Math.max(0, Math.floor(duration / 1000)) : null;

  const finalStatus = status || run?.status || loaded?.run.status || "completed";
  const tools = allCalls.length > 0 && <ToolRunRow calls={allCalls} runId={runId}
    started={running && Number.isFinite(start) ? start : undefined}
    elapsed={running ? elapsed : null} status={running ? "running" : finalStatus} zh={zh} />;
  if (tools && (running || finalStatus !== "completed")) return <>{thought}{tools}</>;
  if (running && (thinking || run?.reasoningStart != null && !writing)) return thought;
  if (running) {
    const action = run?.disconnected
      ? zh ? "连接中断" : "Disconnected"
      : writing || run?.streamingText ? (zh ? "正在回复" : "Writing")
      : phases[phase ?? ""]?.[zh ? 0 : 1] ?? (zh ? "处理中" : "Working");
    return (
      <>{thought}<div ref={pauseOffscreen} className="chat-line mc-working-status" role="status" data-status="running">
        <i className="chat-dot motion-safe:animate-pulse" />
        <span className={run?.disconnected ? undefined : "mc-shimmer"}>
          {action}
          {elapsed !== null && <> <span className="mc-elapsed" ref={elapsedRef(start)} /></>}
        </span>
      </div></>
    );
  }

  const lines = spans.map(s => s.name + " · " + Math.round(s.duration_ms) + " ms · " + s.status);
  const summary = verdictLabel(finalStatus, elapsed, zh);

  return (
    <>
      {finalStatus !== "completed" && thought}
      <button
        type="button"
        className="chat-line mc-working-status"
        data-status={finalStatus}
        aria-expanded={open}
        onClick={() => setExpanded(!open)}
      >
        <span>{summary}</span>
        <ChevronRight size={13} />
      </button>
      {(open || finding) && (
        <div className="mc-work-log" data-find-fold hidden={!open} ref={revealOnMatch(() => setExpanded(true))}>
          {finalStatus === "completed" && thought}
          {tools}
          {(!tools && !reasoning || !!children || !!lines.length) && <div className="chat-detail">
            <div data-find-fold ref={revealOnMatch(() => setAll(true))} className={!all && (lines.length > 4 || !!children) ? "chat-preview" : undefined}>
              {lines.length ? lines.map(line => line + "\n") : zh ? "暂无步骤记录" : "No steps recorded"}
            </div>
            {(!!children || lines.length > 4) && (
              <button
                type="button"
                className="chat-secondary"
                onClick={() => setAll(!all)}
              >
                {all ? (zh ? "收起" : "Show less") : zh ? "显示更多" : "Show more"}
              </button>
            )}
            {all && children}
          </div>}
        </div>
      )}
    </>
  );
}
