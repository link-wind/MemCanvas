import type { BotEvent, BotTask } from "../../api/types";

export type WorkState = "working" | "waiting" | "needs_you" | "done" | "canceled";
export type EventVisibility = "coordinator_only" | "user_facing";

export const WORK_STATES: readonly WorkState[] = [
  "needs_you",
  "working",
  "waiting",
  "done",
  "canceled",
] as const;

const COORDINATOR_ONLY_TYPES = new Set([
  "progress",
  "heartbeat",
  "agent_qa",
  "memory_context",
]);

const NEEDS_YOU = new Set([
  "needs_you",
  "question",
  "approval",
  "decision",
  "failed",
  "interrupted",
  "uncertain",
  "awaiting_verification",
]);

const WORKING = new Set(["running", "claiming", "working"]);
const DONE = new Set(["completed", "verified", "finished", "done"]);
const CANCELED = new Set(["cancelled", "canceled", "archived"]);

export function isCoordinatorOnlyEvent(
  event: Pick<BotEvent, "message_type" | "visibility">,
): boolean {
  if (event.visibility === "coordinator_only") return true;
  if (event.visibility === "user_facing") return false;
  return !!event.message_type && COORDINATOR_ONLY_TYPES.has(event.message_type);
}

export function toWorkState(
  status: string,
  options?: {
    kind?: BotTask["kind"];
    pendingCount?: number;
    attemptStatuses?: Iterable<string>;
  },
): WorkState {
  if (options?.kind === "plan") {
    return CANCELED.has(status) ? "canceled" : "done";
  }
  if (CANCELED.has(status)) return "canceled";
  if (DONE.has(status)) return "done";
  const attempts = options?.attemptStatuses ? [...options.attemptStatuses] : [];
  if (
    (options?.pendingCount ?? 0) > 0 ||
    NEEDS_YOU.has(status) ||
    attempts.some((s) => NEEDS_YOU.has(s))
  ) {
    return "needs_you";
  }
  if (WORKING.has(status) || attempts.some((s) => WORKING.has(s))) {
    return "working";
  }
  return "waiting";
}

export function workStateLabel(state: WorkState, zh: boolean): string {
  switch (state) {
    case "needs_you":
      return zh ? "待你处理" : "Needs you";
    case "working":
      return zh ? "进行中" : "Working";
    case "waiting":
      return zh ? "等待中" : "Waiting";
    case "done":
      return zh ? "已完成" : "Done";
    case "canceled":
      return zh ? "已取消" : "Canceled";
  }
}
