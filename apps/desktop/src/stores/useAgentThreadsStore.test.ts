import { useStreamingTextStore } from "./useStreamingTextStore";
import { afterEach, expect, it, vi } from "vitest";
import { MemCanvasApiClient } from "../api/client";
import type { AgentInboxItem, AgentStreamEvent } from "../api/types";
import { useAgentThreadsStore } from "./useAgentThreadsStore";
import { useInspectorStore } from "./useInspectorStore";
import { useWorkspaceStore } from "./useWorkspaceStore";

const threads = useAgentThreadsStore.getState;
const workspace = { workspace_dir: "/project", name: "Project", canvas_count: 1, capsule_count: 0 };
function setup(token = "old") {
  const client = new MemCanvasApiClient({ baseUrl: "http://localhost", token, mode: "tauri" });
  useWorkspaceStore.setState({ client, workspace });
  vi.spyOn(client, "listSessions").mockResolvedValue([]);
  const launch = vi.spyOn(client, "launchRun").mockImplementation(async (_, __, data) => ({
    run_id: "r" + data.session_id, session_id: data.session_id!, status: "running",
  }));
  const streams = new Map<string, { emit: (ev: AgentStreamEvent) => void; finish: () => void; signal?: AbortSignal }>();
  const stream = vi.spyOn(client, "streamRunEvents").mockImplementation((id, _, emit, signal) =>
    new Promise<void>(finish => {
      streams.set(id, { emit, finish, signal });
      signal?.addEventListener("abort", () => finish());
    }));
  return { client, launch, stream, streams };
}

function event(run_id: string, seq: number, event_type: AgentStreamEvent["event_type"],
  payload: Record<string, unknown> = {}): AgentStreamEvent {
  return { run_id, seq, event_type, payload, timestamp: "now", step: 1 };
}

const send = (session_id: string) => threads().launch("c", "coding", { session_id, model: "m", prompt: "work" });

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
  useInspectorStore.setState(useInspectorStore.getInitialState(), true);
  threads().reset();
});

it("isolates drafts, stream output and identical interaction ids across two active sessions", async () => {
  const { client, streams } = setup();
  const approve = vi.spyOn(client, "approveAgentTool").mockResolvedValue({ run_id: "ra", approval_id: "x", approved: true });
  const answer = vi.spyOn(client, "answerAgentQuestion").mockResolvedValue({ run_id: "rb", question_id: "x", skipped: true });
  const done = Promise.all([send("a"), send("b")]);
  await vi.waitFor(() => expect(streams.size).toBe(2));
  const a = streams.get("ra")!, b = streams.get("rb")!;
  threads().setDraft("a", "alpha");
  threads().setDraft("b", "beta");
  a.emit(event("ra", 1, "llm.delta", { content: "A" }));
  b.emit(event("rb", 1, "llm.delta", { content: "B" }));
  b.emit(event("ra", 2, "llm.delta", { content: "wrong" }));
  a.emit(event("ra", 2, "tool.approval_required", { approval_id: "x", call_id: "t" }));
  b.emit(event("rb", 2, "tool.question_required", { question_id: "x", call_id: "t" }));
  expect(threads().activeRunBySession).toEqual({ a: "ra", b: "rb" });
  expect(threads().draftsBySession).toEqual({ a: "alpha", b: "beta" });
  expect(threads().runsById.ra.streamingText).toBe("A");
  expect(threads().runsById.rb.streamingText).toBe("B");
  expect(Object.keys(threads().inboxById)).toEqual(["ra:x", "rb:x"]);
  await threads().approve("ra", { approval_id: "x", approved: true });
  expect(approve).toHaveBeenCalledWith("ra", expect.objectContaining({ approval_id: "x" }));
  a.emit(event("ra", 3, "run.completed"));
  expect(threads().activeRunBySession).toEqual({ b: "rb" });
  expect(Object.keys(threads().inboxById)).toEqual(["rb:x"]);
  await threads().answer("rb", { question_id: "x", answers: [], skipped: true });
  expect(answer).toHaveBeenCalledWith("rb", expect.objectContaining({ question_id: "x" }));
  expect(threads().inboxById).toEqual({});
  b.emit(event("rb", 3, "run.cancelled"));
  a.finish();
  b.finish();
  await done;
});

