import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../../api/client";
import type { AutoMemoryUpdate, BotView, WorkbenchBot } from "../../api/types";
import { useWorkspaceStore as store } from "../../stores/useWorkspaceStore";
import { Timeline } from "../bots/Timeline";
import { MemoryUpdatedRow } from "./MemoryUpdatedRow";

const toast = vi.hoisted(() => vi.fn());
vi.mock("sonner", () => ({ toast }));
const update: AutoMemoryUpdate = {
  title: "启动策略", content: "延迟加载 PDF 解析器", action: "added",
  category: "decision", forgotten: false, node_id: "n", kind: "decision",
};
const button = (name: string) => screen.getByRole("button", { name });
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  store.setState(store.getInitialState(), true);
});

it("stays silent for empty turns and strikes forgotten memories with undo", async () => {
  const forgetMemoryItem = vi.fn().mockResolvedValue({ forgotten_id: "t" });
  const restoreForgottenMemory = vi.fn().mockResolvedValue({});
  store.setState({ client: { forgetMemoryItem, restoreForgottenMemory } as unknown as MemCanvasApiClient });
  const props = { zh: true, runId: "r", canvasId: "c" };
  const row = render(<MemoryUpdatedRow {...props} updates={[]} />);
  expect(row.container).toBeEmptyDOMElement();
  row.rerender(<MemoryUpdatedRow {...props} updates={[update]} />);
  expect(screen.queryByText(update.content)).toBeNull();
  fireEvent.click(button("已自动记住 1 条项目记忆"));
  expect(screen.getByText(update.content)).toBeVisible();
  fireEvent.click(button("忘记"));
  expect(button("已忘记本轮自动记忆")).toBeVisible();
  expect(screen.getByText(update.title)).toHaveClass("line-through");
  expect(forgetMemoryItem).toHaveBeenCalledWith("c", "n", "r");
  await waitFor(() => expect(toast).toHaveBeenCalledOnce());
  const { action } = toast.mock.calls[0][1];
  expect(action.label).toBe("撤销");
  await act(() => action.onClick());
  expect(restoreForgottenMemory).toHaveBeenCalledWith("c", "t");
  expect(button("忘记")).toBeVisible();
  fireEvent.click(button("查看项目记忆"));
  expect(store.getState()).toMatchObject({ deskTool: "canvas", memoryViewMode: "list", memoryHighlight: "n" });
});

it("renders the persisted update on Timeline without manual adoption", () => {
  const bot: WorkbenchBot = {
    canvas_id: "c", home_session_id: "s", id: "b", name: "Bot", role: "", coordinator: 1, archived: 0,
  };
  const view: BotView = {
    workspace_id: "w", bot_id: "b", canvas_id: "c", bots: [bot], writable: true, tasks: [],
    watermark: 1, before: null, timeline: [{
      id: "r", session_id: "s", cursor: 1, created_at: new Date().toISOString(),
      prompt: "继续", status: "completed", summary: "完成",
      memory_updates: [{ ...update, action: "updated" }],
    }],
  };
  render(<Timeline bot={bot} view={view} reading={new Map()} tasks={[]} zh inbox={[]} visible
    openSession={vi.fn()} peek={vi.fn()} more={vi.fn()} onTask={vi.fn()} onEdit={vi.fn()} newPlan={vi.fn()} />);
  expect(screen.queryByText("采纳为项目记忆")).toBeNull();
  expect(button("已自动更新 1 条项目记忆")).toHaveAttribute("aria-expanded", "false");
});
