import { Profiler } from "react";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MemCanvasApiClient } from "../../api/client";
import type { AgentStreamEvent } from "../../api/types";
import { useAgentThreadsStore as threads } from "../../stores/useAgentThreadsStore";
import { useStreamingTextStore as hot } from "../../stores/useStreamingTextStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useStageRuns } from "../../stores/threadSelectors";
import { incrementalLines } from "../inspector/codeHighlight";
import { MarkdownView } from "../inspector/MarkdownView";
import { splitMarkdownStreamBlocks } from "../inspector/markdownBlocks";
import { StreamingMarkdown } from "./StreamingMarkdown";
import { TurnWorkingStatus } from "./TurnWorkingStatus";
import { ReasoningRow } from "./ReasoningRow";
import { ToolRunRow } from "./ToolRunRow";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
  threads.getState().reset();
});

it("isolates 20 B deltas from the completed A message and its same-session parent", async () => {
  const client = new MemCanvasApiClient({ baseUrl: "http://localhost", token: "", mode: "tauri" });
  useWorkspaceStore.setState({ client });
  vi.spyOn(client, "listSessions").mockResolvedValue([]);
  vi.spyOn(client, "launchRun").mockImplementation(async (_, __, body) => ({
    run_id: body.prompt, session_id: "s", status: "running",
  }));
  let emit!: (e: AgentStreamEvent) => void;
  let finish!: () => void;
  const stream = vi.spyOn(client, "streamRunEvents").mockImplementation((_, __, receive) =>
    new Promise(resolve => { emit = receive; finish = resolve; }));
  const send = (prompt: string) => threads.getState().launch("c", "coding", { prompt, session_id: "s" });
  const event = (run_id: string, seq: number, event_type: AgentStreamEvent["event_type"], payload = {}) =>
    emit({ run_id, seq, event_type, payload, timestamp: "2026-01-01", step: 1 });
  const first = send("A");
  await vi.waitFor(() => expect(stream).toHaveBeenCalledTimes(1));
  event("A", 1, "run.completed", { result: { final_answer: "Finished" } });
  finish();
  await first;
  const second = send("B");
  await vi.waitFor(() => expect(stream).toHaveBeenCalledTimes(2));
  const parent = vi.fn(), sibling = vi.fn();
  function Transcript() {
    const runs = useStageRuns("s");
    parent();
    return runs.map(run => <Profiler key={run.id} id={run.id} onRender={run.id === "A" ? sibling : () => {}}>
      <StreamingMarkdown id={run.id} canvasId="c" latest={run.id === "B"} zh
        text={run.result?.final_answer ?? run.streamingText} streaming={run.status === "running"} />
    </Profiler>);
  }
  render(<Transcript />);
  expect(screen.getByText("Finished")).toBeVisible();
  parent.mockClear();
  sibling.mockClear();
  const before = threads.getState().runsById;
  act(() => event("B", 1, "coding.phase", { phase: "connecting" }));
  for (let i = 2; i <= 21; i++) act(() => event("B", i, "llm.delta", { content: "b" }));
  expect(threads.getState().runsById).toBe(before);
  expect(hot.getState().textByRun.B).toBe("b".repeat(20));
  expect(hot.getState().phaseByRun.B).toBeUndefined();
  expect(await screen.findByText("b".repeat(20))).toBeVisible();
  expect(parent).not.toHaveBeenCalled();
  expect(sibling).not.toHaveBeenCalled();
  act(() => event("B", 22, "coding.context_usage", { context_tokens: 42, context_window: 99 }));
  act(() => event("B", 22, "llm.delta", { content: "duplicate" }));
  expect(threads.getState().runsById.B.lastSeq).toBe(22);
  await act(async () => {
    event("B", 23, "run.completed", { result: { final_answer: "Final" } });
    finish();
    await second;
  });
  expect(screen.getByText("Final")).toBeVisible();
  expect(threads.getState().runsById.B.streamingText).toBe("b".repeat(20));
  expect(hot.getState().textByRun).toEqual({});
});

it("preserves loose lists, quotes, tables, paragraphs and fenced blank lines", () => {
  const blocks = ["intro\ncontinued", "- a\n\n  more\n\n- b", "> a\n>\n> b",
    "|a|b|\n|---|---|\n|1|2|", "~~~~js\nfoo\n\n~~~\n~~~~", "```py\nx\n\ny"];
  expect(splitMarkdownStreamBlocks(blocks.join("\n\n"))).toEqual(blocks);
});

