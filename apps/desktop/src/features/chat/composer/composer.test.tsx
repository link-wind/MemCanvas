import { useState } from "react";
import { BotDefaultsFields, type BotDefaults } from "../../bots/BotDefaultsFields";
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
    status: "ready",
    catalog_epoch: 1, revision: 1,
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
    source: "live",
    status: "ready",
    catalog_epoch: 1, revision: 1,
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
    const effortBtn = await screen.findByRole("button", { name: "思考深度" });
    expect(effortBtn).toHaveTextContent("中");
    fireEvent.click(effortBtn);
    fireEvent.click(await screen.findByRole("menuitemradio", { name: "高" }));
    await waitFor(() =>
      expect(client.updateSession).toHaveBeenCalledWith(
        baseSession.id,
        expect.objectContaining({ executor: "codex", model: "gpt-5.4", reasoning_effort: "high" }),
      ),
    );
    expect(document.activeElement).toBe(textarea);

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
    const claude = screen.getByRole("button", { name: "Claude Code" });
    expect(claude).toHaveAttribute("data-dim", "false");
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
    await screen.findByRole("button", { name: "思考深度" });
    const bar = container.querySelector(".chat-bar")!;

    // Fresh session hides empty context ring (Subtraction #2).
    expect(screen.queryByRole("button", { name: "上下文用量" })).toBeNull();

    triggerWidth(720);
    expect(bar.getAttribute("data-compact")).toBe("false");
    expect(screen.getByRole("button", { name: "更多选项" })).toBeVisible();
    expect(screen.getByRole("button", { name: "引用文件或节点" })).toBeVisible();
    expect(screen.getByRole("button", { name: "权限" })).toBeVisible();
    expect(screen.getByRole("button", { name: "思考深度" })).toBeVisible();

    triggerWidth(390);
    expect(bar.getAttribute("data-compact")).toBe("true");
    expect(screen.getByRole("button", { name: "更多选项" })).toBeVisible();
    expect(screen.getByRole("button", { name: /^选择模型，Codex/ })).toBeVisible();
    expect(screen.getByRole("button", { name: "运行" })).toBeVisible();

    triggerWidth(320);
    expect(bar.getAttribute("data-compact")).toBe("true");
    const moreBtn = screen.getByRole("button", { name: "更多选项" });
    fireEvent.click(moreBtn);
    expect(screen.getByRole("button", { name: "引用文件或节点" })).toBeVisible();
    expect(screen.getByRole("button", { name: "权限" })).toBeVisible();
    expect(screen.getByRole("button", { name: "思考深度" })).toBeVisible();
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

