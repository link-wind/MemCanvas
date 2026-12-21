import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { PendingDecisionItem, TaskSnapshot, WorkbenchBot } from "../../api/types";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { TaskPlanWorkbench } from "./TaskPlanWorkbench";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { TaskQuestionnaire } from "./TaskQuestionnaire";

const bot: WorkbenchBot = {
  id: "bot_scout",
  canvas_id: "c1",
  name: "Scout",
  role: "Coordinator",
  coordinator: 1,
  archived: 0,
  home_session_id: "sess_home",
};

function makeSnapshot(overrides: Partial<TaskSnapshot> = {}): TaskSnapshot {
  return {
    task: {
      id: "task_1",
      task_number: 1,
      canvas_id: "c1",
      bot_id: "bot_scout",
      source_session_id: "sess_home",
      title: "Reduce startup latency",
      goal: "Reduce startup latency",
      status: "draft",
      active_plan_id: null,
      active_draft_revision: 1,
      references: [],
      created_at: "2026-12-20T00:00:00Z",
      updated_at: "2026-12-20T00:00:00Z",
    },
    drafts: [],
    draft: {
      id: "draft_1",
      task_id: "task_1",
      revision: 1,
      status: "draft",
      title: "Reduce startup latency",
      goal: "Reduce startup latency",
      max_concurrency: 2,
      base_sha: "abc1234567",
      frozen_rev: 0,
      dirty_repo: false,
      items: [
        {
          item_key: "a",
          title: "Check bundle",
          role: "researcher",
          prompt: "Inspect Vite chunks",
          depends_on: [],
          node_refs: [],
          executor: "claude",
          provider: "",
          model: "prior-model",
          max_steps: 32,
          execution_location: "direct",
          permission_mode: "read-only",
          allowed_scope: [],
          hard_path_isolation: false,
          inputs: [],
          acceptance_criteria: ["List eager chunks"],
          expected_handoff: [],
        },
      ],
      authorization: {},
      model_scope: {},
      warnings: [],
      errors: [],
      plan_digest: "digest_0123456789abcdef",
      ready_batch_item_keys: ["a"],
      queued_item_keys: [],
      created_at: "2026-12-20T00:00:00Z",
      updated_at: "2026-12-20T00:00:00Z",
    },
    plan_diff: null,
    active_plan: null,
    items: [],
    attempts: [],
    active_runs: [],
    blocking_reasons: {},
    pending_decisions: [],
    inbox: [],
    pending_decision_count: 0,
    worktree_refs: [],
    event_watermark: 0,
    ...overrides,
  };
}

