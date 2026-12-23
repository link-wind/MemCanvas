import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { Editor } from "@tiptap/react";
import { afterEach, expect, it, vi } from "vitest";
import type { AgentInboxItem } from "../../../api/types";
import { useAgentThreadsStore as threads } from "../../../stores/useAgentThreadsStore";
import { useWorkspaceStore as workspace } from "../../../stores/useWorkspaceStore";
import { ThreadComposer } from "../../agents/ThreadComposer";
import { DockedPromptCard } from "../DockedPromptCard";
import { QuestionOptionCard } from "../../inspector/QuestionOptionCard";
import { ApprovalReviewCard } from "../../inspector/ApprovalReviewCard";
import { baseSession, setupWorkspace } from "./composerFixtures";
import { cachedEditors, rememberEditor } from "./draftTools";
import { suspiciousPaste } from "./editorKeys";
import { useComposerMediaStore as media } from "./useComposerMediaStore";

const sid = baseSession.id;
const field = () => screen.getByLabelText("任务描述") as HTMLElement & { editor: Editor };
const paste = (text: string) => fireEvent.paste(field(), { clipboardData: { getData: () => text } });
const approval: AgentInboxItem = {
  kind:"approval", approval_id:"request", run_id:"r", session_id:sid, canvas_id:"cv", call_id:"c",
  args:{}, name:"Bash", decline_feedback:true,
};
const questions: AgentInboxItem = {
  kind:"question", question_id:"ask", run_id:"r", session_id:sid, canvas_id:"cv", call_id:"c",
  questions: ["first", "second"].map(question => ({ question, options:[{ label:"A" }, { label:"B" }] })),
};
const respond = vi.fn(async () => {});
function pane(item?: AgentInboxItem, session = baseSession) {
  return <main className="mc-chat-pane">
    <div tabIndex={0}>transcript</div>
    <DockedPromptCard items={item ? [[item.kind, item]] : []} zh renderItem={current =>
      current.kind === "approval" ? <ApprovalReviewCard pending={current} page="agents" nodes={[]} locale="zh" onRespond={respond} />
      : current.kind === "question" && <QuestionOptionCard pending={current} sessionId={sid} locale="zh" onSubmit={respond} />
    } />
    <ThreadComposer session={session} />
  </main>;
}

afterEach(() => {
  cleanup();
  threads.getState().reset();
  workspace.setState(workspace.getInitialState(), true);
  vi.useRealTimers();
  vi.clearAllMocks();
  localStorage.clear();
});

it.each([approval, questions])("defers incoming $kind until 1500ms after the last edit", item => {
  setupWorkspace();
  vi.useFakeTimers();
  const {rerender} = render(pane());
  act(() => field().focus());
  paste("first");
  rerender(pane(item));
  expect(screen.getByText(/稍后展开/)).toBeVisible();
  act(() => vi.advanceTimersByTime(1100));
  paste(" second");
  act(() => vi.advanceTimersByTime(1499));
  expect(screen.queryByRole("region")).toBeNull();
  expect(field()).toHaveFocus();
  act(() => vi.advanceTimersByTime(1));
  expect(screen.getByRole("region")).toBeVisible();
});

it("accepts typing to decline, includes feedback, then focuses the composer", async () => {
  setupWorkspace();
  const {rerender} = render(pane(approval));
  fireEvent.keyDown(screen.getByText("transcript"), {key:"N"});
  const feedback = screen.getByPlaceholderText("说明原因或建议…");
  expect(feedback).toHaveValue("N");
  expect(feedback).toHaveFocus();
  fireEvent.change(feedback, {target:{value:"No deletion"}});
  await act(async () => { fireEvent.keyDown(feedback, {key:"Enter"}); });
  expect(respond).toHaveBeenCalledWith(false, "No deletion", false);
  rerender(pane());
  expect(field()).toHaveFocus();
});

it("handles Alt+digit in a field, advances after 200ms, uses plain digits and recovers displaced text with Undo", () => {
  setupWorkspace();
  vi.useFakeTimers();
  const {container} = render(pane(questions));
  fireEvent.click(screen.getAllByText(/自定义补充/)[0]);
  const custom = screen.getByPlaceholderText(/输入你的偏好/);
  fireEvent.change(custom, {target:{value:"my own answer"}});
  fireEvent.keyDown(custom, {key:"1"});
  expect(field()).toHaveTextContent("");
  fireEvent.keyDown(custom, {key:"¡", code:"Digit1", altKey:true});
  expect(field()).toHaveTextContent("my own answer");
  const next = container.querySelector('[data-choice="1"]')!;
  act(() => vi.advanceTimersByTime(199));
  expect(next).not.toHaveFocus();
  act(() => vi.advanceTimersByTime(1));
  expect(next).toHaveFocus();
  fireEvent.keyDown(next, {key:"2"});
  expect(screen.getAllByText("B")[1].closest("button")).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(screen.getByText("撤销"));
  expect(field()).toHaveTextContent("");
  fireEvent.click(screen.getAllByText(/自定义补充/)[1]);
  fireEvent.change(screen.getByPlaceholderText(/输入你的偏好/), {target:{value:"saved on close"}});
  fireEvent.click(screen.getByText("收起查看对话"));
  expect(field()).toHaveTextContent("saved on close");
});

