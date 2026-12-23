import { useStreamingTextStore } from "../../stores/useStreamingTextStore";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { ArrowUp, CheckCheck, CircleAlert, GitBranch, ListChecks, MessageSquare, Play, RotateCcw } from "lucide-react";
import type { CoordinationEventRecord as Event, CoordinationPlanItem as Item, TaskSnapshot } from "../../api/types";
import { isImeComposing } from "../../components/ui";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useSessionDraft } from "../../stores/useSessionDraft";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { reportError } from "../agents/dispatch";
import { conversation, eventLabels, deliveryLabel, mergeEvents, readActivity } from "./taskActivity";

function TaskEvent({ event, snapshot, zh, open }: {
  event: Event; snapshot: TaskSnapshot; zh: boolean; open: (session: string) => void;
}) {
  const kind = event.message_type;
  if (kind === "coordinator.review") {
    const notes = event.payload.observations as {key: string; note: string}[];
    return <details className="coord-event coord-summary" data-event={event.event_id}>
      <summary>{zh ? "历史复盘" : "Previous review"} · {event.payload.coding_agent === "claude" ? "Claude Code" : "Codex"} · v{event.plan_revision} · {new Date(event.created_at).toLocaleString()}</summary>
      <p>{event.content}</p>
      {notes.map(note => <p key={note.key}>{note.key} · {note.note}</p>)}
    </details>;
  }
  const humanNote = ["user", "human"].includes(event.sender_kind) && ["directed_message", "chat"].includes(kind);
  const attempt = snapshot.attempts.find(a => a.id === event.attempt_id);
  const item = snapshot.items.find(i => i.id === attempt?.item_id);
  const label = eventLabels[kind]?.[zh ? 0 : 1] ?? kind;
  const history = attempt && attempt.id !== item?.attempt_id;
  const name = attempt ? (item?.title || attempt.item_key) + " · #" + attempt.attempt : "";
  const Icon = kind === "retry" ? RotateCcw : kind === "dispatch.started" ? Play :
    kind === "plan.confirmed" ? ListChecks : kind === "verification" || kind === "task.completed" ?
      CheckCheck : kind.includes("failed") || kind === "interrupted" ? CircleAlert : MessageSquare;
  const title = attempt?.session_id ? <button type="button" onClick={() => open(attempt.session_id!)}>{name}</button> : name;
  const timestamp = new Date(event.created_at);
  const repeated = !history && kind === "completion_report" && event.sender_kind === "system" &&
    !!event.content && attempt?.handoff?.summary?.startsWith(event.content);
  const detail = typeof event.payload?.error === "string" ? event.payload.error : "";
  return <div data-event={event.event_id} className={humanNote ? "coord-feedback" : "coord-event"}>
    <div className="coord-event-line">
      <Icon size={13} aria-hidden />
      {label}{kind.startsWith("plan.") && " v" + event.plan_revision} {title}
      {history && <small>{zh ? "历史尝试" : "Previous attempt"}</small>}
      {(humanNote || event.delivery_status !== "recorded") && <span>{deliveryLabel(event.delivery_status, zh)}</span>}
      {Number.isFinite(timestamp.valueOf()) && <time dateTime={event.created_at} title={timestamp.toLocaleString()}>
        {timestamp.toLocaleTimeString(zh ? "zh-CN" : "en-GB", {hour: "2-digit", minute: "2-digit"})}
      </time>}
    </div>
    {!repeated && kind !== "plan_revised" && (event.content || detail) && <p>{event.content || detail}</p>}
  </div>;
}

export function LiveProgress({ item, zh }: { item: Item; zh: boolean }) {
  const run = useAgentThreadsStore(s => item.run_id ? s.runsById[item.run_id] : undefined);
  const last = run?.liveSteps.at(-1);
  const tools = last?.tool_calls.map(c => c.name).join(" · ");
  const text = useStreamingTextStore(s => run?.status === "running" ? s.textByRun[run.id] : undefined);
  const output = text || run?.streamingText || last?.assistant_content;
  if (item.status !== "running" || !run || run.sessionId !== item.session_id) return null;
  return <div className="coord-progress">
    {run.disconnected && <span role="status">{zh ? "连接已断开，显示上次进展" : "Disconnected. Showing last update."}</span>}
    {tools && <code>{tools}</code>}
    {output && <p>{output.length > 320 ? "…" : ""}{output.slice(-320)}</p>}
  </div>;
}

