import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../../api/client";
import type { BotSuggestion, WorkbenchBot } from "../../api/types";
import { useAgentThreadsStore as threads } from "../../stores/useAgentThreadsStore";
import { useWorkspaceStore as store } from "../../stores/useWorkspaceStore";
import { Patrol, PatrolButton, SuggestionsCard, usePatrol } from "./SuggestionsCard";

const bot: WorkbenchBot = {
  id: "b", canvas_id: "c", name: "Scout", home_session_id: "s", archived: 0, coordinator: 1, role: "",
};
const item: BotSuggestion = {
  id: "a", canvas_id: "c", bot_id: "b", title: "复核引用", why: "boot.ts 已变化", ask: "旧提示",
  status: "open", source_kind: "code_drift", target_ref: "n", dedupe_key: "code_drift:n",
  created_at: "", updated_at: "",
};

afterEach(() => {
  cleanup();
  store.setState(store.getInitialState(), true);
  threads.setState(threads.getInitialState(), true);
});

function setup(rows: BotSuggestion[], toggle = false) {
  const goHome = vi.fn();
  const actOnBotSuggestion = vi.fn().mockResolvedValue({ ask: "请核对 boot.ts" });
  const runBotLookAround = vi.fn().mockResolvedValue({ suggestions: [], quiet: true });
  const listBotSuggestions = vi.fn().mockResolvedValue({ suggestions: rows, running: false });
  store.setState({ client: { actOnBotSuggestion, runBotLookAround, listBotSuggestions } as unknown as MemCanvasApiClient });
  function Panel() {
    const value = usePatrol(bot, true, true, goHome);
    return <Patrol.Provider value={value}>
      {toggle && <PatrolButton zh />}
      <SuggestionsCard zh />
      <SuggestionsCard zh welcome />
    </Patrol.Provider>;
  }
  return { ...render(<Panel />), actOnBotSuggestion, runBotLookAround, listBotSuggestions, goHome };
}

it("reserves no space for empty or closed suggestions", async () => {
  const { container, listBotSuggestions } = setup([{ ...item, status: "started" }]);
  await waitFor(() => expect(listBotSuggestions).toHaveBeenCalledWith("c", "b"));
  expect(container).toBeEmptyDOMElement();
});

it("shows at most three cards in one place and starts a reviewable home draft", async () => {
  const { goHome, actOnBotSuggestion } = setup(["a", "b", "c", "d"].map(id => ({ ...item, id })));
  expect(await screen.findAllByText("代码漂移")).toHaveLength(3);
  expect(screen.getAllByText(item.why)).toHaveLength(3);
  fireEvent.click(screen.getAllByText("开始处理")[0]);
  await waitFor(() => expect(threads.getState().draftsBySession.s).toBe("请核对 boot.ts"));
  expect(goHome).toHaveBeenCalledOnce();
  expect(actOnBotSuggestion).toHaveBeenCalledWith("c", "b", "a", "start");
});

it("preserves unsent text and removes the started suggestion", async () => {
  const { container } = setup([item]);
  threads.getState().setDraft("s", "已有草稿");
  fireEvent.click(await screen.findByText("开始处理"));
  await waitFor(() => expect(container).toBeEmptyDOMElement());
  expect(threads.getState().draftsBySession.s).toBe("已有草稿\n\n请核对 boot.ts");
});

it("dismisses without touching the composer or switching tabs", async () => {
  const { container, actOnBotSuggestion, goHome } = setup([item]);
  fireEvent.click(await screen.findByText("忽略"));
  await waitFor(() => expect(container).toBeEmptyDOMElement());
  expect(actOnBotSuggestion).toHaveBeenCalledWith("c", "b", "a", "dismiss");
  expect(goHome).not.toHaveBeenCalled();
  expect(threads.getState().draftsBySession.s).toBeUndefined();
});

it("acknowledges a quiet patrol only inside its trigger", async () => {
  const { runBotLookAround } = setup([], true);
  fireEvent.click(screen.getByLabelText("巡检"));
  await screen.findByLabelText("暂无新建议");
  expect(runBotLookAround).toHaveBeenCalledWith("c", "b", "quick");
  expect(screen.queryByRole("region")).toBeNull();
});
