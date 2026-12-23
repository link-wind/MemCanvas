import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../../api/client";
import type { AgentTraceToolCall } from "../../api/types";
import { useWorkspaceStore as workspace } from "../../stores/useWorkspaceStore";
import { useAgentThreadsStore as threads } from "../../stores/useAgentThreadsStore";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useModalStore } from "../../stores/useModalStore";
import { deliver } from "../../stores/threadDelivery";
import { MarkdownView } from "../inspector/MarkdownView";
import { PendingMessage } from "./PendingMessage";
import { Message } from "./Message";
import { useComposerMediaStore as media } from "./composer/useComposerMediaStore";
import { ReasoningRow } from "./ReasoningRow";
import { ToolRunRow } from "./ToolRunRow";
import { describeTool, toolSummary } from "./toolSummary";

const button = (name: string) => screen.getByRole("button", { name });
function mockClient(data: object) {
  workspace.setState({
    client: data as MemCanvasApiClient,
    workspace: { workspace_dir: "/w", repo_root: "/repo", name:"test", canvas_count:1, capsule_count:0 },
  });
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.useRealTimers();
  threads.getState().reset();
  media.getState().resetAll();
  workspace.setState(workspace.getInitialState(), true);
});

it("keeps thinking independent across live, final and remounted rows", () => {
  vi.useFakeTimers();
  const { rerender, unmount } = render(<ReasoningRow runId="r" zh started={Date.now()} text="分析" />);
  act(() => vi.advanceTimersByTime(2000));
  fireEvent.click(button("思考中… 2s"));
  const saved = <ReasoningRow runId="r" zh duration={4050} text="分析结果" />;
  rerender(saved);
  expect(button("已思考 4s")).toHaveAttribute("aria-expanded","true");
  unmount();
  render(<>{saved}<ReasoningRow runId="next" zh duration={1000} text="思考" /></>);
  expect(button("已思考 4s")).toHaveAttribute("aria-expanded","true");
  expect(button("已思考 1s")).toHaveAttribute("aria-expanded","false");
});

it("groups files by action and expands per-tool output", () => {
  const call = (name: string, args: Record<string,unknown>): AgentTraceToolCall =>
    ({name, args, ok:true, token_cost:0, duration_ms:12, summary:{output:"done"}});
  const calls = [call("Read",{file_path:"a.ts"}),call("file_read",{path:"b.ts"}),
    call("codex.commandExecution",{command:"pytest -q"})];
  const label = toolSummary(calls.map(c => describeTool(c)), true);
  expect(label).toBe("读取了 2 个文件 · 运行了 pytest ✓");
  expect(toolSummary([describeTool(call("codex.fileChange",{paths:["a","b"]})),
    describeTool(call("Glob",{})),describeTool(call("WebSearch",{})),describeTool(call("mcp__docs__find",{}))],true))
    .toBe("编辑了 2 个文件 · 搜索了代码 · 搜索了网页 · 调用了 docs / find ✓");
  expect(toolSummary([
    describeTool(call("File ../../SKILL.md", { Path: "/repo/SKILL.md" })),
    describeTool(call("ls -la /tmp", { CommandLine: "ls -la /tmp" })),
    describeTool(call("\"codex auth\" on Web", {})),
  ], true)).toBe("读取了 1 个文件 · 运行了 ls · 搜索了网页 ✓");
  render(<ToolRunRow runId="r" calls={calls} zh elapsed={2} status="completed" />);
  fireEvent.click(screen.getByTitle(label));
  expect(screen.getByTitle(label)).toHaveTextContent("2s");
  expect(button("b.ts")).toBeVisible();
  expect(screen.getByText("pytest -q")).toBeVisible();
  fireEvent.click(button("工具输出 Read"));
  expect(screen.getByText("done")).toBeVisible();
  fireEvent.click(button("工具输出 Read"));
  expect(screen.queryByText("done")).toBeNull();
});

it("uses distinct user and assistant actions and opens the fork", async () => {
  const rewindSession = vi.fn().mockResolvedValue({session_id:"s",rewound_run_ids:["r"],prompt:"restore"});
  const forkSession = vi.fn().mockResolvedValue({id:"fork",canvas_id:"c"});
  mockClient({rewindSession, forkSession, previewRewind: async () => ({ turn_count: 2, restorable: false })});
  const open = vi.spyOn(workspace.getState(),"openAgentsSession").mockImplementation(() => {});
  const {container} = render(<>
    <Message zh message={{id:"r",text:"prompt"}} runId="r" sessionId="s"/>
    <Message zh latest message={{id:"r:answer",text:"abc".repeat(600)}} runId="r" sessionId="s">
      <p>answer</p>
    </Message>
  </>);
  expect(screen.getByText("prompt")).toHaveClass("desk-user");
  expect(screen.getByText("answer")).not.toHaveClass("desk-user");
  const answer = container.querySelector<HTMLElement>('[data-latest="true"]')!;
  answer.scrollIntoView = vi.fn();
  fireEvent.click(button("回到回复顶部"));
  expect(answer.scrollIntoView).toHaveBeenCalled();
  fireEvent.click(button("分叉会话"));
  await waitFor(() => expect(open).toHaveBeenCalledWith("fork","c"));
  expect(forkSession).toHaveBeenCalledWith("s","r");
  fireEvent.click(button("回滚到此消息"));
  await screen.findByText(/将回退 2 轮/);
  expect(rewindSession).not.toHaveBeenCalled();
  expect(button("同时还原文件改动")).toBeDisabled();
  fireEvent.click(button("仅回退对话保留文件"));
  await waitFor(() => expect(threads.getState().draftsBySession.s).toBe("restore"));
  expect(rewindSession).toHaveBeenCalledWith("s", "r", false);
  expect(threads.getState().rewoundBySession.s.has("r")).toBe(true);
});

