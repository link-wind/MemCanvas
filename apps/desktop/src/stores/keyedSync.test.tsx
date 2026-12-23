import { useStreamingTextStore } from "./useStreamingTextStore";
import { act, cleanup, render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MemCanvasApiClient } from "../api/client";
import type { AgentStreamEvent } from "../api/types";
import { RuntimeSync } from "../runtime/runtimeSync";
import { useAgentThreadsStore as threads } from "./useAgentThreadsStore";
import { useWorkspaceStore } from "./useWorkspaceStore";
import { replaceRecordEntries, useEntityEntry, useEntityField } from "./keyed";
import { useDeskThreads, useStageRuns } from "./threadSelectors";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
  threads.getState().reset();
});

it("streams 100 deltas through the production reducer with zero renders in five idle sessions and navigation", async () => {
  const client = new MemCanvasApiClient({ baseUrl: "http://localhost", token: "", mode: "tauri" });
  useWorkspaceStore.setState({ client });
  const ids = ["A", "B", "C", "D", "E", "F"];
  const sessions = ids.map(id => ({
    id, canvas_id: "canvas", title: id, executor: "codex" as const, model: "", bound_node_ids: [],
    turn_count: 0, updated_at: "", archived: false,
  }));
  vi.spyOn(client, "listSessions").mockImplementation(async () => structuredClone(sessions));
  await threads.getState().loadSessions("canvas");
  vi.spyOn(client, "launchRun").mockResolvedValue({ run_id: "run-A", session_id: "A", status: "running" });
  let emit!: (e: AgentStreamEvent) => void;
  let end!: () => void;
  vi.spyOn(client, "streamRunEvents").mockImplementation((_, __, receive) =>
    new Promise<void>(resolve => { emit = receive; end = resolve; }));
  const running = threads.getState().launch("canvas", "coding", { prompt: "test", session_id: "A" });
  await vi.waitFor(() => expect(emit).toBeDefined());

  const renders = new Map<string, number>();
  function Row({ id }: { id: string }) {
    const run = useEntityEntry(threads, "runsById", "run-" + id);
    const text = useStreamingTextStore(s => s.textByRun["run-" + id]);
    const title = useEntityField(threads, "sessionsById", id, "title");
    const list = useStageRuns(id);
    renders.set(id, (renders.get(id) ?? 0) + 1);
    return <div>{title} {text ?? run?.streamingText} {list.length}</div>;
  }
  const desk = vi.fn();
  function Navigation() {
    useDeskThreads("canvas");
    desk();
    return null;
  }
  render(<><Navigation />{ids.map(id => <Row key={id} id={id} />)}</>);
  renders.clear();
  desk.mockClear();
  const event = { run_id: "run-A", step: 1, timestamp: "now", payload: { content: "x" } };
  for (let i = 1; i <= 100; i++)
    act(() => emit({ ...event, event_type: "llm.delta", seq: i }));
  await act(() => threads.getState().loadSessions("canvas"));
  expect(useStreamingTextStore.getState().textByRun["run-A"]).toHaveLength(100);
  expect(Object.fromEntries(renders)).toEqual({ A: 100 });
  expect(desk).not.toHaveBeenCalled();
  await act(async () => {
    emit({ ...event, event_type: "run.completed", seq: 101 });
    end();
    await running;
  });
});

it("preserves references across a snapshot and removes missing entries", () => {
  const old = { a: { x: [1] }, b: { x: [2] } };
  expect(replaceRecordEntries(old, structuredClone(old))).toBe(old);
  const next = replaceRecordEntries(old, { b: { x: [2] } });
  expect(next.b).toBe(old.b);
  expect(next).not.toHaveProperty("a");
});

it("drops a slow HTTP result after WS delivery and rejects a previous epoch even if its rev is higher", async () => {
  const sync = new RuntimeSync();
  const generation = sync.generation;
  let title = "original";
  const slow = Promise.resolve({ state_rev: 11, title: "stale" }).then(snapshot => {
    if (sync.acceptSnapshot("c", "task:t", snapshot.state_rev, generation)) title = snapshot.title;
  });
  const update = vi.fn(() => { title = "new"; });
  sync.onTask("t", update);
  const event = { event_type: "task.updated", entity_id: "t", rev: 12, canvas_id: "c" };
  sync.apply(event);
  sync.apply(event);
  await slow;
  expect(title).toBe("new");
  expect(update).toHaveBeenCalledTimes(1);
  expect(sync.acceptSnapshot("other", "task:u", 10)).toBe(true);
  expect(sync.acceptSnapshot("c", "task:t", 15)).toBe(true);
  expect(sync.acceptSnapshot("c", "task:t", 14)).toBe(false);
  expect(sync.sinceRev).toBe(12);
  sync.apply({ event_type: "sync.reset", rev: 1 });
  expect(update).toHaveBeenCalledTimes(2);
  expect(sync.acceptSnapshot("c", "task:t", 15, generation)).toBe(false);
  expect(sync.acceptSnapshot("c", "task:t", 1)).toBe(true);
});

it("reconnects from the delivered revision without blind invalidation", () => {
  vi.useFakeTimers();
  const sockets: Socket[] = [];
  class Socket {
    constructor(readonly url: string) { sockets.push(this); }
    onopen!: () => void;
    onclose!: () => void;
    onmessage!: (event: { data: string }) => void;
    close() {}
  }
  vi.stubGlobal("WebSocket", Socket);
  const sync = new RuntimeSync();
  const client = new MemCanvasApiClient({ baseUrl: "http://localhost", token: "test", mode: "tauri" });
  const consume = vi.fn();
  const disconnect = sync.connect(client, () => true, consume, vi.fn());
  sockets[0].onopen();
  sockets[0].onmessage({ data: JSON.stringify({ event_type: "bot.updated", canvas_id: "c", rev: 33 }) });
  sockets[0].onclose();
  vi.advanceTimersByTime(1000);
  expect(new URL(sockets[1].url).searchParams.get("since_rev")).toBe("33");
  sockets[1].onopen();
  expect(consume).toHaveBeenCalledTimes(1);
  disconnect();
});

it("re-reads a superseded task snapshot and routes worker approvals to its task alone", async () => {
  const sync = new RuntimeSync();
  const client = new MemCanvasApiClient({ baseUrl: "http://localhost", token: "", mode: "tauri" });
  const snapshot = (rev: number) => ({
    task: { id: "t", canvas_id: "c" }, state_rev: rev,
  } as Awaited<ReturnType<typeof client.getTaskSnapshot>>);
  const read = vi.spyOn(client, "getTaskSnapshot")
    .mockResolvedValueOnce(snapshot(17))
    .mockResolvedValueOnce(snapshot(18));
  const update = vi.fn();
  const idle = vi.fn();
  sync.onTask("t", update);
  sync.onTask("idle", idle);
  const result = sync.readTask(client, "c", "t", () => true);
  sync.apply({
    event_type: "agent.tool.approval_required", rev: 18, canvas_id: "c",
    payload: { task_id: "t", session_id: "s" },
  });
  expect((await result)?.state_rev).toBe(18);
  expect(read).toHaveBeenCalledTimes(2);
  expect(update).toHaveBeenCalledTimes(1);
  expect(idle).not.toHaveBeenCalled();
});
