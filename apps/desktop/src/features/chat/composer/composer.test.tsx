import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../../../api/client";
import type {
  AgentModelCatalogEntry,
  AgentSession,
  CodingAgentInfo,
  RepoStatusResponse,
} from "../../../api/types";
import { useAgentThreadsStore } from "../../../stores/useAgentThreadsStore";
import { useCanvasStore } from "../../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { ThreadComposer } from "../../agents/ThreadComposer";
import { ComposerCommands } from "./ComposerAutocompleteMenu";
import { sendState } from "./sendState";

const resizeCallbacks = new Set<ResizeObserverCallback>();
class MockResizeObserver {
  private readonly cb: ResizeObserverCallback;
  constructor(cb: ResizeObserverCallback) {
    this.cb = cb;
    resizeCallbacks.add(cb);
  }
  observe() {}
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

const baseSession: AgentSession = {
  id: "sess-1",
  canvas_id: "cvs-1",
  executor: "codex",
  title: "Coordinator",
  model: "gpt-5.4",
  reasoning_effort: "medium",
  archived: false,
  turn_count: 1,
  bound_node_ids: [],
  updated_at: "2026-12-21T00:00:00Z",
};

const catalogEntries: AgentModelCatalogEntry[] = [
  {
    agent_id: "codex",
    available: true,
    source: "live",
    supports_custom_model: true,
    updated_at: "2026-12-21T00:00:00Z",
    error: null,
    models: [
      {
        id: "gpt-5.4",
        label: "GPT-5.4",
        description: "Flagship reasoning",
        is_default: true,
        efforts: ["low", "medium", "high", "xhigh"],
        default_effort: "medium",
      },
      {
        id: "gpt-5.3-codex",
        label: "GPT-5.3 Codex",
        description: "Fast coding",
        is_default: false,
        efforts: ["low", "medium", "high"],
        default_effort: "medium",
      },
    ],
  },
  {
    agent_id: "claude",
    available: true,
    source: "fallback",
    supports_custom_model: true,
    updated_at: "2026-12-21T00:00:00Z",
    error: null,
    models: [
      {
        id: "sonnet",
        label: "Claude Sonnet",
        description: "Balanced",
        is_default: true,
        efforts: ["low", "medium", "high"],
        default_effort: "medium",
      },
      {
        id: "opus",
        label: "Claude Opus",
        description: "Deep reasoning",
        is_default: false,
        efforts: ["low", "medium", "high", "max"],
        default_effort: "high",
      },
    ],
  },
];

function setupWorkspace(overrides: Partial<MemCanvasApiClient> = {}) {
  const client = {
    getCodingCatalog: vi.fn().mockResolvedValue(catalogEntries),
    refreshCodingCatalog: vi.fn().mockResolvedValue([catalogEntries[0]]),
    getRepoFiles: vi.fn().mockResolvedValue({
      files: [
        { path: "src/app.py", size: 100 },
        { path: "src/queue.py", size: 200 },
      ],
    }),
    listQueuedTurns: vi.fn().mockResolvedValue([]),
    enqueueTurn: vi.fn().mockResolvedValue({ id: "q1", state: "queued" }),
    steerTurn: vi.fn().mockResolvedValue({ run_id: "run-1", turn_id: "turn-1", accepted: true }),
    cancelAgentRun: vi.fn().mockResolvedValue({ run_id: "run-1", cancelled: true }),
    updateSession: vi.fn().mockImplementation(async (_id, patch) => ({
      ...baseSession,
      ...patch,
    })),
    ...overrides,
  } as unknown as MemCanvasApiClient;

  useWorkspaceStore.setState({
    client,
    locale: "zh",
    repoStatus: { bound: true, is_git_repo: true } as RepoStatusResponse,
    codingAgents: [
      {
        id: "codex",
        name: "Codex",
        available: true,
        supports_app_server: true,
        supports_model_override: true,
        supported_permissions: ["read-only", "ask", "auto"],
      } as CodingAgentInfo,
      {
        id: "claude",
        name: "Claude Code",
        available: true,
        supports_stream_json: true,
        supports_model_override: true,
        supported_permissions: ["read-only", "ask", "auto"],
      } as CodingAgentInfo,
    ],
  });
  useAgentThreadsStore.setState({
    sessionsById: { [baseSession.id]: baseSession },
    draftsBySession: {},
    queueBySession: {},
  });
  useCanvasStore.setState({
    activeCanvasId: baseSession.canvas_id,
    detail: {
      canvas: { id: baseSession.canvas_id, title: "Main", working_rev: 1, latest_version: 1 },
      nodes: [
        { id: "n1", title: "认证约束", status: "active" },
        { id: "n2", title: "已归档旧节点", status: "archived" },
      ],
      edges: [],
      imports: [],
      imported_capsules: {},
      view_states: [],
    } as unknown as ReturnType<typeof useCanvasStore.getState>["detail"],
  });
  return client;
}

afterEach(() => {
  cleanup();
  resizeCallbacks.clear();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
  useAgentThreadsStore.setState(useAgentThreadsStore.getInitialState(), true);
  useCanvasStore.setState(useCanvasStore.getInitialState(), true);
});

describe("Orca-style bottom composer", () => {
  it("switches model, searches catalog, sets effort, and merges refresh without modal dialogs", async () => {
    const client = setupWorkspace();
    render(<ThreadComposer session={baseSession} compact />);
    const textarea = screen.getByRole("textbox", { name: "任务描述" });

    fireEvent.click(screen.getByRole("button", { name: "Agent · 模型" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(await screen.findByRole("button", { name: /GPT-5\.4/ })).toBeVisible();

    // Refresh preserves sibling agent entries in catalog state.
    fireEvent.click(screen.getByRole("button", { name: /刷新目录/ }));
    await waitFor(() => expect(client.refreshCodingCatalog).toHaveBeenCalledWith("codex"));

    // Search filters visible models and picks reasoning effort.
    fireEvent.change(screen.getByRole("textbox", { name: "搜索模型" }), { target: { value: "5.3" } });
    expect(screen.queryByRole("button", { name: /GPT-5\.4/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /GPT-5\.3 Codex/ }));
    await waitFor(() =>
      expect(client.updateSession).toHaveBeenCalledWith(
        baseSession.id,
        expect.objectContaining({ executor: "codex", model: "gpt-5.3-codex", reasoning_effort: "medium" }),
      ),
    );
    // Focus returns to the composer textarea after selection.
    expect(document.activeElement).toBe(textarea);

    // Reopen and pick reasoning effort high.
    fireEvent.click(screen.getByRole("button", { name: "Agent · 模型" }));
    const highBtn = await screen.findByRole("button", { name: "high" });
    fireEvent.click(highBtn);
    await waitFor(() =>
      expect(client.updateSession).toHaveBeenCalledWith(
        baseSession.id,
        expect.objectContaining({ reasoning_effort: "high" }),
      ),
    );
  });

  it("provides inline @ mentions and / slash autocomplete above composer without modal dialogs", async () => {
    setupWorkspace();
    const runPlan = vi.fn();
    render(
      <ComposerCommands.Provider value={[{ name: "plan", label: "新建目标分工", run: runPlan }]}>
        <ThreadComposer session={baseSession} compact />
      </ComposerCommands.Provider>,
    );
    const textarea = screen.getByRole("textbox", { name: "任务描述" }) as HTMLTextAreaElement;

    // Trigger @ inline autocomplete.
    fireEvent.change(textarea, { target: { value: "请检查 @", selectionStart: 5 } });
    const listbox = await screen.findByRole("listbox", { name: "补全建议" });
    expect(listbox).toBeVisible();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(await screen.findByRole("option", { name: "认证约束" })).toBeVisible();
    expect(await screen.findByRole("option", { name: "src/app.py" })).toBeVisible();
    expect(screen.queryByRole("option", { name: "已归档旧节点" })).toBeNull();

    // Navigate down to src/app.py and select via Enter.
    fireEvent.keyDown(textarea, { key: "ArrowDown" });
    fireEvent.keyDown(textarea, { key: "Enter" });
    expect(useAgentThreadsStore.getState().draftsBySession[baseSession.id]).toBe("请检查 @src/app.py ");
    expect(document.activeElement).toBe(textarea);

    // Trigger / slash command and execute /plan via Enter.
    fireEvent.change(textarea, { target: { value: "/pl", selectionStart: 3 } });
    expect(await screen.findByRole("option", { name: /\/plan/ })).toBeVisible();
    fireEvent.keyDown(textarea, { key: "Enter" });
    expect(runPlan).toHaveBeenCalledTimes(1);
    expect(useAgentThreadsStore.getState().draftsBySession[baseSession.id]).toBe("");
  });

  it("collapses lower-priority toolbar items into overflow popover at 320px/390px while preserving 720px full bar", () => {
    vi.stubGlobal("ResizeObserver", MockResizeObserver);
    setupWorkspace();
    const { container } = render(<ThreadComposer session={baseSession} compact />);
    const bar = container.querySelector(".chat-bar")!;

    triggerWidth(720);
    expect(bar.getAttribute("data-compact")).toBe("false");
    expect(screen.queryByRole("button", { name: "更多选项" })).toBeNull();
    expect(screen.getByRole("button", { name: "引用文件或节点" })).toBeVisible();
    expect(screen.getByRole("button", { name: "权限" })).toBeVisible();

    triggerWidth(390);
    expect(bar.getAttribute("data-compact")).toBe("true");
    expect(screen.getByRole("button", { name: "更多选项" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Agent · 模型" })).toBeVisible();
    expect(screen.getByRole("button", { name: "运行" })).toBeVisible();

    triggerWidth(320);
    expect(bar.getAttribute("data-compact")).toBe("true");
    const moreBtn = screen.getByRole("button", { name: "更多选项" });
    fireEvent.click(moreBtn);
    expect(screen.getByRole("button", { name: "引用文件或节点" })).toBeVisible();
    expect(screen.getByRole("button", { name: "权限" })).toBeVisible();
    expect(screen.getByRole("button", { name: "上下文用量" })).toBeVisible();
  });

  it("opens context usage breakdown on hover/click without stealing textarea focus", () => {
    vi.useFakeTimers();
    setupWorkspace();
    useAgentThreadsStore.setState({
      lastRunBySession: { [baseSession.id]: "run-done" },
      runsById: {
        "run-done": {
          runId: "run-done",
          sessionId: baseSession.id,
          canvasId: baseSession.canvas_id,
          status: "completed",
          streamingText: "",
          toolCalls: [],
          result: {
            coding_summary: {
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
        } as unknown as ReturnType<typeof useAgentThreadsStore.getState>["runsById"][string],
      },
    });
    render(<ThreadComposer session={baseSession} compact />);
    const textarea = screen.getByRole("textbox", { name: "任务描述" });
    textarea.focus();
    expect(document.activeElement).toBe(textarea);

    const ring = screen.getByRole("button", { name: "上下文用量" });
    fireEvent.mouseEnter(ring);
    act(() => {
      vi.advanceTimersByTime(160);
    });
    expect(screen.getByText(/1800 \/ 8000 tokens/)).toBeVisible();
    expect(screen.getByText("600")).toBeVisible();
    expect(document.activeElement).toBe(textarea);

    fireEvent.mouseLeave(ring);
    act(() => {
      vi.advanceTimersByTime(110);
    });
    expect(screen.queryByText(/1800 \/ 8000 tokens/)).toBeNull();
  });

  it("handles busy-state stop double-click guard, queueing, Cmd/Ctrl steer preview, and IME Enter safety", async () => {
    const client = setupWorkspace();
    const launch = vi.fn();
    useAgentThreadsStore.setState({ launch });

    // Idle IME composition Enter must not submit.
    render(<ThreadComposer session={baseSession} compact />);
    const textarea = screen.getByRole("textbox", { name: "任务描述" });
    fireEvent.change(textarea, { target: { value: "中文输入" } });
    fireEvent.compositionStart(textarea);
    fireEvent.keyDown(textarea, { key: "Enter" });
    expect(launch).not.toHaveBeenCalled();
    fireEvent.compositionEnd(textarea);

    // Switch session into active running state with steering capability.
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

    // Empty draft while running shows Stop; double-click (detail > 1) is ignored,
    // and clicking Stop from outside the textarea must not steal focus into the editor.
    const outside = document.createElement("button");
    document.body.appendChild(outside);
    outside.focus();
    const stopBtn = screen.getByRole("button", { name: "停止" });
    fireEvent.click(stopBtn, { detail: 2 });
    expect(client.cancelAgentRun).not.toHaveBeenCalled();
    fireEvent.click(stopBtn, { detail: 1 });
    expect(client.cancelAgentRun).toHaveBeenCalledWith("run-1");
    expect(document.activeElement).toBe(outside);
    outside.remove();

    // Non-empty draft while running switches primary button to Queue.
    fireEvent.change(textarea, { target: { value: "下一步跑测试" } });
    const queueBtn = screen.getByRole("button", { name: "加入队列" });
    expect(queueBtn.getAttribute("data-action")).toBe("queue");
    fireEvent.click(queueBtn, { detail: 1 });
    await waitFor(() =>
      expect(client.enqueueTurn).toHaveBeenCalledWith(
        baseSession.id,
        expect.objectContaining({ prompt: "下一步跑测试" }),
      ),
    );

    // Holding Cmd/Ctrl previews Steer and Ctrl+Enter dispatches steerTurn.
    fireEvent.change(textarea, { target: { value: "补充约束：别改公开接口" } });
    fireEvent.keyDown(window, { key: "Control", ctrlKey: true });
    expect(screen.getByRole("button", { name: "补充指令" }).getAttribute("data-action")).toBe("steer");
    fireEvent.keyDown(textarea, { key: "Enter", ctrlKey: true });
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