it("reconnects on EOF with the last run cursor, ignores duplicate deltas and never relaunches", async () => {
  vi.useFakeTimers();
  const { launch, stream, streams } = setup();
  const done = send("a");
  await vi.advanceTimersByTimeAsync(0);
  const first = streams.get("ra")!;
  first.emit(event("ra", 7, "llm.delta", { content: "hello" }));
  first.finish();
  await vi.advanceTimersByTimeAsync(300);
  expect(stream.mock.calls.map(c => c[1])).toEqual([0, 7]);
  const second = streams.get("ra")!;
  second.emit(event("ra", 7, "llm.delta", { content: "hello" }));
  second.emit(event("ra", 8, "llm.delta", { content: "!" }));
  second.emit(event("ra", 9, "run.completed"));
  second.finish();
  await done;
  expect(threads().runsById.ra.streamingText).toBe("hello!");
  expect(launch).toHaveBeenCalledTimes(1);
});

it("recovers a paused question into the inspector from inbox and detail without starting a run", async () => {
  const { client, launch, stream } = setup();
  useWorkspaceStore.setState({ activePage: "canvas" });
  const item: AgentInboxItem = { canvas_id: "c", session_id: "a", run_id: "ra", kind: "question",
    call_id: "t", question_id: "q", questions: [{ question: "Continue?", options: [] }] };
  vi.spyOn(client, "getAgentInbox").mockResolvedValue([item]);
  vi.spyOn(client, "getAgentRun").mockResolvedValue({
    run: { id: "ra", session_id: "a", canvas_id: "c", prompt: "task", status: "running",
      actor_id: "human", model: "m", final_answer: "", steps_taken: 0, terminated_reason: "",
      traces: [], created_at: "now", finished_at: null,
      cost: { llm_calls: 0, prompt_tokens: 0, completion_tokens: 0, cache_hit_tokens: 0,
        tool_calls: 0, expand_calls: 0, estimated_cost_usd: 0 } },
    pending_questions: [item], pending_approvals: [], event_seq: 5,
  });
  await threads().refreshInbox();
  expect(useInspectorStore.getState().pendingQuestion?.question_id).toBe("q");
  expect(stream.mock.calls[0].slice(0, 2)).toEqual(["ra", 5]);
  expect(launch).not.toHaveBeenCalled();
});

it("aborts old streams and discards late inbox and launch responses after same-workspace credential rotation", async () => {
  const { client, streams, launch } = setup();
  const first = send("a");
  await vi.waitFor(() => expect(streams.has("ra")).toBe(true));
  const stale = streams.get("ra")!;
  let finishInbox!: (items: AgentInboxItem[]) => void;
  vi.spyOn(client, "getAgentInbox").mockReturnValue(new Promise(resolve => { finishInbox = resolve; }));
  const oldInbox = threads().refreshInbox();
  let finishLaunch!: (value: Awaited<ReturnType<MemCanvasApiClient["launchRun"]>>) => void;
  launch.mockReturnValueOnce(new Promise(resolve => { finishLaunch = resolve; }));
  const late = send("b");
  const fresh = new MemCanvasApiClient({ baseUrl: "http://localhost", token: "new", mode: "tauri" });
  useWorkspaceStore.setState({ client: fresh });
  const fetch = vi.fn().mockResolvedValue(Response.json([]));
  vi.stubGlobal("fetch", fetch);
  await threads().refreshInbox();
  expect(fetch.mock.calls[0][1].headers.Authorization).toBe("Bearer new");
  expect(stale.signal?.aborted).toBe(true);
  stale.emit(event("ra", 3, "llm.delta", { content: "stale" }));
  finishLaunch({ run_id: "rb", session_id: "b", status: "running" });
  finishInbox([{ kind: "question", question_id: "q", run_id: "ra" } as AgentInboxItem]);
  await Promise.all([oldInbox, late, first]);
  expect(threads().runsById).toEqual({});
  expect(threads().inboxById).toEqual({});
});

it("keeps the launching view subscribed when WS run.started arrives before POST returns", async () => {
  const { launch, client, streams, stream } = setup();
  const detail = vi.spyOn(client, "getAgentRun");
  let resolve!: (value: Awaited<ReturnType<MemCanvasApiClient["launchRun"]>>) => void;
  launch.mockReturnValueOnce(new Promise(done => { resolve = done; }));
  const listener = vi.fn();
  const done = threads().launch("c", "coding", { session_id: "a", prompt: "task", model: "m" }, listener);
  threads().handleServerEvent({ event_type: "agent.run.started", payload: { run_id: "ra" } });
  resolve({ run_id: "ra", session_id: "a", status: "running" });
  await vi.waitFor(() => expect(streams.has("ra")).toBe(true));
  const connection = streams.get("ra")!;
  connection.emit(event("ra", 1, "run.completed"));
  connection.finish();
  await done;
  expect(detail).not.toHaveBeenCalled();
  expect(stream).toHaveBeenCalledTimes(1);
  expect(listener).toHaveBeenCalledTimes(1);
});

