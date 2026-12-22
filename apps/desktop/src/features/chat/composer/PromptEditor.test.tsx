import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { Editor } from "@tiptap/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../../../api/client";
import type { AgentSession, CodingAgentInfo, RepoStatusResponse } from "../../../api/types";
import { useWorkspaceStore as workspace } from "../../../stores/useWorkspaceStore";
import { useAgentThreadsStore as threads } from "../../../stores/useAgentThreadsStore";
import { ThreadComposer } from "../../agents/ThreadComposer";
import { ComposerBots } from "./ComposerAutocompleteMenu";
import { useComposerMediaStore as media } from "./useComposerMediaStore";
import { pillContent, promptText } from "./editorPills";
import { fuzzyMatch } from "./fuzzyMatch";

const session: AgentSession = {
  id: "editor", canvas_id: "demo", executor: "codex", title: "Test", model: "",
  archived: false, turn_count: 0, bound_node_ids: [], updated_at: "",
};
const bot = { id: "bot", canvas_id: "demo", name: "Scout", archived: 0, home_session_id: "home", coordinator: 1, role: "" };
const focus = vi.fn();
const launch = vi.fn();
const getSkills = vi.fn();
const paste = (text: string) => fireEvent.paste(field(), { clipboardData: { getData: () => text } });
const field = () => screen.getByRole("textbox", { name: "Message" }) as HTMLElement & { editor: Editor };
const press = (key: string) => fireEvent.keyDown(field(), { key });
function mount() {
  return render(<ComposerBots.Provider value={{bots:[bot],tasks:[]}}>
    <ThreadComposer session={session} />
  </ComposerBots.Provider>);
}

beforeEach(() => {
  getSkills.mockResolvedValue([{ name: "scan", scope: "project", description: "Review code" }]);
  workspace.setState({
    locale: "en", focusCanvasNode: focus,
    repoStatus: { bound: true, is_git_repo: true } as RepoStatusResponse,
    codingAgents: [{ id: "codex", available: true, supported_permissions: ["read-only"] } as CodingAgentInfo],
    client: {
      getSkills, composerAttachmentUrl: () => "/test.png", listQueuedTurns: async () => [], getCodingCatalog: async () => [],
      getRepoFiles: async () => ({ files: [{ path: "src/AgentModelPopover.tsx" }] }),
      getRepoFile: async () => ({ content: "plain source" }),
      uploadComposerAttachment: async (_id: string, file: File) => ({
        kind: "text", id: "paste", size_bytes: file.size, name: file.name,
      }),
    } as unknown as MemCanvasApiClient,
  });
  threads.setState({ sessionsById: { editor: session }, launch });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.clearAllMocks();
  localStorage.clear();
  media.getState().resetAll();
  threads.setState(threads.getInitialState(), true);
  workspace.setState(workspace.getInitialState(), true);
});

it("keeps HTML and Markdown literal; only toggles the task marker", () => {
  mount();
  const text = "# Heading\n```ts\n- [ ] code\n```\n- [ ] Task\n**bold** *italic* `code` <b>html</b>\n> quote";
  paste(text);
  const editor = field().editor;
  expect(Object.keys(editor.schema.marks)).toEqual([]);
  expect(promptText(editor.state.doc)).toBe(text);
  expect(field().querySelector(".mc-md-language")).toHaveTextContent("ts");
  expect(field().querySelectorAll(".mc-md-task")).toHaveLength(1);
  fireEvent.click(screen.getByRole("checkbox"));
  expect(promptText(editor.state.doc)).toBe(text.replace("[ ] Task", "[x] Task"));
  fireEvent.click(screen.getByRole("checkbox"));
  expect(promptText(editor.state.doc)).toBe(text);
});

it("loads skills with retry, inserts a skill and fuzzy file, previews and deletes each atom", async () => {
  getSkills.mockRejectedValueOnce(new Error("offline"));
  mount();
  paste("/");
  await waitFor(() => expect(screen.getByText("Commands")).toBeVisible());
  fireEvent.click(await screen.findByText(/Retry/));
  fireEvent.click(await screen.findByRole("option", { name: /scan/ }));
  expect(await screen.findByText("$scan")).toBeVisible();
  expect(fuzzyMatch("ComposerCard.tsx", "cmc")?.indices).toEqual([0,2,8]);
  paste("@amp");
  const file = await screen.findByRole("option", { name: "src/AgentModelPopover.tsx" });
  expect(file.querySelectorAll("mark")).toHaveLength(3);
  fireEvent.click(file);
  expect(threads.getState().draftsBySession.editor).toBe("$scan@src/AgentModelPopover.tsx");
  fireEvent.click(await screen.findByText("@AgentModelPopover.tsx"));
  expect(await screen.findByRole("dialog")).toHaveTextContent("plain source");
  fireEvent.click(screen.getByLabelText("Close preview"));
  press("Backspace");
  expect(field()).toHaveTextContent("$scan");
  press("Backspace");
  expect(field()).toHaveTextContent("");
});

