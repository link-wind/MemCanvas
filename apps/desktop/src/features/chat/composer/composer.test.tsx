import type { Editor } from "@tiptap/react";
import { useState } from "react";
import { BotDefaultsFields, type BotDefaults } from "../../bots/BotDefaultsFields";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { baseSession, catalogEntries, setupWorkspace } from "./composerFixtures";
import type { AgentModelCatalogEntry } from "../../../api/types";
import { useAgentThreadsStore } from "../../../stores/useAgentThreadsStore";
import { useCanvasStore } from "../../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { ThreadComposer } from "../../agents/ThreadComposer";
import { ComposerCommands } from "./ComposerAutocompleteMenu";
import { sendState } from "./sendState";
import { useCatalogStore } from "./useCatalogCache";
import { useComposerMediaStore } from "./useComposerMediaStore";

function getEditor(el: HTMLElement) {
  return (el as HTMLElement & { editor: Editor }).editor;
}
function fill(el: HTMLElement, text: string) {
  act(() => { getEditor(el).chain().selectAll().insertContent({ type: "text", text }).run(); });
}

const resizeCallbacks = new Set<ResizeObserverCallback>();
class MockResizeObserver {
  private readonly cb: ResizeObserverCallback;
  constructor(cb: ResizeObserverCallback) {
    this.cb = cb;
    resizeCallbacks.add(cb);
  }
  observe() { resizeCallbacks.add(this.cb); }
  unobserve() {}
  disconnect() {
    resizeCallbacks.delete(this.cb);
  }
}

function triggerWidth(width: number) {
  act(() => {
    for (const cb of resizeCallbacks) {
      cb(
        [{ contentRect: { width, height: 40 } as DOMRectReadOnly } as ResizeObserverEntry],
        {} as ResizeObserver,
      );
    }
  });
}

afterEach(() => {
  cleanup();
  localStorage.clear();
  resizeCallbacks.clear();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  useCatalogStore.getState().reset();
  useComposerMediaStore.getState().resetAll();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
  useAgentThreadsStore.setState(useAgentThreadsStore.getInitialState(), true);
  useCanvasStore.setState(useCanvasStore.getInitialState(), true);
});