it("continues a run and preserves a second session's draft through all pages", async () => {
  const { streams } = setup();
  const state = useWorkspaceStore.getState;
  state().openAgentsSession("a");
  const done = send("a");
  await vi.waitFor(() => expect(streams.has("ra")).toBe(true));
  const stream = streams.get("ra")!;
  state().openAgentsSession("b");
  threads().setDraft("b", "unsent");
  state().setActivePage("canvas");
  stream.emit(event("ra", 1, "llm.delta", { content: "live" }));
  state().setActivePage("files");
  stream.emit(event("ra", 2, "run.completed"));
  stream.finish();
  await done;
  state().setActivePage("agents");
  expect(state().activeSessionId).toBe("b");
  expect(threads().draftsBySession.b).toBe("unsent");
  expect(threads().runsById.ra).toMatchObject({ status: "completed", streamingText: "live" });
  localStorage.removeItem("mc:page:/project");
});

it("shares one stream through competing reconnects, deduplicates answers and marks missing output", async () => {
  const { client, stream, streams, launch } = setup();
  const answer = vi.spyOn(client, "answerAgentQuestion").mockResolvedValue({
    run_id:"ra", question_id:"q", skipped:true,
  });
  vi.spyOn(client, "getAgentInbox").mockResolvedValue([]);
  vi.spyOn(client, "getAgentRun").mockRejectedValue(new Error("offline"));
  const done = send("a");
  await vi.waitFor(() => expect(streams.has("ra")).toBe(true));
  const channel = streams.get("ra")!;
  await Promise.all([threads().reconnect("ra"), threads().recoverRun("ra")]);
  expect(stream).toHaveBeenCalledTimes(1);
  channel.emit(event("ra",4,"llm.delta",{content:"tail"}));
  expect(useStreamingTextStore.getState().gapByRun.ra).toBe(true);
  channel.emit(event("ra",5,"tool.question_required",{question_id:"q",call_id:"call"}));
  const respond = () => threads().answer("ra",{question_id:"q",skipped:true,answers:[]});
  await Promise.all([respond(),respond()]);
  await respond();
  expect(answer).toHaveBeenCalledTimes(1);
  channel.emit(event("ra",6,"run.completed"));
  channel.emit(event("ra",7,"tool.question_required",{question_id:"q",call_id:"call"}));
  channel.finish();
  await done;
  expect(threads().inboxById).toEqual({});
  expect(threads().runsById.ra.status).toBe("completed");
  expect(launch).toHaveBeenCalledTimes(1);
});

function activeRun() {
  return {
    id:"ra", session_id:"a", canvas_id:"c", prompt:"work", status:"running",
    actor_id:"human",model:"m",final_answer:"",steps_taken:0,terminated_reason:"",
    traces:[],created_at:"now",finished_at:null,
    cost:{llm_calls:0,prompt_tokens:0,completion_tokens:0,cache_hit_tokens:0,
      tool_calls:0,expand_calls:0,estimated_cost_usd:0},
  };
}

it("uses the snapshot's retained output, then folds an interrupted process without relaunching",async()=>{
  const { client, stream, streams, launch } = setup();
  const run = activeRun();
  vi.spyOn(client,"getAgentRun").mockResolvedValue({
    run, event_seq:7, streaming_text:"first",pending_approvals:[],pending_questions:[],
  });
  await Promise.all([threads().recoverRun("ra"),threads().recoverRun("ra")]);
  expect(stream).toHaveBeenCalledTimes(1);
  expect(stream.mock.calls[0][1]).toBe(7);
  const channel=streams.get("ra")!;
  channel.emit(event("ra",7,"llm.delta",{content:"first"}));
  channel.emit(event("ra",8,"llm.delta",{content:" next"}));
  expect(useStreamingTextStore.getState().textByRun.ra).toBe("first next");
  vi.spyOn(client,"listAgentRuns").mockResolvedValue([{...run,status:"interrupted"}]);
  await threads().loadHistory("c");
  expect(channel.signal?.aborted).toBe(true);
  channel.emit(event("ra",9,"llm.delta",{content:"late"}));
  expect(threads().runsById.ra.status).toBe("interrupted");
  expect(threads().activeRunBySession).toEqual({});
  expect(launch).not.toHaveBeenCalled();
});

