import { SuggestionsCard } from "./SuggestionsCard";
import { RideAlongBadge } from "../chat/RideAlongBadge";
import { BotOfferCard, stripBotOffer } from "../bots/BotOfferCard";
import { PendingMessage } from "../chat/PendingMessage";
import { MemoryUpdatedRow } from "../chat/MemoryUpdatedRow";
import { useRef } from "react";
import type { BotEvent } from "../../api/types";
import { replaceRecordEntries, useEntityEntry } from "../../stores/keyed";
import { useSessions, useSessionRuns } from "../../stores/threadSelectors";
import { MemoryReceiptRow } from "../chat/MemoryReceiptRow";
import { InlineTurnDiff } from "../chat/InlineTurnDiff";
import { ArrowUpRight, ChevronRight, ListChecks } from "lucide-react";
import { EventRow } from "../chat/EventRow";
import { TurnWorkingStatus } from "../chat/TurnWorkingStatus";
import { CalmCard } from "../chat/CalmCard";
import { TimelineViewport, type Reading } from "./TimelineViewport";
import { Message, followUps } from "../chat/Message";
import { TaskEvents } from "./TaskEvents";
import { Status, statusName } from "./Status";
import { timelineRows } from "./timelineRows";
import type { AgentInboxItem, AgentSession, BotTask, BotView, WorkbenchBot } from "../../api/types";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { MarkdownView } from "../inspector/MarkdownView";
import { InboxPrompt } from "../agents/AgentsStage";
import { reportError } from "../agents/dispatch";