it("keeps selection, code DOM and wrap through appends and completion, with lazy offline tokens", async () => {
  const content = "Select `one + two`\n\n```ts\nconst x = 1";
  const { container, rerender } = render(<MarkdownView streaming content={content} />);
  const wrap = screen.getByRole("button", { name: /折行|Wrap/ });
  const pre = container.querySelector("pre")!;
  fireEvent.click(wrap);
  const inline = screen.getByText("one + two");
  fireEvent.doubleClick(inline);
  expect(window.getSelection()?.toString()).toBe("one + two");
  const more = content + ";\nconst y = 2;\n```\n\nDone";
  rerender(<MarkdownView streaming content={more} />);
  await screen.findByText("Done");
  await waitFor(() => expect(pre.querySelector('[style*="--shiki-token-keyword"]')).toHaveTextContent("const"));
  const firstLine = pre.querySelector(".mc-code-line");
  rerender(<MarkdownView streaming={false} content={more} nodes={[]} />);
  expect(container.querySelector("pre")).toBe(pre);
  expect(pre.querySelector(".mc-code-line")).toBe(firstLine);
  expect(wrap).toHaveAttribute("aria-pressed", "true");
  expect(pre.style.whiteSpace).toBe("pre-wrap");
  expect(window.getSelection()?.toString()).toBe("one + two");
});

it("reuses tokenized lines and resumes with the previous grammar state", () => {
  const tokenize = vi.fn((line: string, previous = "") => ({ tokens: [{ content: line }], state: previous + line }));
  const highlight = incrementalLines<string>(tokenize);
  const first = highlight("a\nb");
  expect(highlight("a\nbc\nd")[0]).toBe(first[0]);
  expect(tokenize.mock.calls).toEqual([["a", undefined], ["b", "a"], ["bc", "a"], ["d", "abc"]]);
});

it("ticks three live DOM timers using one interval and zero React commits", () => {
  vi.useFakeTimers();
  const start = Date.now();
  const rendered = vi.fn();
  const { container, unmount } = render(<Profiler id="status" onRender={rendered}>
    <TurnWorkingStatus zh running runId="a" startedAt={new Date(start).toISOString()} />
    <ReasoningRow zh runId="b" text="thinking" started={start} />
    <ToolRunRow zh runId="c" calls={[]} elapsed={0} status="running" started={start} />
  </Profiler>);
  rendered.mockClear();
  expect(vi.getTimerCount()).toBe(1);
  act(() => vi.advanceTimersByTime(3000));
  expect(container.textContent?.match(/3s/g)).toHaveLength(3);
  expect(rendered).not.toHaveBeenCalled();
  unmount();
  expect(vi.getTimerCount()).toBe(0);
});

it("pauses a live indicator offscreen and releases the observer", () => {
  let notify!: IntersectionObserverCallback;
  const disconnect = vi.fn();
  vi.stubGlobal("IntersectionObserver", class {
    constructor(callback: IntersectionObserverCallback) { notify = callback; }
    observe() {}
    unobserve() {}
    disconnect = disconnect;
  });
  hot.getState().setPhase("a", "resuming_thread");
  const { unmount } = render(<TurnWorkingStatus zh running runId="a" />);
  const target = screen.getByRole("status");
  expect(target).toHaveTextContent("恢复线程…");
  for (const isIntersecting of [false, true]) {
    notify([{ target, isIntersecting } as unknown as IntersectionObserverEntry], {} as IntersectionObserver);
    expect(target).toHaveAttribute("data-offscreen", String(!isIntersecting));
  }
  unmount();
  expect(disconnect).toHaveBeenCalledOnce();
});

it("loads every curated grammar locally and falls back for unknown fences", async () => {
  const { loadHighlight } = await import("../inspector/codeHighlight");
  for (const language of "ts tsx js jsx py json bash sh css html sql rust yaml toml md diff go".split(" ")) {
    const highlight = await loadHighlight(language);
    expect(highlight?.("value")[0].map(token => token.content).join(""), language).toBe("value");
  }
  expect(await loadHighlight("unknown")).toBeUndefined();
  expect(await loadHighlight("mermaid")).toBeUndefined();
  const { container } = render(<MarkdownView content={"```mermaid\ngraph LR\nA-->B\n```"} />);
  fireEvent.click(screen.getByRole("button", { name: /图表源码|Diagram source/ }));
  expect(container.querySelector("pre")).not.toBeVisible();
});