describe("T3-aligned Orca bottom composer", () => {
  it("supports unified cross-CLI model search, effort slider, and focus return", async () => {
    const client = setupWorkspace();
    render(<ThreadComposer session={baseSession} compact />);
    const textbox = screen.getByRole("textbox", { name: "任务描述" });

    // The unified trigger shows the resolved effort once the catalog loads.
    const effortBtn = await screen.findByRole("button", { name: /^选择模型.*思考深度/ });
    expect(effortBtn).toHaveTextContent("中");
    fireEvent.click(effortBtn);
    fireEvent.keyDown(screen.getByRole("slider"), { key: "ArrowRight" });
    await waitFor(() =>
      expect(client.updateSession).toHaveBeenCalledWith(
        baseSession.id,
        expect.objectContaining({ executor: "codex", model: "gpt-5.4", reasoning_effort: "high" }),
      ),
    );
    fireEvent.keyDown(screen.getByRole("slider"), { key: "Escape" });
    expect(document.activeElement).toBe(textbox);

    // Model popover opens inline (no dialog), refreshes catalog, and searches across CLIs in 1 click.
    fireEvent.click(screen.getByRole("button", { name: /^选择模型，Codex/ }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(await screen.findByRole("button", { name: "GPT-5.4" })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "刷新目录" }));
    await waitFor(() => expect(client.refreshCodingCatalog).toHaveBeenCalledWith("codex"));

    // A matching Claude model never hides the custom Codex action.
    fireEvent.change(screen.getByRole("textbox", { name: "搜索模型" }), { target: { value: "sonnet" } });
    expect(screen.queryByRole("button", { name: "GPT-5.4" })).toBeNull();
    expect(screen.getByText("使用自定义模型 “sonnet”")).toBeVisible();
    expect(screen.getByRole("button", { name: "Claude Sonnet" })).toBeVisible();
    expect(screen.getByLabelText("搜索模型").closest(".chat-box")).toBeNull();
    const claude = screen.getByRole("button", { name: "Claude Code" });
    expect(claude).toHaveAttribute("data-dim", "false");
    act(() => useWorkspaceStore.setState({ lastUsedEfforts: { claude: "high" } }));
    fireEvent.click(claude);
    expect(client.updateSession).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("使用自定义模型 “sonnet”")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Claude Sonnet" }));
    await waitFor(() =>
      expect(client.updateSession).toHaveBeenCalledWith(
        baseSession.id,
        expect.objectContaining({ executor: "claude", model: "sonnet", reasoning_effort: "high" }),
      ),
    );
    await waitFor(() => expect(effortBtn).toHaveAttribute("aria-expanded", "false"));
    expect(screen.queryByRole("slider")).toBeNull();
    expect(document.activeElement).toBe(textbox);
  });

  it("renders clean memory node pills inline instead of raw @HEAD tokens, and supports /clear & /plan", async () => {
    setupWorkspace();
    const runPlan = vi.fn();
    const launch = vi.fn().mockResolvedValue(undefined);
    useAgentThreadsStore.setState({ launch });
    render(
      <ComposerCommands.Provider value={[{ name: "plan", label: "新建目标分工", run: runPlan }]}>
        <ThreadComposer session={baseSession} compact />
      </ComposerCommands.Provider>,
    );
    const textbox = screen.getByRole("textbox", { name: "任务描述" });

    // Select memory node via @ -> clean pill rendered, textbox stays free of raw @HEAD markup!
    fill(textbox, "请检查 @");
    const listbox = await screen.findByRole("listbox", { name: "补全建议" });
    expect(listbox).toBeVisible();
    expect(await screen.findByRole("option", { name: "认证约束" })).toBeVisible();
    expect(await screen.findByRole("option", { name: "src/app.py" })).toBeVisible();
    expect(screen.queryByRole("option", { name: "已归档旧节点" })).toBeNull();

    fireEvent.keyDown(textbox, { key: "Enter" });
    expect(useAgentThreadsStore.getState().draftsBySession[baseSession.id]).toBe("请检查 ");
    expect(await screen.findByText("认证约束")).toBeVisible();

    // Selecting a repo file inserts clean @src/app.py inline.
    fireEvent.paste(textbox, { clipboardData: { getData: () => "@src" } });
    expect(await screen.findByRole("option", { name: "src/app.py" })).toBeVisible();
    fireEvent.keyDown(textbox, { key: "Enter" });
    expect(useAgentThreadsStore.getState().draftsBySession[baseSession.id]).toBe("请检查 @src/app.py");

    // Sending serializes the structured memory pill into outgoing prompt!
    fireEvent.click(screen.getByRole("button", { name: "运行" }));
    await waitFor(() =>
      expect(launch).toHaveBeenCalledWith(
        baseSession.canvas_id,
        "coding",
        expect.objectContaining({
          prompt: expect.stringContaining("@[认证约束](cvs-1@HEAD:n1)"),
        }),
        undefined,
        expect.any(Function),
      ),
    );

    // /clear consumes the command and arms the next message without dropping attachments.
    fill(textbox, "/cl");
    expect(await screen.findByRole("option", { name: /\/clear/ })).toBeVisible();
    fireEvent.keyDown(textbox, { key: "Enter" });
    expect(useAgentThreadsStore.getState().draftsBySession[baseSession.id]).toBe("");
    expect(screen.getByText("下条消息将开启全新上下文")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "取消" }));
    expect(screen.queryByText("下条消息将开启全新上下文")).toBeNull();

    // /plan executes plan command.
    fill(textbox, "/pl");
    expect(await screen.findByRole("option", { name: /\/plan/ })).toBeVisible();
    fireEvent.keyDown(textbox, { key: "Enter" });
    expect(runPlan).toHaveBeenCalledTimes(1);
  });

  it("handles T3 keyboard workflows: ArrowUp/Down history, Shift+Tab permission cycle, Cmd+Shift shortcuts & env bar", async () => {
    setupWorkspace();
    useComposerMediaStore.getState().pushHistory(baseSession.id, "第一条历史");
    useComposerMediaStore.getState().pushHistory(baseSession.id, "第二条历史");
    render(<ThreadComposer session={baseSession} compact />);
    const textbox = screen.getByRole("textbox", { name: "任务描述" });

    // 22px Git env bar shows branch, dirty count, and 1-click Local/Worktree toggle.
    expect(screen.getByText("feat/composer")).toBeVisible();
    expect(screen.getByText("+1")).toBeVisible();
    const locToggle = screen.getByRole("button", { name: "切换工作区模式" });
    expect(locToggle).toHaveTextContent("本机工作区");
    fireEvent.click(locToggle);
    expect(locToggle).toHaveTextContent("隔离工作树");

    // Shift+Tab cycles permission mode cleanly.
    expect(screen.getByRole("button", { name: "权限" })).toHaveAttribute("aria-description", "只读");
    fireEvent.keyDown(textbox, { key: "Tab", shiftKey: true });
    expect(screen.getByRole("button", { name: "权限" })).toHaveAttribute("aria-description", "询问");
    fireEvent.keyDown(textbox, { key: "Tab", shiftKey: true });
    expect(screen.getByRole("button", { name: "权限" })).toHaveAttribute("aria-description", "自动");

    // ArrowUp / ArrowDown recalls history while preserving unsent draft.
    fill(textbox, "未发送草稿");
    act(() => { getEditor(textbox).commands.setTextSelection(1); });
    fireEvent.keyDown(textbox, { key: "ArrowUp" });
    expect(textbox.textContent).toBe("第二条历史");
    act(() => { getEditor(textbox).commands.setTextSelection(1); });
    fireEvent.keyDown(textbox, { key: "ArrowUp" });
    expect(textbox.textContent).toBe("第一条历史");
    act(() => { getEditor(textbox).commands.setTextSelection(getEditor(textbox).state.doc.content.size - 1); });
    fireEvent.keyDown(textbox, { key: "ArrowDown" });
    expect(textbox.textContent).toBe("第二条历史");
    act(() => { getEditor(textbox).commands.setTextSelection(getEditor(textbox).state.doc.content.size - 1); });
    fireEvent.keyDown(textbox, { key: "ArrowDown" });
    expect(textbox.textContent).toBe("未发送草稿");

    // Cmd/Ctrl+Shift+M opens model popover inline.
    fireEvent.keyDown(textbox, { key: "M", ctrlKey: true, shiftKey: true });
    expect(await screen.findByRole("textbox", { name: "搜索模型" })).toBeVisible();
  });

  it("uploads pasted screenshots, folds >16 KiB text pastes (bypassable via Shift+V), and accepts drag-and-drop", async () => {
    const client = setupWorkspace();
    const launch = vi.fn().mockImplementation(async (_c, _m, _b, _l, onAccepted) => onAccepted?.());
    useAgentThreadsStore.setState({ launch });
    const { container } = render(<ThreadComposer session={baseSession} compact />);
    const textbox = screen.getByRole("textbox", { name: "任务描述" });

    // 1. Paste PNG screenshot -> uploads & renders image pill.
    const png = new File([new Uint8Array([137, 80, 78, 71])], "shot.png", { type: "image/png" });
    fireEvent.paste(textbox, {
      clipboardData: {
        items: [{ kind: "file", getAsFile: () => png }],
        getData: () => "",
      },
    });
    await waitFor(() => expect(client.uploadComposerAttachment).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("shot.png")).toBeVisible();

    // 2. Paste >16 KiB plain text -> auto-collapses into pasted-Nlines.txt attachment chip.
    const bigText = "log line\n".repeat(2500);
    fireEvent.paste(textbox, {
      clipboardData: { items: [], getData: () => bigText },
    });
    await waitFor(() => expect(client.uploadComposerAttachment).toHaveBeenCalledTimes(2));
    expect(await screen.findByText(/Pasted text · 2501 行/)).toBeVisible();

    // 3. Cmd/Ctrl+Shift+V marks next paste raw (does NOT upload!).
    fireEvent.keyDown(textbox, { key: "V", ctrlKey: true, shiftKey: true });
    fireEvent.paste(textbox, {
      clipboardData: { items: [], getData: () => bigText },
    });
    expect(client.uploadComposerAttachment).toHaveBeenCalledTimes(2);

    // 4. Drag-and-drop file onto .chat-box uploads cleanly.
    const box = container.querySelector(".chat-box")!;
    const dropFile = new File(["hello"], "spec.md", { type: "text/markdown" });
    fireEvent.dragEnter(box, { dataTransfer: { types: ["Files"] } });
    expect(screen.getByText("松开以添加图片或文件附件")).toBeVisible();
    fireEvent.drop(box, { dataTransfer: { files: [dropFile] } });
    await waitFor(() => expect(client.uploadComposerAttachment).toHaveBeenCalledTimes(3));
    expect(await screen.findByText("spec.md")).toBeVisible();

    // 5. Remove one attachment chip calls deleteComposerAttachment.
    fireEvent.click(screen.getByRole("button", { name: "移除附件 spec.md" }));
    expect(client.deleteComposerAttachment).toHaveBeenCalledTimes(1);

    // 6. Send turn carries the remaining 2 attachments and clears them after acceptance.
    fireEvent.click(screen.getByRole("button", { name: "运行" }));
    await waitFor(() =>
      expect(launch).toHaveBeenCalledWith(
        baseSession.canvas_id,
        "coding",
        expect.objectContaining({
          attachments: expect.arrayContaining([
            expect.objectContaining({ name: "shot.png", kind: "image" }),
            expect.objectContaining({ kind: "text" }),
          ]),
        }),
        undefined,
        expect.any(Function),
      ),
    );
    expect(useComposerMediaStore.getState().attachmentsBySession[baseSession.id]).toBeUndefined();
  });

  it("collapses lower-priority toolbar items into overflow popover at 320px/390px and hides empty context ring", async () => {
    vi.stubGlobal("ResizeObserver", MockResizeObserver);
    setupWorkspace();
    const { container } = render(<ThreadComposer session={baseSession} compact />);
    await screen.findByRole("button", { name: /^选择模型.*思考深度/ });
    const bar = container.querySelector(".chat-bar")!;

    // Fresh session hides empty context ring (Subtraction #2).
    expect(screen.queryByRole("button", { name: "上下文用量" })).toBeNull();

    let width = 720;
    Object.defineProperty(bar, "clientWidth", { get: () => width });
    for (const el of bar.children) {
      Object.defineProperty(el, "offsetWidth", { get: () => el.matches(".mc-model") ? 240 : 32 });
    }
    triggerWidth(720);
    expect(bar.getAttribute("data-compact")).toBe("false");
    expect(screen.queryByRole("button", { name: "更多选项" })).toBeNull();
    expect(screen.getByRole("button", { name: "引用文件或节点" })).toBeVisible();
    expect(screen.getByRole("button", { name: "权限" })).toBeVisible();
    width = 390;
    triggerWidth(width);
    expect(screen.queryByRole("button", { name: "更多选项" })).toBeNull();
    width = 320;
    triggerWidth(width);
    expect(bar.getAttribute("data-compact")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "更多选项" }));
    expect(screen.getByRole("button", { name: /^选择模型，Codex/ })).toBeVisible();
    expect(screen.getByRole("button", { name: "运行" })).toBeVisible();
    fireEvent.click(screen.getByText("会话运行设置…"));
    fireEvent.click(screen.getByLabelText("返回模型选择"));
    expect(screen.getByLabelText("搜索模型")).toHaveFocus();
  });

  it("opens provider context usage on hover/click without stealing focus, never fakes packet budget, and hides stale model readings", async () => {
    vi.useFakeTimers();
    setupWorkspace();
    const packetOnlyRun = {
      runId: "run-budget-only",
      sessionId: baseSession.id,
      canvasId: baseSession.canvas_id,
      status: "completed",
      streamingText: "",
      toolCalls: [],
      result: {
        coding_summary: {
          coding_agent: "codex",
          resolved_model: "gpt-5.4",
          packet_budget: {
            compiled_context_tokens: 1800,
            context_budget: 8000,
            memory_tokens: 600,
            code_ref_tokens: 700,
            caveat_tokens: 200,
            overhead_tokens: 300,
            context_omitted_refs: 0,
            memory_truncated: false,
            rendered_tokens: 1800,
          },
        },
      },
    } as unknown as ReturnType<typeof useAgentThreadsStore.getState>["runsById"][string];
    useAgentThreadsStore.setState({
      lastRunBySession: { [baseSession.id]: "run-budget-only" },
      runsById: { "run-budget-only": packetOnlyRun },
    });
    render(<ThreadComposer session={baseSession} compact />);
    // Must NEVER display hardcoded packet context_budget as the model's context window!
    expect(screen.queryByRole("button", { name: "上下文用量" })).toBeNull();

    act(() => {
      useAgentThreadsStore.setState({
        lastRunBySession: { [baseSession.id]: "run-done" },
        runsById: {
          "run-done": {
            ...packetOnlyRun,
            runId: "run-done",
            result: {
              coding_summary: {
                coding_agent: "codex",
                resolved_model: "gpt-5.4",
                packet_budget: {
                  ...packetOnlyRun.result!.coding_summary!.packet_budget!,
                  context_tokens: 16227,
                  context_window: 1_048_576,
                },
              },
            },
          } as unknown as ReturnType<typeof useAgentThreadsStore.getState>["runsById"][string],
        },
      });
    });
    const textbox = screen.getByRole("textbox", { name: "任务描述" });
    textbox.focus();
    expect(document.activeElement).toBe(textbox);

    const ring = screen.getByRole("button", { name: "上下文用量" });
    expect(ring).not.toHaveAttribute("data-high");
    fireEvent.mouseEnter(ring);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(160);
    });
    expect(screen.getByText("16.2k / 1M (1.5%)")).toBeVisible();
    expect(screen.getByText("600")).toBeVisible();
    expect(document.activeElement).toBe(textbox);

    fireEvent.mouseLeave(ring);
    act(() => {
      vi.advanceTimersByTime(110);
    });
    expect(screen.queryByText("16.2k / 1M (1.5%)")).toBeNull();

    // Critical red highlight matches Orca's 90% threshold (not 70%).
    act(() => {
      useAgentThreadsStore.setState({
        runsById: {
          "run-done": {
            ...packetOnlyRun,
            runId: "run-done",
            result: {
              coding_summary: {
                coding_agent: "codex",
                resolved_model: "gpt-5.4",
                packet_budget: {
                  ...packetOnlyRun.result!.coding_summary!.packet_budget!,
                  context_tokens: 185_000,
                  context_window: 200_000,
                },
              },
            },
          } as unknown as ReturnType<typeof useAgentThreadsStore.getState>["runsById"][string],
        },
      });
    });
    expect(screen.getByRole("button", { name: "上下文用量" })).toHaveAttribute("data-high", "true");

    // Switching to another model or agent hides the previous model's stale context window.
    act(() => {
      useAgentThreadsStore.setState({
        sessionsById: { [baseSession.id]: { ...baseSession, model: "gpt-5.3-codex" } },
      });
    });
    expect(screen.queryByRole("button", { name: "上下文用量" })).toBeNull();
    act(() => {
      useAgentThreadsStore.setState({
        sessionsById: { [baseSession.id]: { ...baseSession, executor: "claude", model: "opus" } },
      });
    });
    expect(screen.queryByRole("button", { name: "上下文用量" })).toBeNull();
  });

  it("handles busy-state stop guard, removes redundant .mc-status strip, queues, steers, and guards slash commands", async () => {
    const client = setupWorkspace();
    const launch = vi.fn();
    useAgentThreadsStore.setState({ launch });

    const { container } = render(<ThreadComposer session={baseSession} compact />);
    const textbox = screen.getByRole("textbox", { name: "任务描述" });
    fill(textbox, "中文输入");
    fireEvent.compositionStart(textbox);
    fireEvent.keyDown(textbox, { key: "Enter" });
    expect(launch).not.toHaveBeenCalled();
    fireEvent.compositionEnd(textbox);
    // ProseMirror suppresses Safari’s trailing IME Enter for 200ms.
    vi.spyOn(Date, "now").mockReturnValue(Date.now() + 250);

    act(() => {
      useAgentThreadsStore.setState({
        draftsBySession: { [baseSession.id]: "" },
        activeRunBySession: { [baseSession.id]: "run-1" },
        runsById: {
          "run-1": {
            runId: "run-1",
            sessionId: baseSession.id,
            canvasId: baseSession.canvas_id,
            status: "running",
            streamingText: "",
            toolCalls: [],
            codexTurn: {
              turn_id: "turn-1",
              model: "gpt-5.4",
              can_steer: true,
              permission_mode: "ask",
              execution_location: "direct",
              accepted_inputs: [],
            },
          } as unknown as ReturnType<typeof useAgentThreadsStore.getState>["runsById"][string],
        },
      });
    });

    // Subtraction #3: bottom .mc-status bar is completely gone!
    expect(container.querySelector(".mc-status")).toBeNull();

    const outside = document.createElement("button");
    document.body.appendChild(outside);
    outside.focus();
    const stopBtn = screen.getByRole("button", { name: "停止" });
    fireEvent.click(stopBtn, { detail: 2 });
    expect(client.cancelAgentRun).not.toHaveBeenCalled();
    const landed = Date.now();
    vi.mocked(Date.now).mockReturnValue(landed + 499);
    fireEvent.click(stopBtn, { detail: 1 });
    expect(client.cancelAgentRun).not.toHaveBeenCalled();
    vi.mocked(Date.now).mockReturnValue(landed + 500);
    fireEvent.click(stopBtn, { detail: 1 });
    expect(client.cancelAgentRun).toHaveBeenCalledWith("run-1");
    expect(document.activeElement).toBe(outside);
    outside.remove();

    fill(textbox, "下一步跑测试");
    const queueBtn = screen.getByRole("button", { name: "加入队列" });
    expect(queueBtn.getAttribute("data-action")).toBe("queue");
    fireEvent.click(queueBtn, { detail: 1 });
    await waitFor(() =>
      expect(client.enqueueTurn).toHaveBeenCalledWith(
        baseSession.id,
        expect.objectContaining({ prompt: "下一步跑测试" }),
      ),
    );

    await waitFor(() => expect(textbox.textContent).toBe(""));
    // Slash guard: /plan + Ctrl+Enter must NOT steer.
    fill(textbox, "/plan");
    fireEvent.keyDown(textbox, { key: "Enter", ctrlKey: true });
    expect(client.steerTurn).not.toHaveBeenCalled();

    // Holding Cmd/Ctrl previews Steer and Ctrl+Enter dispatches steerTurn.
    fill(textbox, "补充约束：别改公开接口");
    fireEvent.keyDown(window, { key: "Control", ctrlKey: true });
    expect(screen.getByRole("button", { name: "补充指令" }).getAttribute("data-action")).toBe("steer");
    fireEvent.keyDown(textbox, { key: "Enter", ctrlKey: true });
    await waitFor(() =>
      expect(client.steerTurn).toHaveBeenCalledWith(
        "run-1",
        baseSession.id,
        "turn-1",
        "补充约束：别改公开接口",
      ),
    );
  });

  it("computes sendState accurately across all modes", () => {
    expect(
      sendState({ running: false, hasDraft: false, canSteer: false, cmdOrCtrlHeld: false, disabled: true, steerDisabled: true }),
    ).toEqual({ action: "send", disabled: true });
    expect(
      sendState({ running: true, hasDraft: false, canSteer: true, cmdOrCtrlHeld: true, disabled: true, steerDisabled: true }),
    ).toEqual({ action: "stop", disabled: false });
    expect(
      sendState({ running: true, hasDraft: true, canSteer: false, cmdOrCtrlHeld: true, disabled: false, steerDisabled: false }),
    ).toEqual({ action: "queue", disabled: false });
    expect(
      sendState({ running: true, hasDraft: true, canSteer: true, cmdOrCtrlHeld: true, disabled: false, steerDisabled: false }),
    ).toEqual({ action: "steer", disabled: false });
  });
});

