import { beforeEach, describe, expect, it } from "vitest";
import type { BotView, WorkbenchBot } from "../api/types";
import { deskModel } from "../features/bots/deskModel";
import { isCoordinatorOnlyEvent, toWorkState, workStateLabel } from "../features/bots/workItems";
import { useAttentionStore } from "./useAttentionStore";

const botA = { id: "bot-a", home_session_id: "sess-a", canvas_id: "c1", name: "Scout" } as WorkbenchBot;
const botB = { id: "bot-b", home_session_id: "sess-b", canvas_id: "c1", name: "Reviewer" } as WorkbenchBot;

const sampleView = {
  canvas_id: "c1",
  bot_id: "bot-a",
  bots: [botA, botB],
  tasks: [
    {
      number: 1,
      bot_id: "bot-a",
      kind: "task",
      source_id: "t-work",
      title: "Active work",
      status: "running",
      session_ids: ["sess-a-1"],
      attempts: [{ attempt_id: "a1", current: true, status: "running", run_id: "r1", session_id: "sess-a-1", checkout_id: null, attempt: 1 }],
      created_at: "",
      updated_at: "",
    },
    {
      number: 2,
      bot_id: "bot-a",
      kind: "task",
      source_id: "t-wait",
      title: "Draft work",
      status: "draft",
      session_ids: [],
      attempts: [],
      created_at: "",
      updated_at: "",
    },
    {
      number: 3,
      bot_id: "bot-a",
      kind: "task",
      source_id: "t-cancel",
      title: "Canceled work",
      status: "cancelled",
      session_ids: [],
      attempts: [],
      created_at: "",
      updated_at: "",
    },
    {
      number: 4,
      bot_id: "bot-b",
      kind: "session",
      source_id: "sess-b-1",
      title: "Worker B",
      status: "completed",
      session_ids: ["sess-b-1"],
      attempts: [],
      created_at: "",
      updated_at: "",
    },
  ],
} as unknown as BotView;

describe("v0.65 Phase 5: 5-state Work Items & foreground auto-ack attention", () => {
  beforeEach(() => {
    useAttentionStore.getState().reset();
  });

  it("projects all task/session/plan states into 5 canonical Work States", () => {
    expect(toWorkState("running")).toBe("working");
    expect(toWorkState("draft")).toBe("waiting");
    expect(toWorkState("paused")).toBe("waiting");
    expect(toWorkState("approval")).toBe("needs_you");
    expect(toWorkState("failed")).toBe("needs_you");
    expect(toWorkState("running", { pendingCount: 1 })).toBe("needs_you");
    expect(toWorkState("completed")).toBe("done");
    expect(toWorkState("cancelled")).toBe("canceled");
    expect(toWorkState("running", { kind: "plan" })).toBe("done");
    expect(workStateLabel("needs_you", true)).toBe("待你处理");
    expect(workStateLabel("waiting", false)).toBe("Waiting");

    const model = deskModel(sampleView, botA, {}, {}, [], true);
    expect(model.tasks.map((t) => model.workState(t))).toEqual(["working", "waiting", "canceled"]);
    expect(model.matchesState(model.tasks[1], "waiting")).toBe(true);
    expect(model.matchesState(model.tasks[2], "canceled")).toBe(true);
  });

  it("classifies coordinator_only chatter separately from user-facing updates", () => {
    expect(isCoordinatorOnlyEvent({ message_type: "progress" })).toBe(true);
    expect(isCoordinatorOnlyEvent({ message_type: "agent_qa" })).toBe(true);
    expect(isCoordinatorOnlyEvent({ message_type: "heartbeat" })).toBe(true);
    expect(isCoordinatorOnlyEvent({ message_type: "memory_context" })).toBe(true);
    expect(isCoordinatorOnlyEvent({ message_type: "escalation" })).toBe(false);
    expect(isCoordinatorOnlyEvent({ message_type: "completion_report", visibility: "user_facing" })).toBe(false);
  });

  it("auto-acks visible foreground sessions, marks background completions quietly, and ignores coordinator_only", () => {
    const store = useAttentionStore.getState();
    store.syncBotOwnership(sampleView);
    store.setForegroundContext(
      { activePage: "bots", deskTool: null, botId: "bot-a", sessionId: "sess-a", taskId: null, monitor: null },
      true,
    );

    // Foreground visible session completion -> auto-acked (0 unread)
    store.recordDelivery({ sessionId: "sess-a", visibility: "user_facing", foreground: true });
    expect(useAttentionStore.getState().unreadDoneByBot["bot-a"]).toBeUndefined();
    expect(useAttentionStore.getState().unreadDoneBySession["sess-a"]).toBeUndefined();

    // Coordinator-only chatter on background bot -> ignored (0 unread)
    store.recordDelivery({ sessionId: "sess-b", visibility: "coordinator_only", foreground: true });
    expect(useAttentionStore.getState().unreadDoneByBot["bot-b"]).toBeUndefined();

    // User-facing completion on background bot -> quiet unread badge appears
    store.recordDelivery({ sessionId: "sess-b", visibility: "user_facing", foreground: true });
    expect(useAttentionStore.getState().unreadDoneByBot["bot-b"]).toBe(1);
    expect(useAttentionStore.getState().unreadDoneBySession["sess-b"]).toBe(1);

    // Switching to Bot B in foreground immediately auto-acks its unread completion
    store.setForegroundContext(
      { activePage: "bots", deskTool: null, botId: "bot-b", sessionId: "sess-b", taskId: null, monitor: null },
      true,
    );
    expect(useAttentionStore.getState().unreadDoneByBot["bot-b"]).toBeUndefined();
    expect(useAttentionStore.getState().unreadDoneBySession["sess-b"]).toBeUndefined();

    // Delivery while window is blurred/hidden marks unread, then refocus auto-acks
    store.recordDelivery({ sessionId: "sess-b", visibility: "user_facing", foreground: false });
    expect(useAttentionStore.getState().unreadDoneByBot["bot-b"]).toBe(1);
    store.ackVisible(true);
    expect(useAttentionStore.getState().unreadDoneByBot["bot-b"]).toBeUndefined();
  });
});