describe("CLI model defaults", () => {
  it("keeps an implicit model when changing just the effort", async () => {
    const client = setupWorkspace();
    const session = { ...baseSession, model: "", reasoning_effort: null };
    useAgentThreadsStore.setState({ sessionsById: { [session.id]: session } });
    render(<ThreadComposer session={session} compact />);
    fireEvent.click(await screen.findByRole("button", { name: "思考深度" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "高" }));
    await waitFor(() => expect(client.updateSession).toHaveBeenCalledWith(
      session.id, expect.objectContaining({ model: "", reasoning_effort: "high" }),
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
    fireEvent.change(screen.getByRole("textbox", { name: "任务描述" }), { target: { value: "hello" } });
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
    fireEvent.click(await screen.findByRole("menuitemradio", { name: "沿用 CLI 默认" }));
    expect(field).toHaveValue("");
    expect(screen.getByRole("button", { name: "默认推理力度" })).toBeVisible();
  });

  it("resolves Claude configured_model via resolved_model when following CLI default", async () => {
    const claudeEntry: AgentModelCatalogEntry = {
      agent_id: "claude",
      available: true,
      status: "ready",
      source: "live",
      stale: false,
      catalog_epoch: 1,
      revision: 1,
      configured_model: "claude-opus-5-5",
      configured_effort: "medium",
      supports_custom_model: true,
      updated_at: null,
      error: null,
      models: [
        {
          id: "opus",
          label: "Opus 5.5",
          description: null,
          is_default: true,
          detail: "opus → claude-opus-5-5",
          is_legacy: false,
          resolved_model: "claude-opus-5-5",
          efforts: ["low", "medium", "high", "max"],
          effort_options: ["low", "medium", "high", "max"].map((v) => ({ value: v, description: null })),
          default_effort: null,
        },
        {
          id: "sonnet",
          label: "Opus 5.5",
          description: null,
          is_default: false,
          detail: "sonnet → claude-opus-5-5",
          is_legacy: false,
          resolved_model: "claude-opus-5-5",
          efforts: ["low", "medium", "high", "max"],
          effort_options: ["low", "medium", "high", "max"].map((v) => ({ value: v, description: null })),
          default_effort: null,
        },
      ],
    };
    setupWorkspace({ getCodingCatalog: vi.fn().mockResolvedValue([claudeEntry]) });
    const session = { ...baseSession, executor: "claude" as const, model: "", reasoning_effort: null };
    useAgentThreadsStore.setState({ sessionsById: { [session.id]: session } });
    render(<ThreadComposer session={session} compact />);
    expect(await screen.findByRole("button", { name: "思考深度" })).toHaveTextContent("中");
    fireEvent.click(screen.getByRole("button", { name: /^选择模型，Claude Code，Opus 5.5，跟随 CLI 默认/ }));
    expect(screen.getByText("opus → claude-opus-5-5")).toBeVisible();
    expect(screen.getByText("sonnet → claude-opus-5-5")).toBeVisible();
  });
});

describe("v0.63 composer catalog", () => {
  const button = (name: string | RegExp) => screen.getByRole("button", { name });
  const field = () => screen.getByRole("textbox", { name: "任务描述" });
  const radio = (name: string) => screen.getByRole("menuitemradio", { name });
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

  it("keeps the selected legacy row visible and resets incompatible effort without upgrading", async () => {
    const [main, old] = catalogEntries[0].models;
    const client = await mount({ models: [
      { ...main, efforts: ["high"], default_effort: "high" }, { ...old, is_legacy: true },
      { ...old, id: "prior", label: "Prior", is_legacy: true },
    ] }, old.id, "low");
    const trigger = button(/^选择模型，Codex，GPT-5.3 Codex$/);
    expect(trigger).toHaveTextContent(/^GPT-5.3 Codex$/);
    expect(trigger.title).toBe(trigger.getAttribute("aria-label"));
    fireEvent.click(trigger);
    expect(button("GPT-5.3 Codex")).toHaveAttribute("aria-pressed", "true");
    expect(button("更多模型 (1)")).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Prior")).toBeNull();
    const search = screen.getByLabelText("搜索模型");
    fireEvent.change(search, { target: { value: "prior" } });
    expect(button("Prior")).toBeVisible();
    fireEvent.change(search, { target: { value: "" } });
    fireEvent.click(button("GPT-5.4"));
    await waitFor(() => expect(client.updateSession).toHaveBeenCalledWith(
      baseSession.id, { executor: "codex", model: main.id, reasoning_effort: null },
    ));
  });

  it("shows historical IDs and submits a trimmed custom ID on Enter even with matches elsewhere", async () => {
    const client = await mount({}, "my/old");
    fireEvent.click(button(/^选择模型/));
    expect(button("my/old")).toHaveAttribute("aria-pressed", "true");
    const search = screen.getByLabelText("搜索模型");
    fireEvent.change(search, { target: { value: "  sonnet  " } });
    fireEvent.keyDown(search, { key: "Enter" });
    await waitFor(() => expect(client.updateSession).toHaveBeenCalledWith(
      baseSession.id, { executor: "codex", model: "sonnet", reasoning_effort: null },
    ));
  });

  it.each(["loading", "signed_out", "error"] as const)("shows %s without guessed models", async status => {
    const client = await mount({ status, models: [], source: "unavailable" });
    const trigger = button(/^选择模型/);
    expect(trigger).toHaveTextContent(status === "loading" ? "加载模型…" : "CLI 默认");
    fireEvent.click(trigger);
    expect(screen.queryByText("GPT-5.4")).toBeNull();
    expect(button("跟随 CLI 默认")).toHaveAttribute("aria-pressed", "true");
    if (status === "loading") {
      expect(screen.getByRole("status").querySelectorAll("i")).toHaveLength(3);
      await waitFor(() => expect(client.getCodingCatalog).toHaveBeenCalledWith({ agent: "codex", waitMs: 2500 }));
    } else {
      if (status === "signed_out") expect(screen.getByText("codex login")).toBeVisible();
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
    expect(button("跟随 CLI 默认")).toBeEnabled();
  });

  it("shows stale listings with retry and never exposes raw error details", async () => {
    await mount({ status: "error", source: "cached", stale: true, error: "probe_failed" });
    fireEvent.click(button(/^选择模型/));
    expect(button("GPT-5.4")).toBeVisible();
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
    expect(button("思考深度")).toHaveAttribute("aria-expanded", "false");
  });

  it("navigates structured efforts, preserves unknown labels, and clears only the effort", async () => {
    const efforts = ["off", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent", "custom"];
    const client = await mount({ models: [{
      ...catalogEntries[0].models[0], efforts, effort_options: efforts.map(value => ({ value, description: "CLI hint" })),
    }] }, "", "high");
    fireEvent.keyDown(field(), { key: "E", ctrlKey: true, shiftKey: true });
    expect(radio("高")).toHaveFocus();
    expect(radio("高")).toHaveTextContent("深度分析，适合复杂推理与编码");
    expect(radio("custom")).toHaveTextContent("CLI hint");
    expect(radio("极致").querySelectorAll("rect")).toHaveLength(4);
    const key = (key: string) => fireEvent.keyDown(document.activeElement!, { key });
    key("ArrowDown");
    expect(radio("超高")).toHaveFocus();
    key("End");
    expect(radio("custom")).toHaveFocus();
    key("ArrowUp");
    expect(radio("持久")).toHaveFocus();
    key("Escape");
    expect(field()).toHaveFocus();
    fireEvent.click(button("思考深度"));
    expect(radio("高")).toHaveFocus();
    key("Home");
    expect(radio("跟随 CLI")).toHaveFocus();
    key(" ");
    await waitFor(() => expect(field()).toHaveFocus());
    expect(client.updateSession).toHaveBeenCalledWith(baseSession.id, {
      executor: "codex", model: "", reasoning_effort: null,
    });
    fireEvent.click(button("思考深度"));
    expect(radio("跟随 CLI")).toHaveFocus();
    key("ArrowDown");
    key("Enter");
    await waitFor(() => expect(client.updateSession).toHaveBeenLastCalledWith(
      baseSession.id, { executor: "codex", model: "", reasoning_effort: "off" },
    ));
  });
});
