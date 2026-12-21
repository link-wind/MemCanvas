import type { CoordinationEventRecord as Event, CoordinationPlanItem as Item, TaskSnapshot } from "../../api/types";
import type { MemCanvasApiClient } from "../../api/client";

export async function readActivity(client: Pick<MemCanvasApiClient, "listTaskMessages">,
  task: TaskSnapshot["task"], after: number, watermark: number, cancelled: () => boolean) {
  const result: Event[] = [];
  let cursor = after;
  while (cursor < watermark && !cancelled()) {
    const page = await client.listTaskMessages(task.id, cursor, 100);
    if (page.next_cursor <= cursor || page.events.some(row =>
      row.task_id !== task.id || row.canvas_id !== task.canvas_id || row.cursor > page.next_cursor)) {
      throw new Error("Inconsistent task history");
    }
    result.push(...page.events.filter(row => row.cursor > cursor && row.cursor <= watermark));
    cursor = Math.min(page.next_cursor, watermark);
    if (!page.has_more) break;
  }
  return { result, cursor };
}

export function mergeEvents(previous: Event[], updates: Event[]) {
  const events = new Map(previous.map(row => [row.event_id, row]));
  for (const row of updates) events.set(row.event_id, row);
  return Array.from(events.values()).sort((a, b) => a.cursor - b.cursor);
}

type Turn = { key: string; item: Item; event?: never } | { key: string; event: Event; item?: never };
const transitions = new Set(["dispatch.started", "dispatch.failed", "dispatch.uncertain", "failed",
  "completion_report", "interrupted", "cancelled", "awaiting_verification", "verification", "uncertain"]);

// Current controls come exclusively from the snapshot. Older attempts, late
// reports and user messages are read-only, even if they have the newest cursor.
export function conversation(snapshot: TaskSnapshot, events: Event[]): Turn[] {
  const current = new Map(snapshot.items.map(item => [item.attempt_id, item]));
  const last = new Map<string, string>();
  const rows = events.filter(e => e.canvas_id === snapshot.task.canvas_id && e.task_id === snapshot.task.id
    && !snapshot.briefing?.reviews.some(review => review.event_id === e.event_id)
    && !["heartbeat", "dispatch", "draft.saved"].includes(e.message_type));
  for (const e of rows) {
    if (e.attempt_id && current.has(e.attempt_id) && transitions.has(e.message_type)
      && (e.sender_kind === "system" || e.message_type === "verification" && e.sender_kind === "user")
      && e.delivery_status === "recorded") last.set(e.attempt_id, e.event_id);
  }
  const turns: Turn[] = [];
  for (const event of rows) {
    const item = event.attempt_id ? current.get(event.attempt_id) : undefined;
    if (item && last.get(item.attempt_id) === event.event_id) {
      turns.push({ key: item.attempt_id, item });
    } else turns.push({ key: event.event_id, event });
  }
  for (const item of snapshot.items) {
    if (!last.has(item.attempt_id)) turns.push({ key: item.attempt_id, item });
  }
  return turns;
}

export function deliveryLabel(status: string, zh: boolean) {
  const names: Record<string, [string, string]> = {
    recorded_review_feedback: ["已记录为验收反馈", "Recorded as review feedback"],
    pending_no_midrun_input: ["已记录，未送达运行中的 Agent", "Recorded, not delivered to the running agent"],
    undeliverable_stale_attempt: ["尝试已失效，未送达", "Attempt expired, not delivered"],
    audit_only_stale_attempt: ["历史尝试，仅留档", "Previous attempt, history only"],
    recorded: ["已记录", "Recorded"],
  };
  return names[status]?.[zh ? 0 : 1] ?? status;
}

export const eventLabels: Record<string, [string, string]> = {
  "coordinator.review": ["已复盘分工", "Assignments reviewed"],
  "draft.saved": ["已保存草案", "Draft saved"], "plan.confirmed": ["已确认分工", "Plan confirmed"], plan_revised: ["分工已修订", "Plan revised"],
  "plan.stale": ["基线变化，需重新核对", "Baseline changed, review required"],
  "context.blocked": ["项目依据需要复核", "Context needs review"],
  "dispatch.started": ["开始执行", "Started"], "dispatch.failed": ["启动失败", "Start failed"],
  "dispatch.uncertain": ["启动结果待复核", "Check launch outcome"],
  completion_report: ["提交了交付结果", "Reported results"], verification: ["通过验收", "Verified"],
  retry: ["重新派发", "Retried"], failed: ["执行失败", "Failed"], cancelled: ["已取消", "Cancelled"],
  stopping: ["正在停止", "Stopping"], interrupted: ["已中断", "Interrupted"],
  uncertain: ["待复核", "Needs review"], awaiting_verification: ["待验收", "Ready for review"],
  escalation: ["请求决策", "Decision requested"], decision_resolved: ["已处理决策", "Decision handled"],
  "task.completed": ["全部分工已验收", "All assignments verified"],
  "task.pause": ["已暂停新派工", "Dispatch paused"], "task.resume": ["已恢复派工", "Dispatch resumed"],
  "task.cancel": ["已请求取消任务", "Cancellation requested"], "task.cancelled": ["任务已取消", "Task cancelled"],
  "draft.cancelled": ["已取消草案", "Draft cancelled"], "draft.rejected": ["已退回草案", "Draft rejected"],
  agent_qa: ["协作问答", "Agent Q&A"], memory_context: ["项目记忆", "Project memory"],
  follow_up: ["跟进", "Follow-up"],
  progress: ["进展", "Progress"], chat: ["留言", "Note"], question: ["提问", "Question"],
  directed_message: ["反馈", "Feedback"],
};