it("retries inline signed-out failures, opens settings and restores edits", async () => {
  const settings = vi.spyOn(useModalStore.getState(),"openSettingsModal").mockImplementation(() => {});
  const body = {session_id:"s", prompt:"check", coding_agent:"codex" as const, idempotency_key:"stable"};
  const send = vi.fn().mockRejectedValue(new Error("signed_out"));
  render(<PendingMessage sid="s" zh />);
  await act(() => deliver(body, send, "check"));
  fireEvent.click(button("去登录"));
  expect(settings).toHaveBeenCalledWith("coding","codex");
  fireEvent.click(button("重试"));
  await waitFor(() => expect(button("编辑")).toBeVisible());
  expect(send).toHaveBeenCalledTimes(2);
  fireEvent.click(button("编辑"));
  expect(threads.getState().draftsBySession.s).toBe("check");
  expect(screen.queryByText("重试")).toBeNull();
});

it("previews only relative file references outside fenced blocks when bound", async () => {
  const getRepoFile = vi.fn().mockResolvedValue({content:"source"});
  mockClient({getRepoFile});
  render(<MarkdownView content={"查看 `src/app.tsx` 和 packages/lib/file.py:42\n\n```\nother/file.py\n```"} />);
  expect(button("src/app.tsx")).toBeVisible();
  expect(screen.queryByRole("button",{name:"other/file.py"})).toBeNull();
  fireEvent.click(button("packages/lib/file.py:42"));
  expect(await screen.findByText("source")).toBeVisible();
  expect(getRepoFile).toHaveBeenCalledWith("packages/lib/file.py", undefined);
});

it("loads workspace images using the authorized project client and releases the URL", async () => {
  const getRepoImage = vi.fn().mockResolvedValue("blob:preview");
  mockClient({getRepoImage});
  const previous = useCanvasStore.getState().activeCanvasId;
  useCanvasStore.setState({activeCanvasId:"c"});
  const revoke = vi.fn();
  vi.stubGlobal("URL", { revokeObjectURL: revoke });
  try {
    const {unmount} = render(<ToolRunRow runId="image" calls={[
      {name:"Read",args:{path:"/repo/img/picture.png"},ok:true,token_cost:0},
    ]} zh elapsed={1} status="completed" />);
    expect(await screen.findByRole("img")).toHaveAttribute("src","blob:preview");
    expect(getRepoImage).toHaveBeenCalledWith("img/picture.png","c");
    unmount();
    expect(revoke).toHaveBeenCalledWith("blob:preview");
  } finally {
    vi.unstubAllGlobals();
    useCanvasStore.setState({activeCanvasId:previous});
  }
});

it("coalesces streaming updates and flushes the final answer immediately", () => {
  let callback!: FrameRequestCallback;
  const frame = vi.spyOn(window, "requestAnimationFrame").mockImplementation(cb => { callback = cb; return 1; });
  const {rerender} = render(<MarkdownView streaming content="A" />);
  rerender(<MarkdownView streaming content="AB" />);
  rerender(<MarkdownView streaming content="ABC" />);
  expect(frame).toHaveBeenCalledOnce();
  expect(screen.getByText("A")).toBeVisible();
  act(() => callback(55));
  expect(screen.getByText("ABC")).toBeVisible();
  rerender(<MarkdownView content="ABC-final" />);
  expect(screen.getByText("ABC-final")).toBeVisible();
});

it("restores the isolated draft only after the server confirms file recovery", async () => {
  const attachment = {
    id: "att", name: "notes.txt", kind: "text", media_type: "text/plain",
    size_bytes: 3, created_at: "now", url: "/attachments/att",
  };
  const rewindSession = vi.fn().mockRejectedValueOnce(new Error("Checkout busy")).mockResolvedValue({
    session_id: "s", rewound_run_ids: ["r"], prompt: "try again", files_restored: true,
    pre_rewind_ref: "refs/memcanvas/pre-rewind/12345678abcd", restored_attachments: [attachment],
  });
  mockClient({ rewindSession, previewRewind: async () => ({
    turn_count: 1, restorable: true, worktree_isolated: true,
  }) });
  threads.getState().setDraft("s", "unsent");
  threads.getState().setDraft("another", "preserved");
  const toast = vi.spyOn(workspace.getState(), "pushToast");
  render(<Message zh message={{ id: "r", text: "try again" }} runId="r" sessionId="s" />);
  fireEvent.click(button("回滚到此消息"));
  await screen.findByText("隔离工作树检查点");
  fireEvent.click(button("同时还原文件改动"));
  expect(await screen.findByRole("alert")).toHaveTextContent("Checkout busy");
  expect(threads.getState().draftsBySession.s).toBe("unsent");
  expect(media.getState().attachmentsBySession.s).toBeUndefined();
  fireEvent.click(button("同时还原文件改动"));
  await waitFor(() => expect(threads.getState().draftsBySession.s).toBe("try again"));
  expect(rewindSession).toHaveBeenCalledWith("s", "r", true);
  expect(threads.getState().draftsBySession.another).toBe("preserved");
  expect(media.getState().historyBySession.s).toContain("unsent");
  expect(media.getState().attachmentsBySession.s).toEqual([{ ...attachment, status: "ready" }]);
  expect(toast).toHaveBeenCalledWith(expect.stringContaining("12345678"), "info");
});
