import { describe, expect, it, vi } from "vitest";
import type { CoordinationEventRecord as Event, DraftPlanItemInput as Item, TaskSnapshot } from "../../api/types";
import { conversation, deliveryLabel, mergeEvents, readActivity } from "./taskActivity";
import { wouldCycle, writePaths } from "./PlanReview";

const task = { id: "t", canvas_id: "c" } as TaskSnapshot["task"];
const row = (cursor: number, extra: Partial<Event> = {}) => ({
  cursor, task_id: "t", canvas_id: "c", event_id: "e" + cursor, attempt_id: "new",
  message_type: "progress", sender_kind: "system", delivery_status: "recorded", ...extra,
} as Event);

describe("task conversation", () => {
  it("continues after 100 messages without dropping entries, duplicates, or concurrent additions", async () => {
    const events = Array.from({ length: 247 }, (_, i) => row(i + 1));
    const listTaskMessages = vi.fn(async (_task: string, cursor = 0) => {
      const page = events.slice(cursor, cursor + 100);
      return { events: page, next_cursor: page.at(-1)!.cursor, has_more: cursor + 100 < events.length };
    });
    const first = await readActivity({ listTaskMessages }, task, 0, 204, () => false);
    expect(first.result).toHaveLength(204);
    expect(first.cursor).toBe(204);
    expect(listTaskMessages.mock.calls.map(call => call[1])).toEqual([0, 100, 200]);
    const next = await readActivity({ listTaskMessages }, task, first.cursor, 247, () => false);
    expect(mergeEvents([...first.result, row(240)], next.result)).toEqual(events);
  });

  it("rejects out-of-scope pages and cursors that cannot advance", async () => {
    for (const page of [
      { events: [row(1, { task_id: "foreign" })], next_cursor: 1, has_more: false },
      { events: [row(1, { canvas_id: "other" })], next_cursor: 1, has_more: false },
      { events: [], next_cursor: 0, has_more: true },
    ]) {
      await expect(readActivity({ listTaskMessages: async () => page }, task, 0, 1, () => false)).rejects.toThrow();
    }
  });

  it("keeps one actionable turn per current item, including dependencies that have not run", () => {
    const snap = { task, items: [{ attempt_id: "new" }, { attempt_id: "waiting" }] } as TaskSnapshot;
    const events = [row(1, {message_type: "dispatch.started"}), row(2, {message_type: "completion_report"}),
      row(3, {message_type: "verification", sender_kind: "user"}),
      row(4, {attempt_id: "old", message_type: "completion_report", delivery_status: "audit_only_stale_attempt"}),
      row(5, {message_type: "heartbeat"}), row(6, {task_id: "other"})];
    const result = conversation(snap, events);
    expect(result.map(r => r.key)).toEqual(["e1", "e2", "new", "e4", "waiting"]);
    expect(result.filter(r => r.item)).toHaveLength(2);
    expect(deliveryLabel("pending_no_midrun_input", true)).toContain("未送达");
    expect(deliveryLabel("recorded_review_feedback", true)).toContain("验收反馈");
  });

  it("prevents transitive cycles and keeps structured write scopes readable", () => {
    const items = [{ item_key: "a", depends_on: [] }, { item_key: "b", depends_on: ["a"] },
      { item_key: "c", depends_on: ["b"] }] as Item[];
    expect(wouldCycle(items, items[0], items[2])).toBe(true);
    expect(wouldCycle(items, items[2], items[0])).toBe(false);
    expect(writePaths({ write_paths: ["src/lib"] })).toEqual(["src/lib"]);
  });
});