export function Timeline({
  bot,
  view,
  reading,
  tasks,
  zh,
  openSession,
  peek,
  more,
  onTask,
  onEdit,
  inbox,
  inlineGoal,
  drawerTask,
  newPlan,
  visible,
}: {
  reading: Map<string, Reading>;
  bot: WorkbenchBot;
  view: BotView;
  tasks: BotTask[];
  zh: boolean;
  peek: (id: string) => void;
  openSession: (id: string) => void;
  more: () => Promise<unknown>;
  onEdit: (t: BotTask) => void;
  onTask: (t: BotTask, attempt?: string) => void;
  inbox: [string, AgentInboxItem][];
  inlineGoal?: React.ReactNode;
  drawerTask?: string | null;
  newPlan: () => void;
  visible: boolean;
}) {
  const ids = [bot.home_session_id, ...tasks.flatMap(t => t.session_ids)];
  const sessionsById = useSessions([...ids, ...view.timeline.map(e => e.session_id), ...inbox.map(([, i]) => i.session_id)]);
  const runsById = useSessionRuns(ids);
  const activeHomeRunId = useEntityEntry(useAgentThreadsStore, "activeRunBySession", bot.home_session_id);
  const reconnect = useAgentThreadsStore(s => s.reconnect);
  const { focusCanvasNode, showDeskTool } = useWorkspaceStore.getState();
  const nodes = useCanvasStore((s) => s.detail?.nodes);
  const rewound = useAgentThreadsStore(s => s.rewoundBySession[bot.home_session_id]);
  const delivery = useAgentThreadsStore(s => s.deliveryBySession[bot.home_session_id]);
  const { rows, messages, ownerOf, groups } = timelineRows(view, bot, tasks, runsById, inbox, rewound);
  const latest = rows.filter(row => row.summary && !ownerOf(row)).at(-1);
  // timelineRows rebuilds arrays when a token arrives. Keep unrelated task
  // groups referentially stable so memoized task cards can skip that update.
  const previous = useRef<Record<string, BotEvent[]>>({});
  const grouped = replaceRecordEntries(previous.current, Object.fromEntries(groups));
  previous.current = grouped;
  const sessionId = view.writable && !bot.archived ? bot.home_session_id : undefined;
  function label(session?: AgentSession) {
    return session?.title || (zh ? "来源会话" : "Source session");
  }
  return (
    <TimelineViewport
      botId={bot.id}
      reading={reading}
      visible={visible}
      count={rows.length + tasks.length + inbox.length}
      last={rows.at(-1)}
      snapKey={delivery?.body.idempotency_key ?? activeHomeRunId}
      messages={messages}
      more={view.before ? more : undefined}
      zh={zh}
    >
      {!delivery && !inlineGoal && !rows.length && !tasks.length && !inbox.length && (
        <div className="desk-welcome">
          <h1>{zh ? "想让这个项目完成什么？" : "What should this project accomplish?"}</h1>
          <p className="[overflow-wrap:anywhere]">
            {bot.role ||
              (zh
                ? "给我一个目标，或从项目结构里选择要分工的模块。"
                : "Describe a goal or select modules from project memory.")}
          </p>
          <button className="desk-link" onClick={newPlan}>
            <ListChecks />
            {zh ? "起草分工" : "Plan work"}
          </button>
          <button className="desk-link" onClick={() => showDeskTool("canvas")}>
            <ArrowUpRight />
            {zh ? "查看项目结构" : "Project structure"}
          </button>
          <SuggestionsCard zh={zh} welcome />
        </div>
      )}
      {tasks.length > 0 && (
        <details className="desk-work">
          <summary>
            <ChevronRight />
            {zh ? "工作记录" : "Work history"} · {tasks.length}
          </summary>
          {tasks.map((t) => (
            <div key={t.number} data-task={t.number} tabIndex={-1}>
              {t.kind === "plan" ? (
                <div className="desk-link">
                  <span>{zh ? "原计划" : "Legacy plan"}</span> #{t.number} {t.title}
                  <small>{zh ? "只读归档" : "Read-only archive"} · {t.status}</small>
                </div>
              ) : (
                <button className="desk-link" onClick={() => onTask(t)}>
                  <Status status={t.status} zh={zh} />#{t.number} {t.title}
                </button>
              )}
              {t.attempts.map((a) => (
                <div key={a.attempt_id} className="pl-5">
                  <button
                    className="desk-link"
                    disabled={!a.session_id}
                    onClick={() => a.session_id && openSession(a.session_id)}
                  >
                    {a.item_key || a.node_id} · {zh ? "尝试" : "Attempt"} {a.attempt} ·{" "}
                    {a.session_id ? label(sessionsById[a.session_id]) : zh ? "尚未派发" : "Not started"}
                  </button>
                </div>
              ))}
            </div>
          ))}
        </details>
      )}
      {rows.map((r) => {
        const task = ownerOf(r);
        if (task?.kind === "task") {
          return (
            <TaskEvents
              key={task.source_id}
              task={task}
              workspaceId={view.workspace_id}
              canvasId={view.canvas_id}
              drawerOpen={drawerTask === task.source_id}
              events={grouped[task.source_id]}
              zh={zh}
              onTask={onTask}
              onEdit={onEdit}
              inbox={inbox}
              openSession={openSession}
              peek={peek}
              sessionId={sessionId}
            />
          );
        }
        const run = runsById[r.id];
        const answer = stripBotOffer(r.summary, r.bot_offer);
        const source = sessionsById[r.session_id];
        return (
          <article key={r.id} tabIndex={-1} data-run={r.id}>
            {task ? (
              <EventRow
                summary={`#${task.number} ${task.title} · ${statusName(r.status, zh)}`}
                icon={<Status status={r.status} zh={zh} />}
              >
                <p>{answer.slice(-480)}</p>
                <button className="chat-secondary" onClick={() => onTask(task)}>
                  {task.title}
                </button>
                <button className="chat-secondary" onClick={() => openSession(r.session_id)}>
                  {label(source)}
                </button>
              </EventRow>
            ) : (
              <>
                {r.prompt && (
                  <Message
                    message={{ id: r.id, text: r.prompt }}
                    runId={!activeHomeRunId && r.status !== "running" && !r.follow_up_of_attempt_id ? r.id : undefined}
                    time={r.created_at}
                    sessionId={sessionId}
                    zh={zh}
                  />
                )}
                {followUps(run).map((input) => (
                  <Message key={input.id} message={input} sessionId={sessionId} zh={zh} />
                ))}
                {!!r.ride_along?.length && <RideAlongBadge entries={r.ride_along} zh={zh} />}
                <MemoryReceiptRow rowId={r.id} hits={r.memory_hits} zh={zh} />
                <TurnWorkingStatus
                  runId={r.id}
                  run={run}
                  saved={r}
                  running={r.status === "running"}
                  status={r.status}
                  startedAt={r.created_at}
                  finishedAt={r.finished_at}
                  zh={zh}
                />
                {answer && (
                  <Message
                    message={{ id: r.id + ":answer", text: answer }}
                    runId={r.status !== "running" ? r.id : undefined}
                    latest={r === latest}
                    time={r.finished_at ?? undefined}
                    sessionId={sessionId}
                    zh={zh}
                  >
                    <MarkdownView
                      streaming={r.status === "running"}
                      content={answer}
                      nodes={nodes ?? []}
                      onFocusNode={(id) => focusCanvasNode(id, bot.canvas_id)}
                    />
                  </Message>
                )}
                <MemoryUpdatedRow canvasId={bot.canvas_id} runId={r.id} updates={r.memory_updates} zh={zh} />
                {r.status !== "running" && (!r.summary || r.status !== "completed") && (
                  <small role="status" className="desk-meta">
                    <Status status={r.status} zh={zh} />
                    {run?.error || statusName(r.status, zh)}
                  </small>
                )}
              </>
            )}
            {r.bot_offer && <BotOfferCard offer={r.bot_offer} canvasId={bot.canvas_id} runId={r.id} zh={zh} />}
            <InlineTurnDiff files={r.changed_file_stats} runId={r.id} sessionId={sessionId} zh={zh} />
            {run?.gap && (
              <small>{zh ? "部分输出已超出回放范围" : "Some output is no longer available."}</small>
            )}
            {run?.disconnected && (
              <button className="desk-link" onClick={() => void reconnect(r.id).catch(reportError)}>
                {zh ? "重新连接" : "Reconnect"}
              </button>
            )}
          </article>
        );
      })}
      <PendingMessage sid={bot.home_session_id} zh={zh} />
      {inlineGoal}
      {inbox.map(([key, item]) => (
        <CalmCard key={key} questionId={key}>
          {item.session_id ? (
            <button className="desk-link" onClick={() => openSession(item.session_id!)}>
              <Status status={item.kind} zh={zh} />
              {label(sessionsById[item.session_id])} · {statusName(item.kind, zh)}
            </button>
          ) : (
            <div className="desk-link">
              <Status status={item.kind} zh={zh} />
              {statusName(item.kind, zh)}
            </div>
          )}
          <InboxPrompt item={item} inline />
        </CalmCard>
      ))}
    </TimelineViewport>
  );
}