it("reconciles ambiguous approval responses without issuing another approval or erasing a sibling", async () => {
  const { client } = setup();
  const request = { kind:"approval", run_id:"r", session_id:"a", canvas_id:"c", approval_id:"x",
    name:"same", args:{}, call_id:"id" } as AgentInboxItem;
  const other = {...request, run_id:"other"};
  useAgentThreadsStore.setState({inboxById: {"r:x":request,"other:x":other}});
  const send = vi.spyOn(client, "approveAgentTool").mockRejectedValue(new Error("lost"));
  const read = vi.spyOn(client, "getAgentInbox").mockRejectedValueOnce(new Error("offline")).mockResolvedValue([]);
  const approve = () => threads().approve("r", {approval_id:"x", approved:true});
  await approve();
  expect(threads().replies["r:x"]).toBe("unknown");
  await approve();
  await threads().checkReply("r:x");
  expect(send).toHaveBeenCalledTimes(1);
  expect(read).toHaveBeenCalledTimes(2);
  expect(threads().inboxById).toEqual({"other:x":other});
});

it("retains outstanding human decisions when a worker finishes", async () => {
  const { streams } = setup();
  const run = send("a");
  await vi.waitFor(() => expect(streams.has("ra")).toBe(true));
  const decision = {kind:"decision",run_id:"ra",canvas_id:"c",interaction_id:"d",status:"pending"} as AgentInboxItem;
  useAgentThreadsStore.setState({inboxById:{"decision:d":decision}});
  streams.get("ra")!.emit(event("ra", 1, "run.completed"));
  expect(threads().inboxById["decision:d"]).toEqual(decision);
  streams.get("ra")!.finish();
  await run;
});

it("does not recreate a second live prompt for an escalated decision on reconnect", async () => {
  const { client } = setup();
  const decision = { kind: "decision", interaction_id: "ra:question:q", decision_id: "d",
    run_id: "ra", task_id: "task", canvas_id: "c", status: "pending" } as AgentInboxItem;
  vi.spyOn(client, "getAgentInbox").mockResolvedValue([decision]);
  vi.spyOn(client, "getAgentRun").mockResolvedValue({
    run: activeRun(),
    pending_questions: [{ call_id: "t", question_id: "q", decision_id: "d", questions: [] }],
    pending_approvals: [], event_seq: 1,
  });
  await threads().refreshInbox();
  expect(threads().inboxById).toEqual({ "decision:ra:question:q": decision });
});

it("recovers a delta gap at the hot cursor and commits the final authoritative answer", async () => {
  const { client, streams } = setup();
  const run = activeRun();
  vi.spyOn(client, "getAgentInbox").mockResolvedValue([]);
  vi.spyOn(client, "getAgentRun").mockResolvedValue({
    run, event_seq: 4, streaming_text: "whole", streaming_reasoning: "thought",
    pending_approvals: [], pending_questions: [],
  });
  const done = send("a");
  await vi.waitFor(() => expect(streams.has("ra")).toBe(true));
  const channel = streams.get("ra")!;
  channel.emit(event("ra", 4, "llm.delta", { content: "le" }));
  await vi.waitFor(() => expect(threads().runsById.ra.lastSeq).toBe(4));
  expect(threads().runsById.ra.streamingText).toBe("whole");
  channel.emit(event("ra", 5, "llm.delta", { content: "!" }));
  expect(useStreamingTextStore.getState().textByRun.ra).toBe("whole!");
  channel.emit(event("ra", 6, "run.completed", { result: { final_answer: "saved" } }));
  channel.finish();
  await done;
  expect(threads().runsById.ra).toMatchObject({
    lastSeq: 6, streamingReasoning: "thought", result: { final_answer: "saved" },
  });
  expect(useStreamingTextStore.getState().reasoningByRun).toEqual({});
});

it("clears local buffers and replay cursor on workspace reset", async () => {
  const { streams } = setup();
  const done = send("a");
  await vi.waitFor(() => expect(streams.has("ra")).toBe(true));
  streams.get("ra")!.emit(event("ra", 1, "llm.delta", { content: "private", reasoning: "draft" }));
  useWorkspaceStore.setState({ client: null });
  await done;
  expect(useStreamingTextStore.getState()).toMatchObject({
    textByRun: {}, reasoningByRun: {}, phaseByRun: {}, timingByRun: {}, gapByRun: {},
  });
  const second = setup("other");
  const again = send("a");
  await vi.waitFor(() => expect(second.streams.has("ra")).toBe(true));
  const channel = second.streams.get("ra")!;
  channel.emit(event("ra", 1, "llm.delta", { content: "fresh" }));
  expect(useStreamingTextStore.getState().textByRun.ra).toBe("fresh");
  channel.emit(event("ra", 2, "run.cancelled"));
  channel.finish();
  await again;
});