describe("Concrete model defaults", () => {
  it("pins the resolved model when changing just the effort", async () => {
    const client = setupWorkspace();
    const session = { ...baseSession, model: "", reasoning_effort: null };
    useAgentThreadsStore.setState({ sessionsById: { [session.id]: session } });
    render(<ThreadComposer session={session} compact />);
    fireEvent.click(await screen.findByRole("button", { name: /^选择模型.*思考深度/ }));
    fireEvent.keyDown(screen.getByRole("slider"), { key: "ArrowRight" });
    await waitFor(() => expect(client.updateSession).toHaveBeenCalledWith(
      session.id, expect.objectContaining({ model: "gpt-5.4", reasoning_effort: "high" }),
    ));
  });

  it.each(["", "gateway/own"])("sends %s with an empty catalog", async (model) => {
    setupWorkspace({
      getCodingCatalog: vi.fn().mockResolvedValue([
        { ...catalogEntries[0], status: "unavailable", source: "unavailable", models: [] },
      ]),
    });
    const session = { ...baseSession, model, reasoning_effort: null };
    const launch = vi.fn().mockResolvedValue(undefined);
    useAgentThreadsStore.setState({ sessionsById: { [session.id]: session }, launch });
    render(<ThreadComposer session={session} compact />);
    await waitFor(() => expect(useCatalogStore.getState().loaded).toBe(true));
    expect(screen.queryByRole("button", { name: "思考深度" })).toBeNull();
    fill(screen.getByRole("textbox", { name: "任务描述" }), "hello");
    fireEvent.click(screen.getByRole("button", { name: "运行" }));
    await waitFor(() => expect(launch).toHaveBeenCalledOnce());
    expect(launch.mock.calls[0][2].model || "").toBe(model);
  });

  it("preserves the Bot custom field and focus when discovery resolves", async () => {
    let resolve!: (rows: AgentModelCatalogEntry[]) => void;
    const pending = new Promise<AgentModelCatalogEntry[]>((done) => { resolve = done; });
    setupWorkspace({ getCodingCatalog: vi.fn().mockReturnValue(pending) });
    function Form() {
      const [value, setValue] = useState<BotDefaults>({
        default_agent: "codex", default_model: null, default_effort: "high",
      });
      return <BotDefaultsFields zh value={value} onChange={setValue} />;
    }
    render(<Form />);
    fireEvent.click(screen.getByRole("button", { name: "默认推理力度" }));
    fireEvent.click(await screen.findByRole("menuitemradio", { name: "默认" }));
    const field = screen.getByRole("textbox", { name: "自定义模型 ID" });
    field.focus();
    fireEvent.change(field, { target: { value: "gateway/private" } });
    await act(async () => resolve(catalogEntries));
    expect(field).toHaveFocus();
    expect(field).toHaveValue("gateway/private");
    expect(screen.queryByRole("button", { name: "默认推理力度" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "默认模型" }));
    fireEvent.click(await screen.findByRole("menuitemradio", { name: "自动（上次所选）" }));
    expect(field).toHaveValue("");
    expect(screen.getByRole("button", { name: "默认推理力度" })).toBeVisible();
  });

  it("resolves Claude configured_model via resolved_model", async () => {
    const claudeEntry: AgentModelCatalogEntry = {
      ...catalogEntries[1],
      configured_model: "claude-opus-5-5",
      configured_effort: "medium",
      models: [{
        ...catalogEntries[1].models[1], label: "Opus 5.5", resolved_model: "claude-opus-5-5",
      }],
    };
    setupWorkspace({ getCodingCatalog: vi.fn().mockResolvedValue([claudeEntry]) });
    const session = { ...baseSession, executor: "claude" as const, model: "", reasoning_effort: null };
    useAgentThreadsStore.setState({ sessionsById: { [session.id]: session } });
    render(<ThreadComposer session={session} compact />);
    expect(await screen.findByRole("button", { name: /^选择模型.*思考深度/ })).toHaveTextContent("中");
    fireEvent.click(screen.getByRole("button", { name: /^选择模型，Claude Code，Opus 5.5，/ }));
    expect(screen.getByRole("button", { name: "Opus 5.5" })).toHaveAttribute("aria-pressed", "true");
  });
});

