import { createRef } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../../api/client";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { TurnStatusLine } from "./TurnStatusLine";
import { EventRow } from "./EventRow";
import { CalmCard } from "./CalmCard";
import { MessageRail } from "./MessageRail";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
});

it("times live work, collapses on completion and remembers each run across remounts", () => {
  vi.useFakeTimers();
  const startedAt = "2026-01-01T00:00:00Z";
  vi.setSystemTime(new Date(startedAt));
  const done = (
    <TurnStatusLine
      zh
      runId="first"
      running={false}
      startedAt={startedAt}
      finishedAt="2026-01-01T00:00:18Z"
    />
  );
  const { rerender, unmount } = render(<TurnStatusLine zh runId="first" running startedAt={startedAt} />);
  act(() => vi.advanceTimersByTime(3000));
  expect(screen.getByRole("status")).toHaveTextContent("正在处理 · 3 秒");
  rerender(done);
  const button = screen.getByRole("button", { name: "已工作 18 秒" });
  expect(button).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(button);
  expect(screen.getByText("暂无步骤记录")).toBeVisible();
  unmount();
  render(
    <>
      {done}
      <TurnStatusLine zh runId="second" running={false} />
    </>,
  );
  expect(screen.getByText("暂无步骤记录")).toBeVisible();
  expect(screen.getByRole("button", { name: "工作记录" })).toHaveAttribute("aria-expanded", "false");
});

it("reads persisted spans only on demand and previews before showing the full history", async () => {
  const getAgentRun = vi.fn().mockResolvedValue({
    run: { id: "r" },
    spans: Array.from({ length: 6 }, (_, i) => ({
      name: "file-" + i,
      duration_ms: 14.2,
      status: "ok",
    })),
  });
  useWorkspaceStore.setState({ client: { getAgentRun } as unknown as MemCanvasApiClient });
  render(<TurnStatusLine runId="r" running={false} zh />);
  expect(getAgentRun).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button"));
  expect(await screen.findByText(/file-5 · 14 ms/)).toHaveClass("chat-preview");
  expect(getAgentRun).toHaveBeenCalledWith("r");
  fireEvent.click(screen.getByText("显示更多"));
  expect(screen.getByText(/file-5/)).not.toHaveClass("chat-preview");
  fireEvent.click(screen.getByText("工作记录"));
  expect(screen.queryByText(/file-5/)).toBeNull();
});

it("keeps static events quiet and lets users reveal event details", () => {
  render(
    <>
      <EventRow summary="等待" />
      <EventRow summary="已交付">结果</EventRow>
    </>,
  );
  const button = screen.getByRole("button");
  expect(button).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(button);
  expect(screen.getByText("结果")).toBeVisible();
  fireEvent.click(button);
  expect(screen.queryByText("结果")).toBeNull();
});

it("renders one primary decision and independent secondary actions", () => {
  const confirm = vi.fn(),
    cancel = vi.fn();
  const { container } = render(
    <CalmCard
      primary={{ label: "确认", onClick: confirm }}
      secondary={[
        { label: "取消", onClick: cancel },
        { label: "修改", onClick: cancel, disabled: true },
      ]}
    >
      允许操作？
    </CalmCard>,
  );
  expect(container.querySelectorAll(".chat-primary")).toHaveLength(1);
  fireEvent.click(screen.getByText("确认"));
  fireEvent.click(screen.getByText("取消"));
  fireEvent.click(screen.getByText("修改"));
  expect(confirm).toHaveBeenCalledOnce();
  expect(cancel).toHaveBeenCalledOnce();
});

it("only navigates multiple questions, scoped to the current pane without changing the draft", () => {
  const viewport = createRef<HTMLDivElement>();
  const messages = [
    { id: "a", text: "one" },
    { id: "b", text: "two" },
  ];
  const ui = (count: number) => (
    <>
      <div ref={viewport}>
        <p data-message="b">target</p>
      </div>
      <MessageRail zh viewport={viewport} messages={messages.slice(0, count)} />
      <textarea defaultValue="draft" />
    </>
  );
  const { rerender } = render(ui(1));
  expect(screen.queryByRole("navigation")).toBeNull();
  rerender(ui(2));
  const target = screen.getByText("target");
  target.scrollIntoView = vi.fn();
  expect(screen.getAllByRole("button")).toHaveLength(2);
  fireEvent.click(screen.getByRole("button", { name: "2 · two" }));
  expect(target.scrollIntoView).toHaveBeenCalledWith({ block: "start", behavior: "smooth" });
  expect(screen.getByRole("textbox")).toHaveValue("draft");
});

it("uses the wall time of overlapping spans when run timestamps are absent", async () => {
  const getAgentRun = vi.fn().mockResolvedValue({
    run: { id: "overlap" },
    spans: [
      { name: "step", started_at: "2026-01-01T00:00:00Z", duration_ms: 5000, status: "ok" },
      { name: "tool", started_at: "2026-01-01T00:00:01Z", duration_ms: 3000, status: "ok" },
    ],
  });
  useWorkspaceStore.setState({ client: { getAgentRun } as unknown as MemCanvasApiClient });
  render(<TurnStatusLine runId="overlap" running={false} zh />);
  fireEvent.click(screen.getByText("工作记录"));
  expect(await screen.findByText("已工作 5 秒")).toBeVisible();
  expect(screen.queryByText("显示更多")).toBeNull();
});
