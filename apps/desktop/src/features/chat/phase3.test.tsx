import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../../api/client";
import type { AgentSession, CodingAgentInfo, QueuedTurnItem } from "../../api/types";
import { useWorkspaceStore as workspace } from "../../stores/useWorkspaceStore";
import { useAgentThreadsStore as threads, type ThreadRun } from "../../stores/useAgentThreadsStore";
import { ThreadComposer } from "../agents/ThreadComposer";
import { ApprovalReviewCard } from "../inspector/ApprovalReviewCard";
import { QuestionOptionCard } from "../inspector/QuestionOptionCard";
import { Message } from "./Message";
import { useComposerMediaStore as media } from "./composer/useComposerMediaStore";
import { ImageAnnotator } from "./composer/ImageAnnotator";

const session: AgentSession = {
  id: "s", canvas_id: "demo", executor: "codex", title: "Test", model: "",
  archived: false, turn_count: 0, bound_node_ids: [], updated_at: "",
};
const launch = vi.fn();
const upload = vi.fn();
const reorder = vi.fn();
const edit = vi.fn();
const button = (name: string) => screen.getByRole("button", {name});
const field = () => screen.getByRole("textbox", {name:"Message"});
const picture = (name: string) => ({
  id:name, name, kind:"image" as const, size_bytes:3, media_type:"image/png", created_at:"", url:"",
});
const file = new File(["png"], "sample.png", {type:"image/png"});

function mount() {
  return render(<main className="mc-chat-pane">
    <Message sessionId="s" message={{id:"m",text:"original excerpt"}} zh={false}/>
    <ThreadComposer session={session}/>
  </main>);
}

beforeEach(() => {
  workspace.setState({
    locale:"en",
    codingAgents:[{id:"codex", available:true, supported_permissions:["read-only"]} as CodingAgentInfo],
    client:{
      uploadComposerAttachment:upload, composerAttachmentUrl:() => "/file.png",
      reorderQueuedTurns:reorder, editQueuedTurn:edit, getCodingCatalog:async () => [],
    } as unknown as MemCanvasApiClient,
  });
  threads.setState({sessionsById:{s:session}, launch, draftsBySession:{s:"next"}});
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.resetAllMocks();
  localStorage.clear();
  media.getState().resetAll();
  threads.setState(threads.getInitialState(),true);
  workspace.setState(workspace.getInitialState(),true);
});

it("quotes a range through a portal, jumps and dismisses without changing editor text", async () => {
  const {container} = mount();
  const source = screen.getByText("original excerpt");
  const msg = source.closest<HTMLElement>("[data-message]")!;
  msg.scrollIntoView = vi.fn();
  const range = document.createRange();
  range.setStart(source.firstChild!, 9);
  range.setEnd(source.firstChild!, 16);
  window.getSelection()!.removeAllRanges();
  window.getSelection()!.addRange(range);
  fireEvent(document, new Event("selectionchange"));
  const add = await screen.findByRole("button", {name:"Add to chat"});
  expect(container.contains(add)).toBe(false);
  expect(fireEvent.keyDown(document, {ctrlKey:true, key:"c"})).toBe(true);
  fireEvent.click(add);
  expect(media.getState().replyBySession.s).toMatchObject({text:"excerpt",messageId:"m"});
  fireEvent.click(screen.getByText("excerpt"));
  expect(msg.scrollIntoView).toHaveBeenCalledWith({behavior:"smooth",block:"center"});
  expect(msg.dataset.replyHighlight).toBe("true");
  fireEvent.click(button("Dismiss reply"));
  expect(media.getState().replyBySession.s).toBeUndefined();
  fireEvent.click(button("Quote reply"));
  expect(field()).toHaveTextContent(/^next$/);
  fireEvent.click(button("Run"));
  expect(launch.mock.calls[0][2].prompt).toBe("> You\n> original excerpt\n\nnext");
  act(() => launch.mock.calls[0][4]());
  expect(media.getState().replyBySession.s).toBeUndefined();
});

