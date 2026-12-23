import type { AgentInboxItem, BotEvent, BotTask, BotView, WorkbenchBot } from "../../api/types";
import type { ThreadRun } from "../../stores/useAgentThreadsStore";
import { followUps } from "../chat/Message";
import type { MessageAnchor } from "../chat/MessageRail";

export function timelineRows(
  view: BotView,
  bot: WorkbenchBot,
  tasks: BotTask[],
  runsById: Record<string, ThreadRun>,
  inbox: [string, AgentInboxItem][],
  rewound?: Set<string>,
) {
  const events = new Map<string, BotEvent>(view.timeline.map((item) => [item.id, item]));
  const owners = new Map(tasks.flatMap((t) => t.session_ids.map((s) => [s, t] as const)));
  for (const r of Object.values(runsById)) {
    if (r.canvasId !== bot.canvas_id || !(r.sessionId === bot.home_session_id || owners.has(r.sessionId)))
      continue;
    if (
      !events.has(r.id) &&
      view.before &&
      view.timeline.length &&
      r.record &&
      r.status !== "running" &&
      r.startedAt &&
      r.startedAt < view.timeline.at(-1)!.created_at
    )
      continue;
    const saved = events.get(r.id);
    events.set(r.id, {
      ...saved,
      id: r.id,
      session_id: r.sessionId,
      status: r.status,
      cursor: saved?.cursor ?? 0,
      finished_at: saved?.finished_at ?? r.finishedAt ?? r.record?.finished_at,
      created_at: saved?.created_at ?? r.startedAt ?? "",
      ride_along: saved?.ride_along ?? r.result?.coding_summary?.ride_along ??
        r.result?.cost?.coding_summary?.ride_along ?? r.record?.cost?.coding_summary?.ride_along,
      bot_offer: saved?.bot_offer ?? r.result?.coding_summary?.bot_offer ??
        r.result?.cost?.coding_summary?.bot_offer ?? r.record?.cost?.coding_summary?.bot_offer,
      memory_updates: saved?.memory_updates ?? r.result?.coding_summary?.memory_updates ??
        r.record?.cost?.coding_summary?.memory_updates,
      memory_hits: r.record?.memory_hits ?? r.memoryHits ?? saved?.memory_hits,
      follow_up_of_attempt_id: r.record?.follow_up_of_attempt_id ?? saved?.follow_up_of_attempt_id,
      changed_file_stats:
        (r.result?.coding_summary ?? r.result?.cost?.coding_summary ?? r.record?.cost?.coding_summary)
          ?.changed_file_stats ?? saved?.changed_file_stats,
      prompt: r.prompt,
      summary: r.result?.final_answer || r.record?.final_answer || r.streamingText || saved?.summary || "",
    });
  }
  for (const [id, row] of events) {
    if (row.status === "rewound" || rewound?.has(id)) events.delete(id);
  }
  const coordination = new Map(
    tasks.filter((task) => task.kind === "task").map((task) => [task.source_id, task]),
  );
  // A draft can predate the loaded timeline page. Replace this anchor as soon
  // as any real activity for the same task is available.
  const represented = new Set([...events.values()].map((row) => row.task_id));
  for (const [id, task] of coordination) {
    if (task.draft_status !== "draft" || represented.has(id)) continue;
    events.set(id, {
      id,
      task_id: id,
      session_id: bot.home_session_id,
      cursor: 0,
      created_at: task.updated_at,
      prompt: "",
      summary: "",
      status: "draft",
      message_type: "draft.saved",
    });
  }
  const ownerOf = (r: BotEvent) => (r.task_id && coordination.get(r.task_id)) || owners.get(r.session_id);
  // Keep one entry per task at its latest activity. Child prompts and per-run
  // technical traces belong to the task conversation or the original session.
  const groups = new Map<string, BotEvent[]>();
  const chronological = [...events.values()].sort(
    (a, b) => a.created_at.localeCompare(b.created_at) || a.cursor - b.cursor,
  );
  for (const row of chronological) {
    const owner = ownerOf(row);
    if (owner?.kind !== "task" || row.message_type === "heartbeat") continue;
    const group = groups.get(owner.source_id) ?? [];
    group.push(row);
    groups.set(owner.source_id, group);
  }
  const rows = chronological.filter((row) => {
    const task = ownerOf(row);
    if (task?.kind === "task") return groups.get(task.source_id)?.at(-1) === row;
    return !row.message_type && (!task || row.summary || !inbox.some(([, item]) => item.run_id === row.id));
  });

  const messages: MessageAnchor[] = [];
  for (const row of rows) {
    const owner = ownerOf(row);
    if (owner?.kind === "task") {
      messages.push({ id: owner.source_id, text: owner.goal || owner.title });
      for (const e of groups.get(owner.source_id) ?? []) {
        if (e.message_type === "directed_message") messages.push({ id: e.id, text: e.summary });
      }
    } else {
      if (owner) continue;
      if (row.prompt) messages.push({ id: row.id, text: row.prompt });
      messages.push(...followUps(runsById[row.id]));
    }
  }
  return { rows, messages, ownerOf, groups };
}
