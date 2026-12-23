import { memo } from "react";
import { useSessions } from "../../stores/threadSelectors";
import { MemoryReceiptRow } from "../chat/MemoryReceiptRow";
import { InlineTurnDiff } from "../chat/InlineTurnDiff";
import { WorkerFollowUp } from "../chat/WorkerFollowUp";
import type { AgentInboxItem, BotEvent, BotTask } from "../../api/types";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { deliveryLabel, eventLabels } from "../coordination/taskActivity";
import { EventRow } from "../chat/EventRow";
import { BriefDetails, InlinePlanCard } from "../chat/InlinePlanCard";
import { Message } from "../chat/Message";
import { currentAttempts } from "./deskModel";
import { Status, statusName } from "./Status";
import { isCoordinatorOnlyEvent } from "./workItems";

const labels: Record<string, [string, string]> = {
  ...eventLabels,
  memory_hit: ["参考记忆", "Memory hit"],
  memory_update: ["记忆更新", "Memory update"],
};

export const TaskEvents = memo(function TaskEvents({
  task,
  workspaceId,
  canvasId,
  drawerOpen,
  events,
  inbox,
  onTask,
  onEdit,
  openSession,
  peek,
  zh,
  sessionId,
}: {
  task: BotTask;
  workspaceId: string;
  canvasId: string;
  drawerOpen: boolean;
  events: BotEvent[];
  inbox: [string, AgentInboxItem][];
  onEdit: (task: BotTask) => void;
  onTask: (task: BotTask, attempt?: string) => void;
  peek: (id: string) => void;
  openSession: (id: string) => void;
  zh: boolean;
  sessionId?: string;
}) {
  const sessions = useSessions([...task.session_ids, ...events.map(e => e.session_id)]);
  const attempts = currentAttempts(task);
  const context = events.filter((e) => e.message_type === "memory_context" && e.memory_hits).at(-1);
  const runIds = new Set(attempts.map((a) => a.run_id));
  const memory = new Map((context?.memory_hits ?? []).map((hit) => [hit.node_id, hit]));
  for (const event of events) {
    if (runIds.has(event.id))
      for (const hit of event.memory_hits ?? []) memory.set(hit.node_id, hit);
  }
  const status =
    task.status === "completed" ? labels["task.completed"][zh ? 0 : 1] : statusName(task.status, zh);
  return (
    <article data-task-events={task.source_id}>
      <Message
        message={{ id: task.source_id, text: task.goal || task.title }}
        sessionId={sessionId}
        zh={zh}
        time={task.created_at}
      />
      <MemoryReceiptRow rowId={task.source_id} hits={[...memory.values()]} zh={zh} />
      {sessionId && !drawerOpen && (
        <InlinePlanCard
          task={task}
          canvasId={canvasId}
          workspaceId={workspaceId}
          zh={zh}
          edit={() => onEdit(task)}
        />
      )}
      {task.draft_status !== "draft" && (
        <EventRow
          icon={<Status status={task.status} zh={zh} />}
          summary={`#${task.number} ${task.title} · ${status}`}
          onOpen={() => onTask(task)}
        />
      )}
      {!!attempts.length && (
        <EventRow
          summary={
            (zh ? "分工进展 · 已验收 " : "Progress · verified ") +
            attempts.filter((a) => a.status === "verified").length +
            "/" +
            attempts.length
          }
        >
          <BriefDetails task={task} canvasId={canvasId} zh={zh} version={events.at(-1)?.cursor} />
        </EventRow>
      )}
      {attempts.map((a) => {
        const session = a.session_id && sessions[a.session_id];
        const state = inbox.find(([, entry]) => entry.run_id === a.run_id)?.[1].kind ?? a.status ?? "pending";
        const name =
          (a.title || (session && session.title) || a.item_key) + (a.attempt > 1 ? "#" + a.attempt : "");
        const result = events.find((e) => e.id === a.run_id);
        return (
          <div key={a.attempt_id} data-worker={a.attempt_id} data-run={a.run_id ?? undefined}>
            <div className="chat-worker-row">
              <EventRow
                summary={name + " · " + statusName(state, zh)}
                icon={<Status status={state} zh={zh} />}
              >
                {result?.summary && <p>{result.summary.slice(-320)}</p>}
                <button className="chat-secondary" onClick={() => onTask(task, a.attempt_id)}>
                  {zh ? "查看分工" : "View task"}
                </button>
                {a.session_id && (
                  <button className="chat-secondary" onClick={() => openSession(a.session_id!)}>
                    {zh ? "打开会话" : "Open chat"}
                  </button>
                )}
                {attempts
                  .filter((dep) => a.waiting_for?.includes(dep.attempt_id))
                  .map((dep) => (
                    <button
                      key={dep.attempt_id}
                      className="chat-secondary"
                      onClick={() => onTask(task, dep.attempt_id)}
                    >
                      {zh ? "等待验收" : "Awaiting verification"} · {dep.title || dep.item_key}
                    </button>
                  ))}
              </EventRow>
              {a.session_id && (
                <button className="chat-secondary" onClick={() => peek(a.session_id!)}>
                  {zh ? "速览" : "Peek"}
                </button>
              )}
              {sessionId && <WorkerFollowUp taskId={task.source_id} worker={a} zh={zh} />}
            </div>
            {result && (
              <InlineTurnDiff
                files={result.changed_file_stats}
                runId={result.id}
                sessionId={sessionId}
                worker={a}
                taskId={task.source_id}
                zh={zh}
              />
            )}
            {a.memory_candidates?.map((candidate) => (
              <MemoryReceiptRow key={candidate.id} candidate={candidate} readOnly={!sessionId} zh={zh} />
            ))}
          </div>
        );
      })}
      {events.map((e) => {
        const kind = e.message_type;
        if (kind === "directed_message")
          return (
            <div key={e.id} data-feedback="">
              <Message
                message={{ id: e.id, text: e.summary }}
                time={e.created_at}
                sessionId={sessionId}
                zh={zh}
              />
              <EventRow summary={deliveryLabel(e.status, zh)} />
            </div>
          );
        if (
          !kind ||
          ![
            "agent_qa",
            "follow_up",
            "plan.confirmed",
            "chat",
            "memory_hit",
            "memory_update",
            "completion_report",
            "coordinator.review",
            "question",
            "progress",
          ].includes(kind)
        )
          return null;
        const who = sessions[e.session_id]?.title;
        if (kind === "plan.confirmed") return <EventRow key={e.id} summary={labels[kind][zh ? 0 : 1]} />;
        const payload = e.payload ?? {};
        const question = String(payload.question ?? "");
        const answer = String(payload.answer ?? e.summary);
        const source = String(payload.source_ref ?? "");
        const notes = Array.isArray(payload.observations) ? payload.observations : [];
        if (kind === "follow_up") {
          const reply = events.find(
            (row) =>
              row.id === payload.follow_up_run_id &&
              row.session_id === e.session_id &&
              row.follow_up_of_attempt_id === payload.follow_up_of_attempt_id,
          );
          return (
            <div key={e.id} data-follow-up={payload.follow_up_of_attempt_id as string}>
              <EventRow
                summary={[zh ? "只读追问" : "Read-only follow-up", who, question || e.summary]
                  .filter(Boolean)
                  .join(" · ")}
              >
                {question || e.summary} · {String(payload.resume_mode ?? "")}
              </EventRow>
              {reply && <MemoryReceiptRow rowId={reply.id} hits={reply.memory_hits} zh={zh} />}
              {reply?.summary && (
                <Message
                  message={{ id: reply.id + ":answer", text: reply.summary }}
                  sessionId={sessionId}
                  zh={zh}
                >
                  <div className="whitespace-pre-wrap">{reply.summary}</div>
                </Message>
              )}
              {reply && reply.status !== "completed" && (
                <small role="status">{statusName(reply.status, zh)}</small>
              )}
            </div>
          );
        }
        if (kind === "agent_qa")
          return (
            <EventRow
              key={e.id}
              visibility="coordinator_only"
              summary={[labels[kind][zh ? 0 : 1], who, question || answer].filter(Boolean).join(" · ")}
            >
              <p>{question}</p>
              <p>{answer}</p>
              {e.status === "pending_no_midrun_input" && <p>{deliveryLabel(e.status, zh)}</p>}
              {source && (
                <p>
                  {payload.source_kind === "project_memory"
                    ? zh
                      ? "项目记忆"
                      : "Project memory"
                    : zh
                      ? "已确认规则"
                      : "Confirmed rule"}{" "}
                  · {source}
                </p>
              )}
              {sessionId && (
                <button
                  className="chat-secondary"
                  onClick={() => {
                    const store = useAgentThreadsStore.getState();
                    const draft = store.draftsBySession[sessionId];
                    const quote = [question, answer, source].filter(Boolean).join("\n").replace(/^/gm, "> ");
                    store.setDraft(
                      sessionId,
                      (draft ? draft + "\n" : "") + quote + "\n" + (zh ? "纠正规则：" : "Correction: "),
                    );
                  }}
                >
                  {zh ? "引用并纠正" : "Quote and correct"}
                </button>
              )}
            </EventRow>
          );
        return (
          <EventRow
            key={e.id}
            visibility={isCoordinatorOnlyEvent(e) ? "coordinator_only" : "user_facing"}
            summary={[labels[kind][zh ? 0 : 1], who, e.summary].filter(Boolean).join(" · ")}
          >
            {e.summary}
            {kind === "coordinator.review" &&
              notes.map((note, i) => (
                <p key={i}>
                  {String(note?.key ?? "")} · {String(note?.note ?? "")}
                </p>
              ))}
          </EventRow>
        );
      })}
    </article>
  );
});