it("drops on the transcript, retries the original File and renumbers images", async () => {
  const {container} = mount();
  const transcript = screen.getByText("original excerpt");
  const dataTransfer = {types:["Files"],files:[file]};
  upload.mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce(picture("a"));
  fireEvent.dragEnter(transcript,{dataTransfer});
  expect(container.querySelector(".mc-chat-pane > .mc-drop-overlay")).toBeVisible();
  fireEvent.drop(transcript,{dataTransfer});
  fireEvent.click(await screen.findByText("Retry"));
  await waitFor(() => expect(container.querySelector(".mc-att-number")).toHaveTextContent("#1"));
  expect(upload.mock.calls[1][1]).toBe(file);
  act(() => media.getState().addAttachment("s", picture("b")));
  expect(Array.from(container.querySelectorAll(".mc-att-number"), n => n.textContent)).toEqual(["#1","#2"]);
  fireEvent.click(button("Remove attachment a"));
  expect(field().querySelector('[data-pill="imageRef"]')).toHaveTextContent("#1");
  expect(container.querySelector(".mc-att-number")).toHaveTextContent("#1");
});

it("exports a new annotated PNG and supports undo and clear", async () => {
  const save = vi.fn();
  const ctx = {drawImage:vi.fn(), fillText:vi.fn(), beginPath:vi.fn(), arc:vi.fn(), fill:vi.fn(), strokeRect:vi.fn()};
  vi.spyOn(HTMLCanvasElement.prototype,"getContext").mockReturnValue(ctx as unknown as CanvasRenderingContext2D);
  vi.spyOn(HTMLCanvasElement.prototype,"toBlob").mockImplementation(cb => cb(new Blob(["copy"])));
  const {container} = render(<ImageAnnotator canvasId="demo" item={picture("sample.png")} zh={false} save={save}/>);
  Object.defineProperties(container.querySelector("img")!, {naturalWidth:{value:300},naturalHeight:{value:150}});
  fireEvent.click(button("Annotate"));
  const canvas = container.querySelector("canvas")!;
  canvas.setPointerCapture = vi.fn();
  canvas.getBoundingClientRect = () => new DOMRect(0,0,300,150);
  const mark = () => {
    fireEvent.pointerDown(canvas,{button:0,clientX:30,clientY:30});
    fireEvent.pointerUp(canvas,{clientX:160,clientY:100});
  };
  mark();
  fireEvent.click(button("Undo"));
  expect(button("Save annotated copy")).toBeDisabled();
  mark();
  fireEvent.click(button("Clear"));
  mark();
  fireEvent.click(button("Save annotated copy"));
  expect(ctx.strokeRect).toHaveBeenCalled();
  expect(ctx.fillText).toHaveBeenCalledWith("1",30,30);
  expect(save.mock.calls[0][0]).toMatchObject({name:"sample-annotated.png",type:"image/png"});
});

it("rolls back a rejected reorder, supports drag, steer highlight and multiline IME edits", async () => {
  const queue = ["a","b"].map(id => ({id,session_id:"s",prompt:id,attachments:[{id:"pic"}]} as QueuedTurnItem));
  threads.setState({queueBySession:{s:queue},activeRunBySession:{s:"run"},
    runsById:{run:{codexTurn:{can_steer:true}} as ThreadRun}});
  const {container} = mount();
  const rows = () => container.querySelectorAll<HTMLElement>(".mc-queue-row");
  fireEvent.keyDown(window,{key:"Control",ctrlKey:true});
  expect(rows()[0].dataset.steerTarget).toBe("true");
  expect(button("Send follow-up")).toBeVisible();
  fireEvent.keyUp(window,{key:"Control"});
  reorder.mockRejectedValueOnce(new Error("409")).mockResolvedValueOnce([...queue].reverse());
  fireEvent.keyDown(rows()[0],{key:"ArrowDown",altKey:true});
  expect(rows()[0].dataset.queueItem).toBe("b");
  await waitFor(() => expect(rows()[0].dataset.queueItem).toBe("a"));
  const dataTransfer = {setData:vi.fn(), types:[], files:[]};
  fireEvent.dragStart(rows()[0].querySelector("button")!,{dataTransfer});
  fireEvent.dragOver(rows()[1],{dataTransfer});
  fireEvent.drop(rows()[1],{dataTransfer});
  await waitFor(() => expect(threads.getState().queueBySession.s[0].id).toBe("b"));
  expect(reorder).toHaveBeenCalledWith("s",{item_ids:["b","a"]});
  fireEvent.click(screen.getAllByLabelText("Edit queued message")[0]);
  const input = screen.getByRole("textbox",{name:"Edit queued message"});
  expect(input).toHaveClass("mc-prompt");
  fireEvent.keyDown(input,{key:"Enter",shiftKey:true});
  fireEvent.keyDown(input,{key:"Enter",keyCode:229});
  expect(edit).not.toHaveBeenCalled();
  act(() => {
    const editor = (input as HTMLElement & {editor: import("@tiptap/react").Editor}).editor;
    editor.chain().selectAll().insertContent([{type:"text",text:"a"},{type:"hardBreak"},{type:"text",text:"b"}]).run();
  });
  fireEvent.keyDown(input,{key:"Enter"});
  await waitFor(() => expect(edit).toHaveBeenCalledWith("s","b",{prompt:"a\nb",attachments:[{id:"pic"}]}));
});

