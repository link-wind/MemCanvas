import { createRef } from "react";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../../api/client";
import type {
  AgentInboxItem,
  AgentSession,
  BotTask,
  BotView,
  CodingAgentInfo,
  WorkbenchBot,
} from "../../api/types";
import { useAgentThreadsStore as threads } from "../../stores/useAgentThreadsStore";
import { useWorkspaceStore as workspace } from "../../stores/useWorkspaceStore";
import { ThreadComposer } from "../agents/ThreadComposer";
import { deskModel } from "../bots/deskModel";
import { ComposerDock } from "./ComposerDock";
import { InlineTurnDiff } from "./InlineTurnDiff";
import { NoteSender, parsePatch, type SendFileNotes } from "./diffNotes";
import { WorkerFollowUp, canFollowUp, type Worker } from "./WorkerFollowUp";

const session = {
  id: "home",
  canvas_id: "c",
  executor: "codex",
  model: "",
  title: "Review",
  archived: false,
  turn_count: 0,
  updated_at: "today",
  bound_node_ids: [],
} as AgentSession;
const worker = {
  attempt_id: "attempt",
  session_id: "worker",
  run_id: "run",
  status: "released",
  title: "测试员",
} as Worker;
const task = {
  source_id: "task",
  kind: "task",
  bot_id: "bot",
  attempts: [worker],
  session_ids: ["worker"],
} as BotTask;
const file = { path: "orders.py", additions: 2, deletions: 1, checkout_id: "checkout" };
const other = { ...file, path: "other.py" };
const diff = "--- a/orders.py\n+++ b/orders.py\n@@ -7,2 +8,3 @@\n first\n-old\n+assert key\n+last";
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const click = (name: string | RegExp) => fireEvent.click(button(name));
const getTurnDiff = vi.fn(),
  followUpAttempt = vi.fn(),
  recoverRun = vi.fn(),
  launch = vi.fn();
const openRepoDiff = vi.fn(),
  pushToast = vi.fn();
const notes = () => threads.getState().notesBySession.home ?? [];
const hash = "sha256:c96bd3726affdebeae10a6cc1a2fe38d028d4778db3991ec85e818100eb7f13f";

