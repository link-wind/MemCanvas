import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../../api/client";
import type { MemoryItem } from "../../api/types";
import { useWorkspaceStore as store } from "../../stores/useWorkspaceStore";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { ProjectMemoryListView } from "./ProjectMemoryListView";

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const base: MemoryItem = {
  id: "a", kind: "decision", category: "constraint", title: "启动限制", content: "禁止网络等待",
  provenance: "auto_captured", auto_captured: true, source_run_id: "r", source_refs: ["boot.py"],
  drifted: true, drifted_files: ["boot.py"], pinned: false, created_at: "", updated_at: new Date().toISOString(),
};
const second: MemoryItem = {
  ...base, id: "b", title: "处理队列", content: "异步执行", category: "architecture",
  source_refs: [], drifted: false, drifted_files: [], provenance: "code_analysis", auto_captured: false,
};
function setup() {
  let items = [base, second];
  const api = {
    listMemoryItems: vi.fn(async () => ({ items, forgotten_count: 2 - items.length })),
    listForgottenMemories: vi.fn(async () => [{ ...base, id: "stone", node_id: base.id }]),
    addMemoryItem: vi.fn(async () => ({})),
    updateMemoryItem: vi.fn(async (_cid: string, id: string, data: Partial<MemoryItem>) => {
      items = items.map(item => item.id === id ? { ...item, ...data } : item);
    }),
    forgetMemoryItem: vi.fn(async () => {
      items = [second];
      return { forgotten_id: "stone" };
    }),
    restoreForgottenMemory: vi.fn(async () => { items = [base, second]; }),
  };
  store.setState({ client: api as unknown as MemCanvasApiClient, activePage: "bots" });
  store.getState().openProjectMemoryList("a");
  render(<ProjectMemoryListView canvasId="c" zh />);
  return api;
}
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  store.setState(store.getInitialState(), true);
});

it("adds a categorized memory only on committed Enter", async () => {
  const api = setup();
  await screen.findByText("启动限制");
  const field = screen.getByLabelText("添加项目记忆");
  fireEvent.change(field, { target: { value: "  使用本地索引 " } });
  fireEvent.change(screen.getByLabelText("记忆分类"), { target: { value: "convention" } });
  fireEvent.keyDown(field, { key: "Enter", isComposing: true });
  fireEvent.keyDown(field, { key: "Enter", keyCode: 229 });
  expect(api.addMemoryItem).not.toHaveBeenCalled();
  fireEvent.keyDown(field, { key: "Enter" });
  expect(api.addMemoryItem).toHaveBeenCalledWith("c", { category: "convention", content: "使用本地索引" });
  await waitFor(() => expect(field).toHaveValue(""));
});

it("intersects category, drift and file search, refreshes and focuses the graph", async () => {
  const api = setup();
  expect((await screen.findByText("启动限制")).closest("article")).toHaveAttribute("data-highlight", "true");
  expect(screen.getByText("代码漂移 · boot.py")).toBeVisible();
  fireEvent.click(button("架构/模块"));
  expect(screen.queryByText("启动限制")).toBeNull();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "boot.py" } });
  expect(screen.getByText("没有匹配的记忆")).toBeVisible();
  fireEvent.click(button("全部"));
  expect(screen.queryByText("处理队列")).toBeNull();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "" } });
  fireEvent.click(button("代码漂移 1"));
  expect(screen.queryByText("处理队列")).toBeNull();
  fireEvent.click(button("刷新代码漂移"));
  await waitFor(() => expect(api.listMemoryItems).toHaveBeenCalledTimes(2));
  const focus = vi.spyOn(useCanvasStore.getState(), "focusCanvasNode").mockImplementation(() => {});
  fireEvent.click(button("图谱查看"));
  expect(store.getState().memoryViewMode).toBe("graph");
  expect(focus).toHaveBeenCalledWith("a", "c");
});

it("cancels inline edits and saves with Enter", async () => {
  const api = setup();
  await screen.findByText("启动限制");
  fireEvent.click(screen.getAllByText("编辑")[0]);
  fireEvent.keyDown(screen.getByLabelText("内容"), { key: "Escape" });
  expect(screen.queryByLabelText("内容")).toBeNull();
  fireEvent.click(screen.getAllByText("编辑")[0]);
  const field = screen.getByLabelText("内容");
  fireEvent.change(field, { target: { value: "启动不得联网" } });
  fireEvent.keyDown(field, { key: "Enter", isComposing: true });
  expect(api.updateMemoryItem).not.toHaveBeenCalled();
  fireEvent.keyDown(field, { key: "Enter" });
  expect(await screen.findByText("启动不得联网", { selector: "p" })).toBeVisible();
  expect(api.updateMemoryItem).toHaveBeenCalledWith("c", "a", expect.objectContaining({ content: "启动不得联网" }));
});

it("forgets in one click and restores from the collapsed block list", async () => {
  const api = setup();
  await screen.findByText("启动限制");
  fireEvent.click(screen.getAllByText("忘记")[0]);
  const expand = await screen.findByText("已忘记 1 条（已屏蔽自动回写）");
  expect(screen.queryByText("启动限制")).toBeNull();
  expect(api.forgetMemoryItem).toHaveBeenCalledWith("c", "a", "r");
  fireEvent.click(expand);
  fireEvent.click(await screen.findByText("恢复"));
  await waitFor(() => expect(screen.queryByText("恢复")).toBeNull());
  expect(api.restoreForgottenMemory).toHaveBeenCalledWith("c", "stone");
  expect(screen.getByText("启动限制")).toBeVisible();
});