it.each([true,false])("labels denial delivery accurately for feedback %s", async decline_feedback => {
  const respond = vi.fn();
  render(<ApprovalReviewCard pending={{run_id:"r",approval_id:"a",call_id:"c",args:{},
    name:decline_feedback ? "Bash" : "codex.command", decline_feedback}}
    locale="en" nodes={[]} onRespond={respond}/>);
  fireEvent.click(button(decline_feedback ? "Reject" : "Add local note"));
  const note = screen.getByRole("textbox",{name:decline_feedback ? /sent to Agent/ : /locally only/});
  fireEvent.change(note,{target:{value:"check docs"}});
  fireEvent.keyDown(note,{key:"Enter"});
  await waitFor(() => expect(respond).toHaveBeenCalledWith(false,"check docs",false));
});

it("uploads removable question attachments separately from the composer", async () => {
  const submit = vi.fn();
  upload.mockResolvedValue(picture("review.png"));
  render(<QuestionOptionCard canvasId="demo" locale="en" onSubmit={submit}
    pending={{question_id:"q",run_id:"r",call_id:"c",questions:[{question:"Screenshot?",options:[]}]}}/>);
  const attach = () => fireEvent.change(screen.getByLabelText("+ Attach image/file"),{target:{files:[file]}});
  attach();
  fireEvent.click(await screen.findByLabelText("Remove attachment review.png"));
  expect(button("Submit")).toBeDisabled();
  attach();
  await screen.findByText("review.png");
  fireEvent.click(button("Submit"));
  await waitFor(() => expect(submit).toHaveBeenCalledWith(expect.any(Array),false,[expect.objectContaining({id:"review.png"})]));
  expect(media.getState().attachmentsBySession.s).toBeUndefined();
});

it("does not resurrect an attachment removed during upload", async () => {
  let complete!: (image: ReturnType<typeof picture>) => void;
  upload.mockImplementation(() => new Promise(resolve => { complete = resolve; }));
  const remove = vi.fn().mockResolvedValue({});
  workspace.getState().client!.deleteComposerAttachment = remove;
  mount();
  fireEvent.drop(screen.getByText("original excerpt"), {dataTransfer:{types:["Files"],files:[file]}});
  expect(screen.getByLabelText("Uploading")).toBeVisible();
  expect(button("Run")).toBeDisabled();
  fireEvent.click(button("Remove attachment sample.png"));
  await act(async () => complete(picture("late")));
  expect(remove).toHaveBeenCalledWith("demo","late");
  expect(media.getState().attachmentsBySession.s).toBeUndefined();
});

it("keeps one-click decline when the driver has no denial message channel", async () => {
  const respond = vi.fn();
  render(<ApprovalReviewCard pending={{run_id:"r",approval_id:"a",call_id:"c",args:{},
    name:"ACP tool", decline_feedback:false}} locale="en" nodes={[]} onRespond={respond}/>);
  fireEvent.click(button("Reject"));
  await waitFor(() => expect(respond).toHaveBeenCalledWith(false,"",false));
});
