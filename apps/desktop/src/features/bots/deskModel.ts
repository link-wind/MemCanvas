import type { AgentInboxItem, BotTask, BotView, WorkbenchBot } from "../../api/types";
import type { ThreadRun } from "../../stores/useAgentThreadsStore";
import { toWorkState, type WorkState } from "./workItems";

type Group = "working" | "planned" | "closed";
const attention = ["decision", "question", "approval", "failed", "uncertain", "interrupted", "awaiting_verification"];

// Task lifecycle and worker states are separate. Use the same visible priority
// for the conversation header, the task directory and the Bot sidebar.
export function taskAttention(status: string, states: Iterable<string>) {
  if (status === "completed" || status === "cancelled") return status;
  const values = new Set(states);
  values.add(status);
  return attention.find(value => values.has(value)) ?? status;
}

// Retries are appended to the audit log, but should keep their place in the reviewed plan.
export function currentAttempts(task: BotTask) {
  const byItem = new Map(task.attempts.filter(a => a.current !== false)
    .map(a => [a.item_key ?? a.item_id ?? a.attempt_id, a]));
  return [...byItem.values()].sort((a, b) => (a.position ?? 0) - (b.position ?? 0));
}

// A single read model feeds the navigation, timeline and task inspector.
export function deskModel(
  view: BotView,
  bot: WorkbenchBot,
  runsById: Record<string, Pick<ThreadRun, "sessionId" | "status" | "startedAt">>,
  activeRunBySession: Record<string, string>,
  inbox: [string, AgentInboxItem][],
  zh: boolean,
) {
  const t = (cn: string, en: string) => (zh ? cn : en);
  // A task-bound request must never drift to a different task via a reused session.
  // The live stream can lead the enriched inbox, so fall back to run ownership.
  // Live questions can arrive before the persisted decision for the same interaction.
  const unique = new Map<string, [string, AgentInboxItem]>();
  for (const [key, item] of inbox) {
    if (item.canvas_id !== view.canvas_id) continue;
    const interaction = item.interaction_id || (item.kind === "decision" ? key :
      [item.run_id, item.kind, item.kind === "question" ? item.question_id : item.approval_id].join(":"));
    if (item.kind === "decision" || !unique.has(interaction)) unique.set(interaction, [key, item]);
  }
  const requests = [...unique.values()].flatMap(([key, item]) => {
    if (item.kind === "decision" && item.status !== "pending") return [];
    const task = item.task_id
      ? view.tasks.find(t => t.kind === "task" && t.source_id === item.task_id)
      : view.tasks.find(t => t.attempts?.some(a => a.run_id === item.run_id))
        ?? view.tasks.find(t => item.session_id && t.session_ids.includes(item.session_id));
    const attempt = task?.attempts?.find(a => item.attempt_id
      ? a.attempt_id === item.attempt_id : a.run_id === item.run_id);
    if (task?.kind === "task" && (["completed", "cancelled"].includes(task.status) ||
      attempt?.current === false || (attempt?.run_id && item.run_id !== attempt.run_id))) return [];
    return [{ key, item, task, attempt }];
  });
  requests.sort((a,b) => attention.indexOf(a.item.kind) - attention.indexOf(b.item.kind));
  const forBot = (owner: WorkbenchBot) => requests.filter(({task, item}) =>
    task ? task.bot_id === owner.id : !item.task_id && item.session_id === owner.home_session_id);
  const pending = (task: BotTask) => requests.filter(row => row.task?.number === task.number)
    .map(({key, item}): [string, AgentInboxItem] => [key, item]);
  const latest = new Map<string, (typeof runsById)[string]>();
  for (const run of Object.values(runsById)) {
    const prev = latest.get(run.sessionId);
    if (!prev || (prev.startedAt ?? "") < (run.startedAt ?? "")) latest.set(run.sessionId, run);
  }
  const states = new Map<number, Set<string>>();
  const projected = view.tasks.map((task) => {
    const values = new Set<string>(pending(task).map(([, i]) => i.kind));
    if (task.kind === "plan") {
      const workState = toWorkState(task.status, { kind: "plan" });
      states.set(task.number, new Set([task.status, workState]));
      return { ...task, work_state: workState };
    }
    if (task.kind === "task" && !["completed", "cancelled"].includes(task.status)) {
      for (const a of currentAttempts(task)) {
        if (a.status && attention.includes(a.status)) values.add(a.status);
      }
    }
    const running = task.session_ids.some((id) => activeRunBySession[id]);
    const current = task.kind === "session" ? latest.get(task.source_id)?.status : undefined;
    const status = task.kind === "task" && ["completed", "cancelled", "paused"].includes(task.status)
      ? task.status : running ? "running" : (current ?? task.status);
    values.add(status);
    const projectedStatus = taskAttention(status, values);
    const workState = toWorkState(projectedStatus, {
      kind: task.kind,
      pendingCount: pending(task).length,
      attemptStatuses:
        task.kind === "task"
          ? currentAttempts(task).map((a) => a.status ?? "")
          : [],
    });
    values.add(workState);
    states.set(task.number, values);
    return { ...task, status: projectedStatus, work_state: workState };
  });
  const matchesState = (task: BotTask, value: string) =>
    !value || task.work_state === value || !!states.get(task.number)?.has(value);
  const workState = (task: BotTask): WorkState =>
    task.work_state ?? toWorkState(task.status, { kind: task.kind, pendingCount: pending(task).length });
  const byBot = (b: WorkbenchBot) => projected.filter((task) => task.bot_id === b.id);
  const related = (b: WorkbenchBot) =>
    new Set([b.home_session_id, ...byBot(b).flatMap((task) => task.session_ids)]);
  const mine = related(bot);
  const waiting = forBot(bot);
  const questions = waiting.map(({key, item}): [string, AgentInboxItem] => [key, item]);
  const priority = (task: BotTask) => {
    const index = attention.indexOf(task.status);
    return index < 0 ? attention.length : index;
  };
  const ordered = [...projected].sort((a, b) => priority(a) - priority(b));
  const tasks = ordered.filter((task) => task.bot_id === bot.id);
  function group(task: BotTask): Group {
    if (task.kind === "plan") return "closed";
    const st = task.status;
    if (st === "ready" || st === "draft" || st === "needs_revision") return "planned";
    if (task.kind === "task" && (st === "failed" || st === "interrupted")) return "working";
    if (["completed", "cancelled", "interrupted", "failed"].includes(st)) return "closed";
    return "working";
  }
  function count(b: WorkbenchBot) {
    const waiting = forBot(b).length;
    const n =
      byBot(b).filter((task) => group(task) === "working").length +
      Number(!!activeRunBySession[b.home_session_id]);
    return (
      [waiting ? t(waiting + " 待处理", waiting + " pending") : "", n ? t(n + " 进行中", n + " working") : ""]
        .filter(Boolean)
        .join(" · ") ||
      (b.archived
        ? t("已归档", "Archived")
        : b.role || (b.coordinator ? t("项目协调者", "Coordinator") : t("暂无活动", "No activity")))
    );
  }
  return { byBot, related, pending, waiting, forBot, mine, questions, latest, tasks, group, workState, count, ordered, matchesState };
}
