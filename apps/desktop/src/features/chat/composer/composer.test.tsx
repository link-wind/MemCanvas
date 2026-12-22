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
import { useCatalogStore } from "./useCatalogCache";
import { useComposerMediaStore } from "./useComposerMediaStore";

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
    uploadComposerAttachment: vi.fn().mockImplementation(async (_cid: string, file: File) => ({
      id: `att_${Math.random().toString(16).slice(2, 18).padEnd(16, "0")}`,
      name: file.name,
      media_type: file.type || "application/octet-stream",
      size_bytes: file.size,
      kind: file.type.startsWith("image/") ? "image" : file.type.startsWith("text/") ? "text" : "file",
      line_count: file.type.startsWith("text/") ? 200 : null,
      preview_text: file.type.startsWith("text/") ? "line 1\nline 2" : null,
    })),
    deleteComposerAttachment: vi.fn().mockResolvedValue({ deleted: true }),
    composerAttachmentUrl: vi.fn().mockImplementation((cid: string, aid: string) => `/api/canvases/${cid}/composer-attachments/${aid}`),
    getRepoStatus: vi.fn().mockResolvedValue({ bound: true, is_git_repo: true, branch: "feat/composer", dirty_files: [] }),
    getCanvasDetail: vi.fn().mockResolvedValue({
      canvas: { id: baseSession.canvas_id, title: "Main", working_rev: 1, latest_version: 1 },
      nodes: [],
      edges: [],
      imports: [],
      imported_capsules: {},
      view_states: [],
    }),
    lintCanvas: vi.fn().mockResolvedValue({ issues: [] }),
    listSnapshots: vi.fn().mockResolvedValue({ snapshots: [] }),
    ...overrides,
  } as unknown as MemCanvasApiClient;

  useWorkspaceStore.setState({
    client,
    locale: "zh",
    repoStatus: {
      bound: true,
      is_git_repo: true,
      branch: "feat/composer",
      dirty_files: [{ path: "a.ts", status: "M", staged: false }],
    } as unknown as RepoStatusResponse,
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
        { id: "n1", title: "认证约束", kind: "decision", status: "active" },
        { id: "n2", title: "已归档旧节点", kind: "decision", status: "archived" },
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
  useCatalogStore.getState().reset();
  useComposerMediaStore.getState().resetAll();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
  useAgentThreadsStore.setState(useAgentThreadsStore.getInitialState(), true);
  useCanvasStore.setState(useCanvasStore.getInitialState(), true);
});

