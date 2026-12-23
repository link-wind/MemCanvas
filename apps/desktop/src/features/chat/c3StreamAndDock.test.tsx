import { ThreadComposer } from "../agents/ThreadComposer";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../../api/client";
import type { AgentInboxItem, QueuedTurnItem, WorkbenchBot } from "../../api/types";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { DeskDialog } from "../bots/DeskDialog";
import { AgentAccounts } from "../settings/AgentAccounts";

import { DockedPromptCard } from "./DockedPromptCard";
import { JumpToLatestButton } from "./JumpToLatestButton";
import { TurnWorkingStatus } from "./TurnWorkingStatus";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
  useAgentThreadsStore.setState(useAgentThreadsStore.getInitialState(), true);
});

describe("C3 stream polish, trays, docked prompt, and multi-CLI controls", () => {
  it("formats stopped/failed turn verdicts and groups repeated tool calls cleanly", () => {
    const startedAt = "2026-01-01T00:00:00Z";
    const run = {
      id: "r-tools",
      runId: "r-tools",
      sessionId: "s1",
      canvasId: "c1",
      status: "completed",
      prompt: "inspect",
      streamingText: "",
      liveSteps: [
        {
          step: 1,
          compiled_tokens: 100,
          expansion_hint_count: 0,
          tool_calls: [
            { name: "read_file", args: {}, ok: true, duration_ms: 120, token_cost: 0 },
            { name: "read_file", args: {}, ok: true, duration_ms: 80, token_cost: 0 },
            { name: "shell", args: {}, ok: false, duration_ms: 400, token_cost: 0 },
          ],
        },
      ],
    } as unknown as NonNullable<Parameters<typeof TurnWorkingStatus>[0]["run"]>;

    const { rerender } = render(
      <TurnWorkingStatus
        zh
        runId="r-tools"
        running={false}
        status="completed"
        startedAt={startedAt}
        finishedAt="2026-01-01T00:00:18Z"
        run={run}
      />,
    );
    const summary = screen.getByRole("button", { name: "已用时 18s" });
    expect(summary).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(summary);
    const btn = screen.getByRole("button", { name: /读取了 2 个文件 · 运行了 shell ✗/ });
    expect(btn).toHaveClass("mc-working-status");
    fireEvent.click(btn);
    expect(screen.getAllByText("read_file")).toHaveLength(2);
    expect(screen.getByText("✗ 400 ms")).toBeVisible();

    rerender(
      <TurnWorkingStatus
        zh
        runId="r-stop"
        running={false}
        status="cancelled"
        startedAt={startedAt}
        finishedAt="2026-01-01T00:00:04Z"
      />,
    );
    expect(screen.getByRole("button", { name: "已停止 · 4s" })).toHaveAttribute("data-status", "cancelled");

    rerender(
      <TurnWorkingStatus
        zh
        runId="r-fail"
        running={false}
        status="failed"
        startedAt={startedAt}
        finishedAt="2026-01-01T00:00:09Z"
      />,
    );
    expect(screen.getByRole("button", { name: "失败 · 9s" })).toHaveAttribute("data-status", "failed");
  });

  it("renders JumpToLatestButton with optional unread count and fires callback", () => {
    const onClick = vi.fn();
    const { rerender } = render(<JumpToLatestButton visible={false} zh onClick={onClick} />);
    expect(screen.queryByRole("button")).toBeNull();

    rerender(<JumpToLatestButton visible zh onClick={onClick} />);
    fireEvent.click(screen.getByRole("button", { name: "回到底部" }));
    expect(onClick).toHaveBeenCalledTimes(1);

    rerender(<JumpToLatestButton visible unread={3} zh onClick={onClick} />);
    expect(screen.getByRole("button", { name: "3 条新消息 · 回到底部" })).toBeVisible();
  });

  it("supports inline edit, send-now/steer-now, and delete in ComposerTrayStack", async () => {
    const item: QueuedTurnItem = {
      id: "q1",
      project_id: "p1",
      canvas_id: "c1",
      session_id: "s1",
      prompt: "下一步跑单测",
      state: "paused",
      coding_agent: "claude",
      model: "claude-sonnet-4-6",
      reasoning_effort: "high",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    };
    const editQueuedTurn = vi.fn().mockResolvedValue({ ...item, prompt: "下一步跑全量测试" });
    const sendQueuedTurnNow = vi.fn().mockResolvedValue({ delivered: true, mode: "run", run_id: "r2" });
    const deleteQueuedTurn = vi.fn().mockResolvedValue(item);
    const listQueuedTurns = vi.fn().mockResolvedValue([item]);
    useWorkspaceStore.setState({
      client: {
        editQueuedTurn,
        sendQueuedTurnNow,
        deleteQueuedTurn,
        listQueuedTurns,
      } as unknown as MemCanvasApiClient,
    });
    useAgentThreadsStore.setState({ queueBySession: { s1: [item] } });

    useWorkspaceStore.setState({ locale: "zh" });
    render(<ThreadComposer session={{ id: "s1", canvas_id: "c1", executor: "claude", archived: false,
      title: "demo", model: "", bound_node_ids: [], turn_count: 1, updated_at: "" }} />);
    expect(screen.getByText("队列已暂停 · 1")).toBeVisible();
    expect(screen.getByText("下一步跑单测")).toBeVisible();

    // Edit inline and submit via Enter.
    fireEvent.click(screen.getByRole("button", { name: "编辑排队消息" }));
    const input = screen.getByRole("textbox", { name: "编辑排队消息" });
    expect(input).toHaveClass("mc-prompt");
    act(() => { (input as HTMLElement & { editor: import("@tiptap/react").Editor }).editor.commands.setContent("下一步跑全量测试"); });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() =>
      expect(editQueuedTurn).toHaveBeenCalledWith("s1", "q1", { prompt: "下一步跑全量测试" }),
    );

    // Send now while paused/idle dispatches with steer=false.
    fireEvent.click(screen.getByRole("button", { name: "立即发送" }));
    await waitFor(() => expect(sendQueuedTurnNow).toHaveBeenCalledWith("s1", "q1", { steer: false }));

    // Delete item calls deleteQueuedTurn.
    fireEvent.click(screen.getByRole("button", { name: "删除排队消息" }));
    await waitFor(() => expect(deleteQueuedTurn).toHaveBeenCalledWith("s1", "q1"));
  });

  it("collapses and expands DockedPromptCard and restores composer focus when resolved", () => {
    const promptItem: AgentInboxItem = {
      kind: "approval",
      run_id: "r1",
      session_id: "s1",
      canvas_id: "c1",
      approval_id: "a1",
      call_id: "call1",
      name: "git status --short",
      args: {},
    };
    const renderHost = (items: [string, AgentInboxItem][]) => (
      <div className="desk-pane">
        <DockedPromptCard
          items={items}
          zh
          renderItem={(item) => <div>批准卡片：{item.kind === "approval" ? item.name : ""}</div>}
        />
        <div className="desk-compose">
          <div role="textbox" contentEditable aria-label="任务描述" />
        </div>
      </div>
    );

    const { rerender } = render(renderHost([["approval:a1", promptItem]]));
    expect(screen.getByText("批准卡片：git status --short")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "收起查看对话" }));
    expect(screen.queryByText("批准卡片：git status --short")).toBeNull();
    expect(screen.getByText("git status --short")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "展开处理" }));
    expect(screen.getByText("批准卡片：git status --short")).toBeVisible();

    // Resolving all pending prompts returns focus to the composer editor.
    rerender(renderHost([]));
    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "任务描述" }));
  });

  it("dynamically probes Codex/Claude/Gemini accounts and refreshes model catalog", async () => {
    const api = {
      listCodingAgents: vi.fn().mockResolvedValue({
        account_agents: ["codex", "claude", "gemini"],
        agents: [],
        preferred_coding_agent: "codex",
      }),
      getAgentAccount: vi.fn().mockImplementation(async (agent: string) => ({
        status: agent === "gemini" ? "not_installed" : "signed_in",
        email: agent === "codex" ? "dev@example.test" : undefined,
      })),
      getCodingCatalog: vi.fn().mockResolvedValue([
        {
          agent_id: "codex",
          available: true,
          source: "live",
          status: "ready",
          catalog_epoch: 1, revision: 1,
          models: [{ id: "gpt-5.4", label: "GPT-5.4", efforts: ["high"], effort_options: [{ value: "high" }], default_effort: "high", is_default: true }],
          supports_custom_model: true,
          updated_at: "2026-01-01T00:00:00Z",
          error: null,
        },
      ]),
      refreshCodingCatalog: vi.fn().mockResolvedValue([
        {
          agent_id: "codex",
          available: true,
          source: "live",
          status: "ready",
          catalog_epoch: 1, revision: 2,
          models: [
            { id: "gpt-5.4", label: "GPT-5.4", efforts: ["high"], effort_options: [{ value: "high" }], default_effort: "high", is_default: true },
            { id: "gpt-5.3", label: "GPT-5.3", efforts: ["medium"], effort_options: [{ value: "medium" }], is_legacy: true, default_effort: "medium", is_default: false },
          ],
          supports_custom_model: true,
          updated_at: "2026-01-01T00:01:00Z",
          error: null,
        },
      ]),
    };

    render(<AgentAccounts api={api as unknown as MemCanvasApiClient} t={(zh) => zh} configure={vi.fn()} />);
    expect(await screen.findByText("Gemini CLI")).toBeVisible();
    await waitFor(() => expect(api.getAgentAccount).toHaveBeenCalledTimes(3));
    expect(await screen.findByText(/实时目录 · 1 个模型/)).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "刷新模型目录" }));
    await waitFor(() => expect(api.refreshCodingCatalog).toHaveBeenCalledWith("codex"));
    expect(await screen.findByText(/实时目录 · 2 个模型/)).toBeVisible();
  });

  it("saves per-Bot default agent, model, and effort from DeskDialog", async () => {
    const request = vi.fn().mockResolvedValue({ bot_id: "b2" });
    const close = vi.fn();
    const bot: WorkbenchBot = {
      id: "b1",
      canvas_id: "c1",
      home_session_id: "s1",
      name: "Scout",
      role: "",
      coordinator: 1,
      archived: 0,
    };
    useWorkspaceStore.setState({
      preferredCodingAgent: "codex",
      codingAgents: [
        { id: "codex", name: "Codex CLI", available: true, supports_acp: false, supports_stream_json: true, supports_app_server: true },
        { id: "claude", name: "Claude Code", available: true, supports_acp: false, supports_stream_json: true, supports_app_server: false },
      ] as unknown as ReturnType<typeof useWorkspaceStore.getState>["codingAgents"],
      client: {
        getCodingCatalog: vi.fn().mockResolvedValue([
          {
            agent_id: "claude",
            available: true,
            source: "live",
            status: "ready",
            catalog_epoch: 1, revision: 1,
            models: [
              { id: "claude-sonnet-4-6", label: "Claude Sonnet 4.6", efforts: ["medium", "high"], default_effort: "medium", is_default: true },
            ],
            supports_custom_model: true,
            updated_at: null,
            error: null,
          },
        ]),
      } as unknown as MemCanvasApiClient,
    });

    render(
      <DeskDialog
        sheet={{ kind: "create", bot }}
        close={close}
        zh
        sessions={[]}
        independent={[]}
        request={request}
        change={vi.fn()}
        watch={vi.fn()}
        actions={[]}
        startPlan={vi.fn()}
        openSession={vi.fn()}
      />,
    );
    fireEvent.change(screen.getByRole("textbox", { name: "名称" }), { target: { value: "Architect" } });
    fireEvent.click(screen.getByRole("button", { name: "默认执行器" }));
    fireEvent.click(await screen.findByRole("menuitemradio", { name: "Claude Code" }));

    fireEvent.click(await screen.findByRole("button", { name: "默认模型" }));
    fireEvent.click(await screen.findByRole("menuitemradio", { name: "Claude Sonnet 4.6" }));

    fireEvent.click(await screen.findByRole("button", { name: "默认推理力度" }));
    fireEvent.click(await screen.findByRole("menuitemradio", { name: "high" }));

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "保存" }));
    });
    expect(request).toHaveBeenCalledWith(
      expect.objectContaining({
        action: "create",
        name: "Architect",
        default_agent: "claude",
        default_model: "claude-sonnet-4-6",
        default_effort: "high",
      }),
    );
  });
});