it("inserts the first printable key, keeps selection and undo/redo per session, bounds the LRU and clears on reset", () => {
  setupWorkspace();
  const { rerender, unmount } = render(pane());
  fireEvent.keyDown(screen.getByText("transcript"), {key:"A"});
  expect(field()).toHaveFocus();
  expect(field()).toHaveTextContent("A");
  paste("BC");
  act(() => { field().editor.commands.setTextSelection(2); });
  rerender(pane(undefined, {...baseSession, id:"other"}));
  expect(field()).toHaveTextContent("");
  paste("unrelated");
  rerender(pane());
  expect(field().editor.state.selection.head).toBe(2);
  act(() => { expect(field().editor.commands.undo()).toBe(true); });
  expect(field().textContent).not.toBe("ABC");
  act(() => { expect(field().editor.commands.redo()).toBe(true); });
  expect(field()).toHaveTextContent("ABC");
  const state = field().editor.state;
  unmount();
  for (let i = 0; i < 17; i++) rememberEditor("key" + i, state);
  expect(cachedEditors.size).toBe(16);
  expect(cachedEditors.has("key0")).toBe(false);
  threads.getState().reset();
  expect(cachedEditors.size).toBe(0);
});

it("switches to an idle caret after 15s and resets on activity", () => {
  setupWorkspace();
  vi.useFakeTimers();
  render(pane());
  act(() => field().focus());
  act(() => vi.advanceTimersByTime(15000));
  expect(field().dataset.idleCaret).toBe("true");
  fireEvent.keyDown(field(), { key:"a" });
  expect(field().dataset.idleCaret).toBeUndefined();
});

it("stashes a complete draft with attachment and swaps a short unsent message back", () => {
  setupWorkspace();
  render(pane());
  paste("long draft");
  act(() => media.getState().addAttachment(sid, { id:"one", name:"doc.txt", kind:"file",
    created_at:"", url:"", media_type:"text/plain", size_bytes:20 }));
  fireEvent.click(screen.getByText("暂存草稿"));
  expect(field()).toHaveTextContent("");
  expect(media.getState().attachmentsBySession[sid]).toHaveLength(0);
  paste("quick");
  fireEvent.click(screen.getByText("恢复暂存"));
  expect(field()).toHaveTextContent("long draft");
  expect(media.getState().attachmentsBySession[sid][0].id).toBe("one");
  fireEvent.click(screen.getByText("恢复暂存"));
  expect(field()).toHaveTextContent("quick");
});

it("quarantines suspicious clipboard data before large paste upload or draft persistence", () => {
  const client = setupWorkspace();
  render(pane());
  paste("existing");
  for (const prefix of ["sk-", "sk-ant-", "ghp_", "github_pat_", "AIza", "AKIA", "xoxb-", "xoxp-"])
    expect(suspiciousPaste(prefix + "placeholder")).toBe(true);
  paste("sk-" + "x".repeat(18000));
  expect(screen.getByRole("alert")).toBeVisible();
  expect(client.uploadComposerAttachment).not.toHaveBeenCalled();
  expect(threads.getState().draftsBySession[sid]).toBe("existing");
  fireEvent.click(screen.getByText("清除粘贴内容"));
  expect(screen.queryByRole("alert")).toBeNull();
  paste("ghp_placeholder");
  fireEvent.click(screen.getByText("忽略并保留"));
  expect(field()).toHaveTextContent("existingghp_placeholder");
});

it("can expand during the typing guard and leaves focused fields and modal dialogs alone", () => {
  setupWorkspace();
  const { rerender } = render(pane());
  paste("draft");
  rerender(pane(approval));
  fireEvent.click(screen.getByText("展开处理"));
  const feedback = screen.getByPlaceholderText("说明原因或建议…");
  fireEvent.keyDown(feedback, {key:"a"});
  expect(field()).toHaveTextContent("draft");
  rerender(<>{pane()}<dialog open>settings</dialog></>);
  fireEvent.keyDown(screen.getByText("transcript"), {key:"q"});
  expect(field()).toHaveTextContent("draft");
});

it("edits numbered images without duplicating them and restores the original draft on cancel", async () => {
  const { beginEdit } = await import("./DraftActions");
  const client = setupWorkspace();
  render(pane());
  paste("primary draft");
  act(() => beginEdit({ id:"queued", session_id:sid, canvas_id:"cv", project_id:"p", created_at:"", updated_at:"",
    state:"queued", prompt:"inspect #1 now", attachments:[{id:"img", name:"photo.png", kind:"image"}] }));
  const editing = screen.getByLabelText("编辑排队消息");
  expect(editing).toHaveTextContent("inspect #1 now");
  expect(editing.querySelectorAll('[data-pill="imageRef"]')).toHaveLength(1);
  fireEvent.click(screen.getByLabelText("移除附件 photo.png"));
  expect(client.deleteComposerAttachment).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("取消"));
  expect(field()).toHaveTextContent("primary draft");
});