describe("TaskPlanWorkbench & TaskQuestionnaire", () => {
  beforeEach(() => {
    useAgentThreadsStore.getState().reset();
    useCanvasStore.setState({ detail: null, activeCanvasId: "c1" } as never);
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("shows pre-call authorization scope, plan diff, validation errors and idempotent confirm", async () => {
    const snap = makeSnapshot({
      plan_diff: {
        added_items: ["c"],
        removed_items: [],
        modified_items: ["b"],
        affected_future_items: ["b", "c"],
        unaffected_running_items: ["a"],
      },
    });
    const client = {
      getTaskSnapshot: vi.fn().mockResolvedValue(snap),
      listTaskMessages: vi.fn().mockResolvedValue({ events: [], next_cursor: 0, has_more: false }),
      previewTaskDraftContext: vi.fn().mockResolvedValue({
        task_id: "task_1",
        draft_revision: 1,
        draft_status: "draft",
        authorization_scope: {
          canvas_id: "c1",
          bot: { id: "bot_scout", name: "Scout", role: "" },
          nodes: [],
          files: [],
          bots: [],
          references: [],
          excluded: ["session_logs", "unauthorized_canvases"],
        },
        model_processing_scope: {
          provider: "codex",
          model: "",
          model_id: "",
          classification: "cli",
          endpoint: "/bin/codex",
          endpoint_digest: "d1",
        },
        capabilities: {
          builtin: {
            available: true,
            read_only: true,
            worktree: false,
            mid_run_input: false,
            hard_path_isolation: false,
            scope: "advisory",
          },
        },
        base_sha: "abc1234567",
        dirty_repo: false,
        working_rev: 0,
        context_summary: { goal: snap.task.goal },
        context_digest: "ctx_1",
      }),
      generateTaskDraft: vi.fn().mockResolvedValue({ error: null }),
      confirmTask: vi.fn().mockResolvedValue({ plan_id: "plan_1" }),
    };
    useWorkspaceStore.setState({
      client: client as never,
      codingAgents: [{id:"codex", available:true}] as never,
      pushToast: vi.fn(),
    });

    render(
      <TaskPlanWorkbench
        canvasId="c1"
        bot={bot}
        taskId="task_1"
        zh
        onClose={vi.fn()}
        onCreated={vi.fn()}
        onOpenSession={vi.fn()}
      />,
    );

    await waitFor(() => expect(screen.getByTestId("plan-diff-banner")).toBeTruthy());
    expect(screen.getByTestId("plan-diff-banner").textContent).toContain("a");
    expect(screen.getByTestId("plan-diff-banner").textContent).toContain("b, c");

    fireEvent.click(screen.getByRole("button", { name: "查看目标与起草设置" }));
    const generate = screen.getByRole("button", { name: /只读起草分工/ }) as HTMLButtonElement;
    expect(generate.disabled).toBe(true);
    const inspect = screen.getByRole("button", { name: /核对授权与模型范围/ });
    fireEvent.click(inspect);
    await waitFor(() => expect(screen.getByTestId("draft-preview-disclosure")).toBeTruthy());
    expect(screen.getByTestId("draft-preview-disclosure").textContent).toContain("session_logs");
    expect(screen.getByTestId("draft-preview-disclosure").textContent).toContain("本机 CLI");
    expect(generate.disabled).toBe(false);
    const model = screen.getByLabelText("起草模型");
    fireEvent.change(model, { target: { value: "other" } });
    expect(screen.queryByTestId("draft-preview-disclosure")).toBeNull();
    fireEvent.change(model, { target: { value: "" } });
    expect(generate.disabled).toBe(true);
    fireEvent.click(inspect);
    await waitFor(() => expect(generate.disabled).toBe(false));
    fireEvent.click(generate);
    await waitFor(() => expect(client.generateTaskDraft).toHaveBeenCalledWith("task_1", {
      coding_agent: "codex", model: "", context_digest: "ctx_1",
    }));
    expect(generate.disabled).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: /确认并启动 1 项/ }));
    await waitFor(() => expect(client.confirmTask).toHaveBeenCalledTimes(1));
    expect(client.confirmTask).toHaveBeenCalledWith(
      "task_1",
      expect.objectContaining({
        draft_revision: 1,
        plan_digest: "digest_0123456789abcdef",
      }),
    );
  });

  it("keeps the chosen route local to the draft and resets worker models when switching executors", async () => {
    const snap = makeSnapshot();
    const client = {
      getTaskSnapshot: vi.fn().mockResolvedValue(snap),
      listTaskMessages: vi.fn().mockResolvedValue({ events: [] }),
      listModels: vi.fn().mockResolvedValue({ provider: "second", models: [{ id: "second-model" }] }),
      editTaskDraft: vi.fn().mockResolvedValue({}),
    };
    useWorkspaceStore.setState({
      client: client as never,
      codingAgents: [{ id: "codex", available: true, supports_model_override: true }] as never,
      pushToast: vi.fn(),
    });
    render(<TaskPlanWorkbench canvasId="c1" bot={bot} taskId="task_1" zh
      onClose={vi.fn()} onCreated={vi.fn()} onOpenSession={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "查看目标与起草设置" }));
    const model = await screen.findByLabelText<HTMLInputElement>("起草模型");
    expect(model.value).toBe("");
    const workerModel = screen.getByLabelText<HTMLInputElement>("执行模型");
    expect(workerModel.value).toBe("prior-model");
    fireEvent.change(screen.getByLabelText("执行器"), { target: { value: "codex" } });
    expect(screen.getByLabelText<HTMLInputElement>("执行模型").value).toBe("");
    expect(screen.queryByLabelText("执行提供商")).toBeNull();
    expect((screen.getByRole("button", { name: /核对授权与模型范围/ }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("协调 Agent"), { target: { value: "claude" } });
    expect(model.value).toBe("");
    expect(client.listModels).not.toHaveBeenCalled();
    expect(useWorkspaceStore.getState().preferredCodingAgent).toBe("codex");
    expect(screen.getByLabelText<HTMLInputElement>("执行模型").value).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "保存草案" }));
    await waitFor(() => expect(client.editTaskDraft).toHaveBeenCalledWith("task_1", expect.objectContaining({
      expected_revision: 1,
      items: [expect.objectContaining({ executor: "codex", model: "", provider: "", permission_mode: "read-only" })],
    })));
  });

  it("keeps local edits but blocks saving across an external draft revision", async () => {
    const snap = makeSnapshot();
    const updated = makeSnapshot({ draft: { ...snap.draft, revision: 2, goal: "New goal" } });
    const client = {
      getTaskSnapshot: vi.fn().mockResolvedValueOnce(snap).mockResolvedValue(updated),
      editTaskDraft: vi.fn(),
    };
    useWorkspaceStore.setState({
      client: client as never, codingAgents: [],
    });
    render(<TaskPlanWorkbench canvasId="c1" bot={bot} taskId="task_1" zh
      onClose={vi.fn()} onCreated={vi.fn()} onOpenSession={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "查看目标与起草设置" }));
    fireEvent.change(screen.getByLabelText("目标描述"), { target: { value: "My edits" } });
    fireEvent.click(screen.getByRole("button", { name: "刷新" }));
    await screen.findByText(/草案已在别处更新/);
    expect(screen.getByLabelText<HTMLTextAreaElement>("目标描述").value).toBe("My edits");
    for (const name of ["保存草案", "取消草案", "退回重拟", "确认并启动 1 项"]) {
      expect(screen.getByRole<HTMLButtonElement>("button", { name }).disabled).toBe(true);
    }
    expect(client.editTaskDraft).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "放弃本地编辑并载入最新草案" }));
    fireEvent.click(screen.getByRole("button", { name: "查看目标与起草设置" }));
    expect(screen.getByLabelText<HTMLTextAreaElement>("目标描述").value).toBe("New goal");
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "保存草案" }).disabled).toBe(false);
  });

  it("does not double-submit a TaskQuestionnaire across remounts", async () => {
    const decision: PendingDecisionItem = {
      id: "dec_1",
      decision_id: "dec_1",
      interaction_id: "dec_1",
      canvas_id: "c1",
      task_id: "task_1",
      plan_id: "plan_1",
      plan_revision: 1,
      item_id: "item_1",
      attempt_id: "att_1",
      run_id: "run_1",
      decision_kind: "question",
      version: 1,
      status: "pending",
      prompt: "Keep manual reconnect?",
      options: ["Yes", "No"],
      blocking_item_ids: ["item_2"],
      source_sender: "att_1",
      created_at: "2026-12-20T00:00:00Z",
      updated_at: "2026-12-20T00:00:00Z",
    };
    let finish!: () => void;
    const resolveTaskDecision = vi.fn().mockImplementation(() =>
      new Promise(resolve => { finish = () => resolve({ ...decision, status: "resolved", version: 2 }); }));
    useWorkspaceStore.setState({
      client: { resolveTaskDecision } as never,
      pushToast: vi.fn(),
    });

    const first = render(<TaskQuestionnaire decision={decision} zh />);
    fireEvent.click(screen.getByRole("radio", { name: "Yes" }));
    fireEvent.click(screen.getByRole("button", { name: "确认决策" }));
    await waitFor(() => expect(resolveTaskDecision).toHaveBeenCalledTimes(1));
    first.unmount();
    const during = render(<TaskQuestionnaire decision={decision} zh />);
    expect(screen.getByRole("status").textContent).toContain("正在提交");
    expect(screen.getByRole("button", { name: "确认决策" })).toBeDisabled();
    finish();
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("不会重复提交"));

    // Remount with stale pre-refresh prop (simulating theme toggle / split view return)
    during.unmount();
    render(<TaskQuestionnaire decision={decision} zh />);
    expect(screen.getByRole("status").textContent).toContain("不会重复提交");
    expect(screen.queryByRole("button", { name: "确认决策" })).toBeNull();
    expect(resolveTaskDecision).toHaveBeenCalledTimes(1);
  });
});