describe("v0.63 composer catalog", () => {
  const button = (name: string | RegExp) => screen.getByRole("button", { name });
  const field = () => screen.getByRole("textbox", { name: "任务描述" });
  async function mount(patch: Partial<AgentModelCatalogEntry>, model = "", effort: string | null = null) {
    const client = setupWorkspace({
      getCodingCatalog: vi.fn().mockResolvedValue([{ ...catalogEntries[0], ...patch }, catalogEntries[1]]),
    });
    const session = { ...baseSession, model, reasoning_effort: effort };
    useAgentThreadsStore.setState({ sessionsById: { [session.id]: session } });
    render(<ThreadComposer session={session} compact />);
    await waitFor(() => expect(useCatalogStore.getState().loaded).toBe(true));
    return client;
  }

  it.each([true, false])("respects catalog custom model support (%s) for remembered IDs", async allowed => {
    useWorkspaceStore.setState({ lastUsedModels: { codex: "my/private" }, lastUsedEfforts: { codex: "high" } });
    await mount({ supports_custom_model: allowed });
    expect(button(/^选择模型/)).toHaveTextContent(allowed ? "my/private" : "GPT-5.4 · 高");
  });

  it("keeps the selected legacy row visible and resets incompatible effort without upgrading", async () => {
    const [main, old] = catalogEntries[0].models;
    const client = await mount({ models: [
      { ...main, efforts: ["high"], default_effort: "high" }, { ...old, is_legacy: true },
      { ...old, id: "prior", label: "Prior", is_legacy: true },
    ] }, old.id, "low");
    const trigger = button(/^选择模型，Codex，GPT-5.3 Codex，思考深度 低$/);
    expect(trigger).toHaveTextContent(/^GPT-5.3 Codex · 低$/);
    expect(trigger.title).toBe(trigger.getAttribute("aria-label"));
    fireEvent.click(trigger);
    expect(button("GPT-5.3 Codex")).toHaveAttribute("aria-pressed", "true");
    expect(button("更多模型 (1)")).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Prior")).toBeNull();
    const search = screen.getByLabelText("搜索模型");
    fireEvent.change(search, { target: { value: "prior" } });
    await waitFor(() => expect(button("Prior")).toBeVisible());
    fireEvent.change(search, { target: { value: "" } });
    fireEvent.click(button("GPT-5.4"));
    await waitFor(() => expect(client.updateSession).toHaveBeenCalledWith(
      baseSession.id, { executor: "codex", model: main.id, reasoning_effort: "high" },
    ));
  });

  it("shows historical IDs and selects a different agent with Enter", async () => {
    const client = await mount({}, "my/old");
    fireEvent.click(button(/^选择模型/));
    expect(button("my/old")).toHaveAttribute("aria-pressed", "true");
    const search = screen.getByLabelText("搜索模型");
    fireEvent.change(search, { target: { value: "  sonnet  " } });
    expect(screen.queryByRole("heading", { level: 3 })).toBeNull();
    fireEvent.keyDown(search, { key: "Enter" });
    await waitFor(() => expect(button(/^选择模型/)).toHaveAttribute("aria-expanded", "false"));
    await waitFor(() => expect(client.updateSession).toHaveBeenCalledWith(
      baseSession.id, { executor: "claude", model: "sonnet", reasoning_effort: "medium" },
    ));
  });

  it("keeps rail order stable, flags login failures and commits a browsed slider without closing", async () => {
    const extra = (agent_id: AgentModelCatalogEntry["agent_id"], status: AgentModelCatalogEntry["status"]) =>
      ({ ...catalogEntries[0], agent_id, status, models: [], source: "unavailable" as const });
    const client = setupWorkspace({
      getCodingCatalog: vi.fn().mockResolvedValue([
        extra("custom", "unavailable"), extra("gemini", "error"), catalogEntries[1],
        extra("agy", "signed_out"), extra("dsh", "unavailable"), catalogEntries[0],
      ]),
    });
    useWorkspaceStore.setState({ lastUsedModels: { claude: "opus" }, lastUsedEfforts: { claude: "low" } });
    render(<ThreadComposer session={baseSession} compact />);
    fireEvent.click(await screen.findByRole("button", { name: /^选择模型.*思考深度/ }));
    const rail = screen.getByRole("group", { name: "Agents" });
    expect(Array.from(rail.querySelectorAll("button"), b => b.title)).toEqual([
      "Codex", "Claude Code", "Antigravity", "Gemini CLI", "DSH", "Custom",
    ]);
    expect(screen.getByRole("heading")).toHaveTextContent("Codex当前");
    for (const name of ["Antigravity", "Gemini CLI"]) {
      expect(button(name)).toHaveAttribute("data-attention", "true");
      fireEvent.click(button(name));
      expect(screen.queryByRole("button", { name: "使用 " + name })).toBeNull();
      if (name === "Antigravity") {
        expect(screen.getByRole("heading")).toHaveTextContent("Antigravity未登录");
        await waitFor(() => expect(screen.getByText("agy login")).toBeVisible());
      }
    }
    fireEvent.click(button("Claude Code"));
    expect(screen.getByRole("heading")).toHaveTextContent(/^Claude Code$/);
    expect(client.updateSession).not.toHaveBeenCalled();
    const slider = screen.getByRole("slider");
    expect(slider).toHaveAttribute("aria-valuetext", "低");
    vi.spyOn(slider, "getBoundingClientRect").mockReturnValue({ left: 0, width: 222 } as DOMRect);
    for (const type of ["pointerdown", "pointermove", "pointerup"]) {
      const event = new MouseEvent(type, { bubbles: true, clientX: type === "pointerdown" ? 11 : 211 });
      fireEvent(slider, Object.assign(event, { pointerId: 1 }));
    }
    await waitFor(() => expect(client.updateSession).toHaveBeenCalledWith(
      baseSession.id, { executor: "claude", model: "opus", reasoning_effort: "max" },
    ));
    expect(slider).toBeVisible();
    expect(button(/^选择模型/)).toHaveAttribute("aria-expanded", "true");
  });

  it.each(["loading", "signed_out", "error"] as const)("shows %s without guessed models", async status => {
    const client = await mount({ status, models: [], source: "unavailable" });
    const trigger = button(/^选择模型/);
    expect(trigger).toHaveTextContent(status === "loading" ? "加载模型…" : "Codex");
    fireEvent.click(trigger);
    expect(screen.queryByText("GPT-5.4")).toBeNull();
    expect(trigger).not.toHaveAccessibleName(/CLI 默认|跟随 CLI/);
    expect(screen.getByRole("slider")).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("slider")).toHaveAttribute("title", "当前模型不支持调节推理强度");
    if (status === "loading") {
      expect(screen.getByRole("status").querySelectorAll("i")).toHaveLength(3);
      await waitFor(() => expect(client.getCodingCatalog).toHaveBeenCalledWith({ agent: "codex", waitMs: 2500 }));
    } else {
      if (status === "signed_out") await waitFor(() => expect(screen.getByText("codex login")).toBeVisible());
      fireEvent.click(button(status === "signed_out" ? "重新检查" : "重试"));
      await waitFor(() => expect(client.refreshCodingCatalog).toHaveBeenCalledWith("codex"));
    }
  });

  it.each([
    ["session_required", /首次发送对话后自动同步模型目录/],
    ["override_blocked", /工作区自定义 CLI 路径不会自动探测目录/],
  ] as const)("explains %s without blocking a custom ID", async (error, hint) => {
    await mount({ status: "unavailable", source: "unavailable", error, models: [] });
    fireEvent.click(button(/^选择模型/));
    expect(screen.getByRole("status")).toHaveTextContent(hint);
    fireEvent.change(screen.getByLabelText("搜索模型"), { target: { value: "my/custom" } });
    expect(button("使用自定义模型 “my/custom”")).toBeEnabled();
    expect(screen.queryByText(/跟随 CLI/)).toBeNull();
  });

  it("shows stale listings with retry and never exposes raw error details", async () => {
    await mount({ status: "error", source: "cached", stale: true, error: "probe_failed" });
    fireEvent.click(button(/^选择模型/));
    await waitFor(() => expect(button("GPT-5.4")).toBeVisible());
    expect(button("重试")).toBeVisible();
    expect(screen.queryByText("probe_failed")).toBeNull();
  });

  it("ignores the effort shortcut for an unknown model even when capabilities arrive later", async () => {
    await mount({}, "unknown");
    fireEvent.keyDown(field(), { key: "E", metaKey: true, shiftKey: true });
    const state = useCatalogStore.getState();
    act(() => state.merge(state.context!, [{
      ...catalogEntries[0], revision: 2, models: [{ ...catalogEntries[0].models[0], id: "unknown" }],
    }]));
    expect(button(/^选择模型/)).toHaveAttribute("aria-expanded", "false");
  });

  it("supports all slider keys, including unknown levels, without closing the picker", async () => {
    const efforts = ["off", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent", "custom"];
    const client = await mount({ models: [{ ...catalogEntries[0].models[0], efforts }] }, "", "high");
    fireEvent.keyDown(field(), { key: "E", ctrlKey: true, shiftKey: true });
    const slider = screen.getByRole("slider");
    expect(slider).toHaveFocus();
    expect(slider).toHaveAttribute("aria-valuetext", "高");
    for (const [key, text] of [
      ["ArrowUp", "超高"], ["End", "custom"], ["ArrowLeft", "持久"], ["ArrowDown", "极致"],
      ["PageDown", "最大"], ["PageUp", "极致"], ["Home", "关闭"], ["ArrowRight", "极简"],
    ]) {
      fireEvent.keyDown(slider, { key });
      await waitFor(() => {
        expect(slider).toHaveAttribute("aria-valuetext", text);
        expect(slider).not.toHaveAttribute("aria-busy");
      });
      expect(slider).toHaveFocus();
    }
    expect(client.updateSession).toHaveBeenLastCalledWith(
      baseSession.id, { executor: "codex", model: "gpt-5.4", reasoning_effort: "minimal" },
    );
    fireEvent.keyDown(slider, { key: "Escape" });
    expect(field()).toHaveFocus();
  });
});