beforeEach(async () => {
  // jsdom provides randomUUID but no SubtleCrypto. Exercise the real digest.
  const moduleName = "node:crypto";
  vi.stubGlobal("crypto", (await import(/* @vite-ignore */ moduleName)).webcrypto);
  getTurnDiff.mockResolvedValue({ diff });
  openRepoDiff.mockResolvedValue(undefined);
  followUpAttempt.mockResolvedValue({ canvas_id: "c", payload: { follow_up_run_id: "reply" } });
  recoverRun.mockResolvedValue(undefined);
  workspace.setState({
    locale: "zh",
    openRepoDiff,
    pushToast,
    client: { getTurnDiff, followUpAttempt } as unknown as MemCanvasApiClient,
    codingAgents: [{ id: "codex", available: true, supported_permissions: ["read-only"] } as CodingAgentInfo],
  });
  threads.setState({
    recoverRun,
    launch,
    sessionsById: { home: session },
    draftsBySession: { home: "我的草稿" },
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.resetAllMocks();
  threads.setState(threads.getInitialState(), true);
  workspace.setState(workspace.getInitialState(), true);
});

it("numbers both sides across hunks, including content that resembles file headers", () => {
  expect(parsePatch(diff + "\n\\ No newline at end of file\n@@ -20 +30 @@\n--- title\n+++ heading")).toEqual([
    { line: 8, side: "context", text: "first" },
    { line: 8, side: "del", text: "old" },
    { line: 9, side: "add", text: "assert key" },
    { line: 10, side: "add", text: "last" },
    { line: 20, side: "del", text: "-- title" },
    { line: 30, side: "add", text: "++ heading" },
  ]);
});

it("renders one row for one file, caches the requested preview and delegates full review", async () => {
  getTurnDiff.mockResolvedValue({ diff, truncated: true, total_lines: 901 });
  const { container, rerender } = render(<InlineTurnDiff zh runId="run" />);
  expect(container).toBeEmptyDOMElement();
  rerender(<InlineTurnDiff zh runId="run" files={[file]} />);
  expect(screen.getAllByRole("button")).toHaveLength(1);
  expect(getTurnDiff).not.toHaveBeenCalled();
  click(/orders.py/);
  expect(await screen.findByText(/已截断 · 共 901 行/)).toBeVisible();
  expect(getTurnDiff).toHaveBeenCalledWith("run", file.path, "checkout");
  expect(button(/assert key/)).toBeDisabled();
  click(/orders.py/);
  click(/orders.py/);
  expect(getTurnDiff).toHaveBeenCalledOnce();
  click(/Git 审查/);
  expect(openRepoDiff).toHaveBeenCalledWith(file.path, false, "checkout");
});

it("fetches only the selected file in an expanded rollup and retries after an unavailable preview", async () => {
  getTurnDiff.mockRejectedValueOnce(new Error("stale"));
  render(<InlineTurnDiff zh runId="run" files={[file, other]} />);
  expect(button(/2 个文件变更/)).toHaveTextContent("+4-2");
  click(/2 个文件变更/);
  expect(getTurnDiff).not.toHaveBeenCalled();
  click(/other.py/);
  expect(await screen.findByText(/预览不可用/)).toBeVisible();
  click(/other.py/);
  click(/other.py/);
  expect(await screen.findByText("assert key")).toBeVisible();
  expect(getTurnDiff.mock.calls.map((call) => call[1])).toEqual(["other.py", "other.py"]);
});

function conversation(target?: Worker) {
  const sender = createRef<SendFileNotes>();
  return (
    <NoteSender.Provider value={sender}>
      <InlineTurnDiff zh sessionId="home" runId="run" files={[file]} worker={target} taskId="task" />
      <ThreadComposer session={session} compact />
    </NoteSender.Provider>
  );
}
async function stage() {
  click(/orders.py/);
  fireEvent.click(await screen.findByText("assert key"));
  fireEvent.change(screen.getByLabelText("行批注"), { target: { value: "check key" } });
  click("暂存批注");
  await screen.findByText("发送当前文件批注");
}
function addOthers() {
  const first = notes()[0];
  act(() => {
    threads.getState().editNotes("home", (prev) => [...prev, { ...first, id: "other", path: "other.py" }]);
    threads.getState().editNotes("elsewhere", () => [{ ...first, id: "secret", comment: "unrelated" }]);
  });
}

it("cancels inline edits and removes attached chips without modifying the typed draft", async () => {
  render(conversation(worker));
  await stage();
  expect(notes()[0]).toMatchObject({
    path: file.path,
    side: "add",
    line: 9,
    lineTextFingerprint: hash,
    comment: "check key",
    targetAttemptId: "attempt",
    targetSessionId: "worker",
    attached: false,
  });
  fireEvent.click(screen.getByText("old"));
  click("取消");
  expect(notes()).toHaveLength(1);
  click(/带入输入框/);
  click("orders.py:9 ×");
  expect(notes()).toEqual([]);
  expect(screen.getByLabelText("任务描述")).toHaveTextContent("我的草稿");
});

it("attaches only this session's notes and clears accepted IDs without losing newer text", async () => {
  render(conversation(worker));
  await stage();
  addOthers();
  click(/带入输入框/);
  click("发送全部批注");
  const [, , request, , accept] = launch.mock.calls[0];
  expect(request.prompt).toContain("我的草稿");
  const refs = JSON.parse(request.prompt.split("\n").at(-1));
  expect(refs.map((n: { path: string }) => n.path)).toEqual(["orders.py", "other.py"]);
  expect(refs[0]).toMatchObject({ line: 9, lineTextFingerprint: hash });
  expect(refs[0]).not.toHaveProperty("attached");
  expect(notes()).toHaveLength(2);
  act(() => {
    threads.getState().setDraft("home", "新输入");
    accept();
  });
  expect(notes()).toEqual([]);
  expect(screen.getByLabelText("任务描述")).toHaveTextContent("新输入");
  expect(threads.getState().notesBySession.elsewhere).toHaveLength(1);
});

it("sends only this file via the coordinator without consuming draft text or other staged files", async () => {
  render(conversation());
  await stage();
  addOthers();
  launch.mockImplementation(async (_canvas, _mode, _body, _listener, accepted) => accepted());
  click("发送当前文件批注");
  await waitFor(() => expect(notes()).toHaveLength(1));
  const request = launch.mock.calls[0][2];
  expect(request.session_id).toBe("home");
  expect(request.prompt).toContain(hash);
  expect(request.prompt).not.toMatch(/我的草稿|other.py|unrelated/);
  expect(notes()[0].path).toBe("other.py");
  expect(threads.getState().draftsBySession.home).toBe("我的草稿");
});

it("directs one file to its worker with structured evidence and retains the notes on failure", async () => {
  render(conversation(worker));
  await stage();
  addOthers();
  followUpAttempt.mockRejectedValueOnce(new Error("offline"));
  click("发送当前文件批注");
  await waitFor(() => expect(pushToast).toHaveBeenCalledWith("offline", "error"));
  expect(notes()).toHaveLength(2);
  click("发送当前文件批注");
  await waitFor(() => expect(notes()).toHaveLength(1));
  const [tid, aid, question, key, refs] = followUpAttempt.mock.calls[1];
  expect([tid, aid, key]).toEqual(["task", "attempt", followUpAttempt.mock.calls[0][3]]);
  expect(question).toContain(hash);
  expect(question).not.toMatch(/other.py|我的草稿/);
  expect(refs).toEqual([{ path: file.path, side: "add", line: 9, lineTextFingerprint: hash }]);
  expect(recoverRun).toHaveBeenCalledWith("reply");
});

it("hides the idle dock and opens one peek for each distinct active session", () => {
  const peek = vi.fn();
  const { container, rerender } = render(<ComposerDock zh tasks={[task]} peek={peek} inbox={[]} />);
  expect(container).toBeEmptyDOMElement();
  act(() => threads.setState({ activeRunBySession: { worker: "run" } }));
  rerender(<ComposerDock zh tasks={[task, task]} peek={peek} inbox={[]} />);
  click("1 个工作者 · 运行中");
  expect(peek).toHaveBeenCalledWith("worker");
  act(() => threads.setState({ activeRunBySession: {} }));
  expect(container).toBeEmptyDOMElement();
});

it("uses the timeline's persisted decision once when a live question races it", () => {
  const bot = { id: "bot", home_session_id: "home" } as WorkbenchBot;
  const view = { canvas_id: "c", tasks: [task] } as BotView;
  const decision = {
    kind: "decision",
    task_id: "task",
    canvas_id: "c",
    attempt_id: "attempt",
    run_id: "run",
    interaction_id: "run:question:q",
    status: "pending",
    prompt: "写入 orders.py?",
  } as AgentInboxItem;
  const live = {
    kind: "question",
    session_id: "worker",
    canvas_id: "c",
    run_id: "run",
    question_id: "q",
    call_id: "call",
    questions: [],
  } as AgentInboxItem;
  const { questions } = deskModel(
    view,
    bot,
    {},
    {},
    [
      ["decision", decision],
      ["live", live],
    ],
    true,
  );
  expect(questions).toEqual([["decision", decision]]);
  render(
    <>
      <div tabIndex={-1} data-question="decision">
        卡片
      </div>
      <ComposerDock zh tasks={[task]} peek={vi.fn()} inbox={questions} />
    </>,
  );
  const card = screen.getByText("卡片");
  card.scrollIntoView = vi.fn();
  click("1 待处理 · 测试员 · 写入 orders.py?");
  expect(card).toHaveFocus();
  expect(card.scrollIntoView).toHaveBeenCalledOnce();
});

it("allows delivered statuses only, reuses the request key on retry and recovers the answer", async () => {
  for (const status of ["released", "completed", "verified", "awaiting_verification"])
    expect(canFollowUp({ ...worker, status })).toBe(true);
  const { container, rerender } = render(
    <WorkerFollowUp zh worker={{ ...worker, status: "running" }} taskId="task" />,
  );
  expect(container).toBeEmptyDOMElement();
  rerender(<WorkerFollowUp zh worker={worker} taskId="task" />);
  click("继续追问");
  expect(button("发送追问")).toBeDisabled();
  fireEvent.change(screen.getByLabelText("只读追问"), { target: { value: "  哪一行？ " } });
  followUpAttempt.mockRejectedValueOnce(new Error("retry"));
  click("发送追问");
  await waitFor(() => expect(pushToast).toHaveBeenCalled());
  click("发送追问");
  await screen.findByText("继续追问");
  expect(followUpAttempt.mock.calls[1]).toEqual(followUpAttempt.mock.calls[0]);
  expect(followUpAttempt.mock.calls[1].slice(0, 3)).toEqual(["task", "attempt", "哪一行？"]);
  expect(recoverRun).toHaveBeenCalledWith("reply");
});