export function TaskConversation({ snapshot, zh, renderItem, open, receipt }: {
  snapshot: TaskSnapshot; zh: boolean; renderItem: (item: Item) => ReactNode;
  open: (session: string) => void; receipt: Event | null;
}) {
  const client = useWorkspaceStore(s => s.client);
  const cursor = useRef(0);
  const [events, setEvents] = useState<Event[]>([]);
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const [limit, setLimit] = useState(24);
  const {task, event_watermark: watermark} = snapshot;
  useEffect(() => {
    if (!client || watermark <= cursor.current) return;
    let cancelled = false;
    void readActivity(client, task, cursor.current, watermark, () => cancelled).then(page => {
      if (cancelled) return;
      cursor.current = page.cursor;
      setEvents(prev => mergeEvents(prev, page.result));
      setFailed(false);
    }).catch(() => { if (!cancelled) setFailed(true); });
    return () => { cancelled = true; };
  }, [client, task.id, task.canvas_id, watermark, retry]);
  const turns = conversation(snapshot, receipt ? mergeEvents(events, [receipt]) : events);
  const older = Math.max(0, turns.filter(turn => turn.event).length - limit);
  let seen = 0;
  return <div className="coord-trace-list" role="region" aria-label={zh ? "任务对话" : "Task conversation"}>
    {failed && <button className="desk-link" onClick={() => setRetry(n => n + 1)}>
      {zh ? "协作记录读取失败，重试" : "Retry loading activity"}</button>}
    {!!older && <button className="desk-link" onClick={() => setLimit(n => n + 50)}>
      {zh ? `查看更早的 ${older} 条记录` : `Show earlier activity (${older})`}</button>}
    {turns.map(turn => turn.item ? renderItem(turn.item) : seen++ < older ? null :
      <TaskEvent key={turn.key} event={turn.event} snapshot={snapshot} zh={zh} open={open} />)}
  </div>;
}

export function FeedbackComposer({ snapshot, zh, targetId, select, sent }: {
  snapshot: TaskSnapshot; zh: boolean; targetId: string; select: (id: string) => void; sent: (event: Event) => void;
}) {
  const t = (cn: string, en: string) => zh ? cn : en;
  const client = useWorkspaceStore(s => s.client);
  const recipients = snapshot.items.filter(i => ["running","awaiting_verification"].includes(i.status));
  const item = recipients.find(i => i.attempt_id === targetId);
  const target = snapshot.attempts.find(a => a.id === item?.attempt_id);
  const [note, setNote] = useSessionDraft(["feedback", snapshot.task.id, targetId], "", snapshot.task.canvas_id);
  const [sending, setSending] = useState(false);
  const pending = useRef(false);
  const [status, setStatus] = useState<Event | null>(null);
  const key = useRef<{ target: string; text: string; id: string } | null>(null);
  if (snapshot.task.cancel_requested || (!recipients.length && !note)) return null;
  const text = note.trim();
  async function submit() {
    if (!client || !target || !text || pending.current) return;
    pending.current = true;
    setSending(true);
    if (!key.current || key.current.target !== target.id || key.current.text !== text) {
      key.current = { target: target.id, text, id: "ui_" + crypto.randomUUID() };
    }
    try {
      const event = await client.postTaskMessage(snapshot.task.id, {
        message_type: "directed_message", sender_kind: "user", sender_id: "human",
        recipient_kind: "attempt", recipient_id: target.id, plan_revision: target.plan_revision,
        item_id: target.item_id, attempt_id: target.id, run_id: target.run_id,
        idempotency_key: key.current.id, content: text,
      });
      if (useWorkspaceStore.getState().client !== client || event.task_id !== snapshot.task.id ||
        event.attempt_id !== target.id || event.recipient_id !== target.id) return;
      key.current = null;
      if (event.delivery_status !== "undeliverable_stale_attempt") setNote(old => old === note ? "" : old);
      setStatus(event);
      sent(event);
    } catch (error) {
      reportError(error);
    } finally {
      pending.current = false;
      setSending(false);
    }
  }
  return <div className="coord-composer">
    <div className="coord-recipient">
      <select aria-label={t("选择收件尝试", "Recipient attempt")} disabled={sending} value={targetId}
        onChange={e => select(e.target.value)}>
        <option value="">{t("选择反馈对象", "Choose recipient")}</option>
        {targetId && !target && <option disabled value={targetId}>{t("该尝试已结束", "Attempt ended")}</option>}
        {recipients.map(i => <option key={i.attempt_id} value={i.attempt_id}>{i.title || i.item_key} · #{i.attempt}</option>)}
      </select>
      {target?.checkout_id && <span title={target.checkout_id}><GitBranch size={12}/>{target.checkout_id.slice(0, 11)}</span>}
      <small role="status">{status?.attempt_id === targetId && !note ? deliveryLabel(status.delivery_status, zh) :
        item?.status === "running" ? t("仅记录，不会插入运行", "Saved only, no live input") :
        target ? t("仅记录验收反馈", "Review feedback only") : t("仅向所选尝试记录反馈", "For the selected attempt only")}</small>
    </div>
    <div className="coord-note-input">
      <textarea aria-label={t("定向消息内容", "Directed message")} rows={1} maxLength={16000}
        placeholder={t("补充说明或验收意见…", "Add feedback…")} readOnly={!target || sending}
        value={note} onChange={e => setNote(e.target.value)}
        onKeyDown={e => {
          if (!isImeComposing(e) && e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
            e.preventDefault();
            void submit();
          }
        }} />
      <button aria-label={t("记录反馈", "Record feedback")} disabled={!target || !text || sending}
        onClick={() => void submit()}><ArrowUp size={16}/></button>
    </div>
  </div>;
}