it("navigates bot sessions with arrows and empty-query Backspace", async () => {
  mount();
  paste("@");
  press("ArrowRight");
  expect(await screen.findByRole("option", {name:/Home conversation/})).toBeVisible();
  press("Backspace");
  expect(screen.getByRole("option", {name:"Scout"})).toBeVisible();
  press("ArrowRight");
  press("Enter");
  expect(field()).toHaveTextContent("@[Scout · Home conversation](session:home)");
});

it("restores complete pasted text on copy and preview, removes it atomically", async () => {
  mount();
  const text = "large pasted text\n".repeat(1100);
  paste(text);
  paste("after");
  fireEvent.click(await screen.findByText(/Pasted text/));
  expect(screen.getByRole("dialog").querySelector("pre")?.textContent).toBe(text);
  fireEvent.click(screen.getByLabelText("Close preview"));
  const { view, state } = field().editor;
  const slice = state.doc.slice(1, 2);
  expect(view.props.clipboardTextSerializer!(slice, view)).toBe(text);
  expect(promptText(state.doc)).toBe("after");
  act(() => { field().editor.commands.setTextSelection(2); });
  press("Backspace");
  expect(media.getState().attachmentsBySession.editor).toBeUndefined();
  expect(field().querySelector("[data-pill]")).toBeNull();
});

it("keeps an async large-paste pill at its original caret when typing continues", async () => {
  let finish!: (item: { kind: "text"; id: string; size_bytes: number; name: string }) => void;
  const client = workspace.getState().client!;
  vi.spyOn(client, "uploadComposerAttachment").mockImplementation(
    (_id: string, file: File) =>
      new Promise((resolve) => {
        finish = resolve as unknown as typeof finish;
        void file;
      }) as ReturnType<MemCanvasApiClient["uploadComposerAttachment"]>,
  );
  mount();
  paste("before ");
  const text = "async paste line\n".repeat(1100);
  paste(text);
  paste("after");
  act(() => finish({ kind: "text", id: "async-paste", size_bytes: text.length, name: "pasted.txt" }));
  await waitFor(() => expect(field().querySelector('[data-pill="pastedText"]')).not.toBeNull());
  const { doc } = field().editor.state;
  const serialized = doc.textBetween(0, doc.content.size, "\n", (n) => (n.attrs.pill ? "[PILL]" : ""));
  expect(serialized).toBe("before [PILL]after");
});

it("syncs image numbering and memory references including click and undo", async () => {
  mount();
  act(() => {
    for (const id of ["a","b"]) media.getState().addAttachment("editor", {
      id, kind: "image", name: id + ".png", size_bytes: 20, media_type: "image/png", url: "", created_at: "",
    });
    media.getState().addMemoryRef("editor", { title: "Context", nodeId: "node", canvasId: "demo" });
  });
  fireEvent.click(await screen.findByText("Context"));
  expect(focus).toHaveBeenCalledWith("node", "demo");
  expect(field()).not.toHaveTextContent("@HEAD:");
  press("Backspace");
  expect(media.getState().memoryRefsBySession.editor).toBeUndefined();
  act(() => media.getState().removeAttachment("editor", "a"));
  await waitFor(() => expect(field().querySelectorAll('[data-pill="imageRef"]')).toHaveLength(1));
  fireEvent.click(field().querySelector('[data-pill="imageRef"] button')!);
  expect(screen.getByRole("dialog", {name:"b.png"})).toBeVisible();
  fireEvent.click(screen.getByLabelText("Close preview"));
  press("Backspace");
  act(() => { field().editor.commands.undo(); });
  expect(media.getState().attachmentsBySession.editor?.[0].id).toBe("b");
});

it("blocks IME submission, menu picks and asynchronous clears", async () => {
  mount();
  paste("中文 @");
  const row = await screen.findByRole("option", {name:"Scout"});
  fireEvent.compositionStart(field());
  act(() => threads.getState().setDraft("editor", ""));
  fireEvent.click(row);
  press("Enter");
  expect(field()).toHaveTextContent("中文 @");
  expect(screen.queryByText("Home conversation")).toBeNull();
  fireEvent.compositionEnd(field());
  fireEvent.keyDown(field(), {key:"Enter", keyCode:229});
  expect(launch).not.toHaveBeenCalled();
});

it("restores JSON and caret per session and reports storage failure without blocking input", async () => {
  const first = mount();
  paste("abc");
  act(() => {
    field().editor.commands.insertContent(pillContent({type:"fileRef",path:"src/a.ts"}));
    field().editor.commands.setTextSelection(2);
  });
  first.unmount();
  threads.setState({draftsBySession:{}});
  const other = render(<ThreadComposer session={{...session,id:"other"}} />);
  expect(field()).toHaveTextContent("");
  other.unmount();
  mount();
  await waitFor(() => expect(field().querySelector("[data-pill]")).toHaveTextContent("@a.ts"));
  expect(field().editor.state.selection.from).toBe(2);
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new DOMException("full","QuotaExceededError"); });
  paste("!");
  await waitFor(() => expect(screen.getByLabelText("Draft not saved locally")).toBeVisible());
  expect(field()).toHaveTextContent("a!bc");
});
