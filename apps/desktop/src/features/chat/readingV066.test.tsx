import { Profiler, createRef } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { TimelineViewport } from "../bots/TimelineViewport";
import { MessageRail } from "./MessageRail";
import { anchoredEndSpace } from "./useTimelineScroll";
import { UserBubble } from "./Message";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const reading = new Map();
const view = (key?: string) => <TimelineViewport visible count={2} botId="bot" messages={[]}
  reading={reading} zh snapKey={key}>
  <p>needle one</p>
  <details><summary>more</summary><div>needle two</div></details>
  <UserBubble text="long text" zh />
</TimelineViewport>;

it("anchors new turns, releases filled space, detaches above 40px and debounces Jump for 150ms", () => {
  vi.useFakeTimers();
  expect(anchoredEndSpace(500, 600)).toBe(0);
  const { container, rerender } = render(view());
  const pane = container.querySelector<HTMLElement>(".desk-scroll")!;
  Object.defineProperties(pane, { clientHeight: { value: 500 }, scrollHeight: { value: 900 } });
  vi.spyOn(pane.firstElementChild!, "getBoundingClientRect").mockReturnValue(new DOMRect(0,0,300,750));
  vi.spyOn(pane.querySelector("[data-turn-user]")!, "getBoundingClientRect").mockReturnValue(new DOMRect(0,600,300,50));
  rerender(view("sent"));
  expect(pane.lastElementChild).toHaveStyle({ height: "334px" });
  const scroll = (distance: number) => {
    pane.scrollTop = 400 - distance;
    fireEvent.scroll(pane);
  };
  scroll(41);
  act(() => vi.advanceTimersByTime(149));
  expect(screen.queryByText("回到底部")).toBeNull();
  scroll(40);
  act(() => vi.advanceTimersByTime(200));
  expect(screen.queryByText("回到底部")).toBeNull();
  scroll(41);
  act(() => vi.advanceTimersByTime(150));
  expect(screen.getByText("回到底部")).toBeVisible();
  scroll(40);
  expect(screen.queryByText("回到底部")).toBeNull();
});

it("observes the transcript and updates ticks directly without React commits", () => {
  let dispatch!: IntersectionObserverCallback;
  let root: Element | Document | null | undefined;
  const renderCount = vi.fn();
  const viewport = createRef<HTMLDivElement>();
  const disconnect = vi.fn();
  vi.stubGlobal("IntersectionObserver", class {
    constructor(cb: IntersectionObserverCallback, opts: IntersectionObserverInit) { dispatch = cb; root = opts.root; }
    observe() {}
    disconnect = disconnect;
  });
  const { unmount } = render(<><div ref={viewport}><p data-message="a">user</p></div>
    <Profiler id="rail" onRender={renderCount}>
      <MessageRail viewport={viewport} zh messages={[{id:"a",text:"one"},{id:"b",text:"two"}]} />
    </Profiler></>);
  expect(root).toBe(viewport.current);
  renderCount.mockClear();
  for (const visible of [true, false]) {
    act(() => dispatch([{ target: screen.getByText("user"), isIntersecting: visible } as unknown as IntersectionObserverEntry],
      {} as IntersectionObserver));
    expect(screen.getAllByRole("button")[0].dataset.inView).toBe(String(visible));
  }
  expect(renderCount).not.toHaveBeenCalled();
  unmount();
  expect(disconnect).toHaveBeenCalledOnce();
});

it("scopes Find, registers native ranges, unfolds details and clears on Escape without wrappers", () => {
  const highlights = new Map<string, Set<Range>>();
  vi.stubGlobal("CSS", { ...globalThis.CSS, highlights });
  vi.stubGlobal("Highlight", Set);
  const { container } = render(<>{view()}<input aria-label="Settings"/></>);
  fireEvent.keyDown(screen.getByLabelText("Settings"), { key: "f", ctrlKey: true });
  expect(screen.queryByRole("search")).toBeNull();
  const pane = container.querySelector(".desk-scroll")!;
  const original = screen.getByText("needle two").firstChild;
  fireEvent.keyDown(pane, { key: "f", metaKey: true });
  const input = screen.getByLabelText("在对话中查找");
  fireEvent.change(input, {target:{value:"needle"}});
  expect(highlights.get("thread-find")?.size).toBe(2);
  expect(screen.getByText("1 / 2")).toBeVisible();
  fireEvent.keyDown(input, { key: "Enter" });
  expect(container.querySelector("details")?.open).toBe(true);
  expect([...highlights.get("thread-find-current")!][0].startContainer).toBe(original);
  expect(screen.getByText("needle two").firstChild).toBe(original);
  fireEvent.keyDown(input, { key: "Enter", shiftKey:true });
  expect(screen.getByText("1 / 2")).toBeVisible();
  fireEvent.keyDown(input, {key:"Escape"});
  expect(highlights.size).toBe(0);
});

it("folds at 352px, opens via beforematch, and retains search without highlights", () => {
  vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(352);
  const { container } = render(view());
  const fold = screen.getByText("long text");
  expect(fold.dataset.folded).toBe("true");
  fireEvent.click(screen.getByText("展开全部"));
  fireEvent.click(screen.getByText("收起"));
  fireEvent.keyDown(container.querySelector(".desk-scroll")!, {key:"f", ctrlKey:true});
  fireEvent.change(screen.getByLabelText("在对话中查找"), {target:{value:"long text"}});
  expect(fold.dataset.folded).toBe("false");
  expect(screen.getByText("1 / 1")).toBeVisible();
});