describe("T3-aligned Orca bottom composer", () => {
  it("supports unified cross-CLI model search, split 1-click effort pill, and focus return", async () => {
    const client = setupWorkspace();
    render(<ThreadComposer session={baseSession} compact />);
    const textarea = screen.getByRole("textbox", { name: "任务描述" });

    // Split effort pill renders directly on toolbar once catalog loads.
    const effortBtn = await screen.findByRole("button", { name: "推理力度" });
    expect(effortBtn).toHaveTextContent("medium");
    fireEvent.click(effortBtn);
    fireEvent.click(await screen.findByRole("menuitemradio", { name: "high" }));
    await waitFor(() =>
      expect(client.updateSession).toHaveBeenCalledWith(
        baseSession.id,
        expect.objectContaining({ executor: "codex", model: "gpt-5.4", reasoning_effort: "high" }),
      ),
    );
    expect(document.activeElement).toBe(textarea);

    // Model popover opens inline (no dialog), refreshes catalog, and searches across CLIs in 1 click.
    fireEvent.click(screen.getByRole("button", { name: "Agent · 模型" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(await screen.findByRole("button", { name: /GPT-5\.4/ })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "刷新目录" }));
    await waitFor(() => expect(client.refreshCodingCatalog).toHaveBeenCalledWith("codex"));

    // Cross-CLI search finds Claude Sonnet while Codex is active and switches in one click.
    fireEvent.change(screen.getByRole("textbox", { name: "搜索模型" }), { target: { value: "sonnet" } });
    expect(screen.queryByRole("button", { name: /GPT-5\.4/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Claude Sonnet/ }));
    await waitFor(() =>
      expect(client.updateSession).toHaveBeenCalledWith(
        baseSession.id,
        expect.objectContaining({ executor: "claude", model: "sonnet", reasoning_effort: "medium" }),
      ),
    );
    expect(document.activeElement).toBe(textarea);
  });

  it("renders clean memory node pills in pill bar instead of raw @HEAD tokens, and supports /clear & /plan", async () => {
    setupWorkspace();
    const runPlan = vi.fn();
    const launch = vi.fn().mockResolvedValue(undefined);
    useAgentThreadsStore.setState({ launch });
    render(
      <ComposerCommands.Provider value={[{ name: "plan", label: "新建目标分工", run: runPlan }]}>
        <ThreadComposer session={baseSession} compact />
      </ComposerCommands.Provider>,
    );
    const textarea = screen.getByRole("textbox", { name: "任务描述" }) as HTMLTextAreaElement;

    // Select memory node via @ -> clean pill rendered, textarea stays free of raw @HEAD markup!
    fireEvent.change(textarea, { target: { value: "请检查 @", selectionStart: 5 } });
    const listbox = await screen.findByRole("listbox", { name: "补全建议" });
    expect(listbox).toBeVisible();
    expect(await screen.findByRole("option", { name: "认证约束" })).toBeVisible();
    expect(await screen.findByRole("option", { name: "src/app.py" })).toBeVisible();
    expect(screen.queryByRole("option", { name: "已归档旧节点" })).toBeNull();

    fireEvent.keyDown(textarea, { key: "Enter" });
    expect(useAgentThreadsStore.getState().draftsBySession[baseSession.id]).toBe("请检查 ");
    expect(screen.getByText("决策 · 认证约束")).toBeVisible();

    // Selecting a repo file inserts clean @src/app.py inline.
    fireEvent.change(textarea, { target: { value: "请检查 @src", selectionStart: 8 } });
    expect(await screen.findByRole("option", { name: "src/app.py" })).toBeVisible();
    fireEvent.keyDown(textarea, { key: "Enter" });
    expect(useAgentThreadsStore.getState().draftsBySession[baseSession.id]).toBe("请检查 @src/app.py ");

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

    // /clear clears both draft and memory pills.
    fireEvent.change(textarea, { target: { value: "/cl", selectionStart: 3 } });
    expect(await screen.findByRole("option", { name: /\/clear/ })).toBeVisible();
    fireEvent.keyDown(textarea, { key: "Enter" });
    expect(useAgentThreadsStore.getState().draftsBySession[baseSession.id]).toBe("");
    expect(useComposerMediaStore.getState().memoryRefsBySession[baseSession.id]).toBeUndefined();

    // /plan executes plan command.
    fireEvent.change(textarea, { target: { value: "/pl", selectionStart: 3 } });
    expect(await screen.findByRole("option", { name: /\/plan/ })).toBeVisible();
    fireEvent.keyDown(textarea, { key: "Enter" });
    expect(runPlan).toHaveBeenCalledTimes(1);
  });

  it("handles T3 keyboard workflows: ArrowUp/Down history, Shift+Tab permission cycle, Cmd+Shift shortcuts & env bar", async () => {
    setupWorkspace();
    useComposerMediaStore.getState().pushHistory(baseSession.id, "第一条历史");
    useComposerMediaStore.getState().pushHistory(baseSession.id, "第二条历史");
    render(<ThreadComposer session={baseSession} compact />);
    const textarea = screen.getByRole("textbox", { name: "任务描述" }) as HTMLTextAreaElement;

    // 24px Git env bar shows branch, dirty count, and 1-click Local/Worktree toggle.
    expect(screen.getByText("feat/composer")).toBeVisible();
    expect(screen.getByText("+1")).toBeVisible();
    const locToggle = screen.getByRole("button", { name: "切换工作区模式" });
    expect(locToggle).toHaveTextContent("本机工作区");
    fireEvent.click(locToggle);
    expect(locToggle).toHaveTextContent("隔离工作树");

    // Shift+Tab cycles permission mode cleanly.
    expect(screen.getByRole("button", { name: "权限" })).toHaveTextContent("只读");
    fireEvent.keyDown(textarea, { key: "Tab", shiftKey: true });
    expect(screen.getByRole("button", { name: "权限" })).toHaveTextContent("询问");
    fireEvent.keyDown(textarea, { key: "Tab", shiftKey: true });
    expect(screen.getByRole("button", { name: "权限" })).toHaveTextContent("自动");

    // ArrowUp / ArrowDown recalls history while preserving unsent draft.
    fireEvent.change(textarea, { target: { value: "未发送草稿", selectionStart: 0, selectionEnd: 0 } });
    textarea.setSelectionRange(0, 0);
    fireEvent.keyDown(textarea, { key: "ArrowUp" });
    expect(textarea.value).toBe("第二条历史");
    textarea.setSelectionRange(0, 0);
    fireEvent.keyDown(textarea, { key: "ArrowUp" });
    expect(textarea.value).toBe("第一条历史");
    textarea.setSelectionRange(textarea.value.length, textarea.value.length);
    fireEvent.keyDown(textarea, { key: "ArrowDown" });
    expect(textarea.value).toBe("第二条历史");
    textarea.setSelectionRange(textarea.value.length, textarea.value.length);
    fireEvent.keyDown(textarea, { key: "ArrowDown" });
    expect(textarea.value).toBe("未发送草稿");

    // Cmd/Ctrl+Shift+M opens model popover inline.
    fireEvent.keyDown(textarea, { key: "M", ctrlKey: true, shiftKey: true });
    expect(await screen.findByRole("textbox", { name: "搜索模型" })).toBeVisible();
  });

  it("uploads pasted screenshots, folds >16 KiB text pastes (bypassable via Shift+V), and accepts drag-and-drop", async () => {
    const client = setupWorkspace();
    const launch = vi.fn().mockImplementation(async (_c, _m, _b, _l, onAccepted) => onAccepted?.());
    useAgentThreadsStore.setState({ launch });
    const { container } = render(<ThreadComposer session={baseSession} compact />);
    const textarea = screen.getByRole("textbox", { name: "任务描述" });

    // 1. Paste PNG screenshot -> uploads & renders image pill.
    const png = new File([new Uint8Array([137, 80, 78, 71])], "shot.png", { type: "image/png" });
    fireEvent.paste(textarea, {
      clipboardData: {
        items: [{ kind: "file", getAsFile: () => png }],
        getData: () => "",
      },
    });
    await waitFor(() => expect(client.uploadComposerAttachment).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("shot.png")).toBeVisible();

    // 2. Paste >16 KiB plain text -> auto-collapses into pasted-Nlines.txt attachment chip.
    const bigText = "log line\n".repeat(2500);
    fireEvent.paste(textarea, {
      clipboardData: { items: [], getData: () => bigText },
    });
    await waitFor(() => expect(client.uploadComposerAttachment).toHaveBeenCalledTimes(2));
    expect(await screen.findByText(/pasted-\d+lines\.txt/)).toBeVisible();

    // 3. Cmd/Ctrl+Shift+V marks next paste raw (does NOT upload!).
    fireEvent.keyDown(textarea, { key: "V", ctrlKey: true, shiftKey: true });
    fireEvent.paste(textarea, {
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
    await screen.findByRole("button", { name: "推理力度" });
    const bar = container.querySelector(".chat-bar")!;

    // Fresh session hides empty context ring (Subtraction #2).
    expect(screen.queryByRole("button", { name: "上下文用量" })).toBeNull();

    triggerWidth(720);
    expect(bar.getAttribute("data-compact")).toBe("false");
    expect(screen.queryByRole("button", { name: "更多选项" })).toBeNull();
    expect(screen.getByRole("button", { name: "引用文件或节点" })).toBeVisible();
    expect(screen.getByRole("button", { name: "权限" })).toBeVisible();
    expect(screen.getByRole("button", { name: "推理力度" })).toBeVisible();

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
    expect(screen.getByRole("button", { name: "推理力度" })).toBeVisible();
  });

  it("opens context usage breakdown on hover/click without stealing textarea focus when data is present", () => {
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

  it("handles busy-state stop guard, removes redundant .mc-status strip, queues, steers, and guards slash commands", async () => {
    const client = setupWorkspace();
    const launch = vi.fn();
    useAgentThreadsStore.setState({ launch });

    const { container } = render(<ThreadComposer session={baseSession} compact />);
    const textarea = screen.getByRole("textbox", { name: "任务描述" });
    fireEvent.change(textarea, { target: { value: "中文输入" } });
    fireEvent.compositionStart(textarea);
    fireEvent.keyDown(textarea, { key: "Enter" });
    expect(launch).not.toHaveBeenCalled();
    fireEvent.compositionEnd(textarea);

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
    fireEvent.click(stopBtn, { detail: 1 });
    expect(client.cancelAgentRun).toHaveBeenCalledWith("run-1");
    expect(document.activeElement).toBe(outside);
    outside.remove();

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

    // Slash guard: /plan + Ctrl+Enter must NOT steer.
    fireEvent.change(textarea, { target: { value: "/plan" } });
    fireEvent.keyDown(textarea, { key: "Enter", ctrlKey: true });
    expect(client.steerTurn).not.toHaveBeenCalled();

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
