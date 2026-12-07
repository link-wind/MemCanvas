import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { MemCanvasApiClient } from "../../api/client";
import type {
  AgentRunResult,
  AgentStreamEvent,
  CanvasDetailResponse,
  CodingAgentId,
  CodingAgentInfo,
  CodingSummary,
  DriftItem,
  DriftReport,
  ManagedWorktreeItem,
  PersistedAgentRun,
} from "../../api/types";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { AgentRunTab } from "./AgentRunTab";
import { RightInspector } from "./RightInspector";

const canvasId = "project";
const nodeId = "parser";
const runId = "run_code";
const repoRoot = "/projects/example";
const workspace = { workspace_dir: "/work", name: "Work", canvas_count: 1, capsule_count: 0, repo_root: repoRoot };

const detail: CanvasDetailResponse = {
  canvas: {
    id: canvasId, title: "Project", description: "", working_rev: 7, latest_version: 0,
    owner_scope: "human", created_at: "", updated_at: "",
  },
  nodes: [{
    id: nodeId, canvas_id: canvasId, kind: "module", title: "Parser",
    content: "Parse source files", source_ref: null, status: "active", metadata: {},
  }],
  edges: [],
  imports: [],
  imported_capsules: {},
  view_states: [],
};

const agents: CodingAgentInfo[] = ([
  ["claude", "Claude Code"], ["codex", "Codex"], ["agy", "Antigravity"], ["dsh", "DeepSeek Harness"], ["custom", "Custom CLI"],
] as [CodingAgentId, string][]).map(([id, name]) => ({
  id, name, available: id !== "custom", executable: id !== "custom" ? `/bin/${id}` : null,
  version: id !== "custom" ? "1.2.3" : null, supports_stream_json: true, supports_resume: false,
  supports_acp: id === "agy", description: "",
}));

const stale: DriftItem = {
  node_id: nodeId, node_title: "Parser", attachment_id: "parser-ref", title: "Parser source",
  uri: "src/parser.ts", status: "stale", expected_sha256: "before", current_sha256: "after",
  line_start: 1, line_end: 10,
};

const report: DriftReport = {
  canvas_id: canvasId,
  working_rev: 7,
  repo_bound: true,
  has_drift: true,
  stale_items: [stale],
  missing_items: [{ ...stale, attachment_id: "legacy", status: "missing" }],
  untracked_items: [],
  impact: { source_node_ids: [nodeId], affected_node_ids: [], affected_edge_ids: [], affected_canvas_ids: [] },
  tracked_dirty_files: [{ path: stale.uri, status: " M" }],
  untracked_repo_changes: [{ path: "src/token.ts", status: "??" }],
  diff_stat: "src/parser.ts | 4 ++--",
  suggested_sync_prompt: "Propose canvas changes for the parser with human approval.",
};

const worktree: ManagedWorktreeItem = {
  run_id: runId, execution_mode: "worktree", repo_root: repoRoot, workdir: "/work/worktrees/run_code",
  branch: "memcanvas/run_code", base_ref: "HEAD", base_head: "abcdef",
  before_dirty_paths: [], worktree_path: "/work/worktrees/run_code", exists: true, dirty_count: 0, ahead_count: 1,
};

const directSummary: CodingSummary = {
  coding_agent: "codex", execution_mode: "direct", workdir: repoRoot, branch: "main", base_ref: null,
  changed_files: [stale.uri], diff_stat: report.diff_stat, external_session_id: "session_1",
  exit_code: 0, stderr_tail: "", worktree_run_id: null, drift_report: report,
  injected_caveats: [
    { ref: "project:parser", summary: "Preserve input spans." },
    { relation: "qualifies", src_ref: "project:token", dst_ref: "project:parser", rationale: "Keep original source offsets." },
  ],
};
const worktreeSummary: CodingSummary = {
  ...directSummary, workdir: worktree.workdir, branch: worktree.branch, base_ref: worktree.base_ref,
  execution_mode: "worktree", worktree_run_id: runId, drift_report: null,
};
const cost: AgentRunResult["cost"] = {
  llm_calls: 0, prompt_tokens: 0, completion_tokens: 0, cache_hit_tokens: 0, tool_calls: 0, expand_calls: 0, estimated_cost_usd: 0,
};

function historyRow(summary: CodingSummary): PersistedAgentRun {
  return {
    id: runId, canvas_id: canvasId, actor_id: "human", model: "codex", prompt: "Update the parser",
    status: "completed", final_answer: "Parser updated.", steps_taken: 1, terminated_reason: "completed",
    cost: { ...cost, coding_summary: summary }, traces: [], config: { mode: "code" },
    created_at: "2026-12-07T10:00:00Z", finished_at: "2026-12-07T10:01:00Z",
  };
}

function event(event_type: AgentStreamEvent["event_type"], payload: AgentStreamEvent["payload"] = {}): AgentStreamEvent {
  return { event_type, payload, run_id: runId, step: 1, timestamp: "2026-12-07T10:01:00Z" };
}

const gitStatus = {
  bound: true, is_git_repo: true, repo: null, repo_root: repoRoot, branch: "main", head_sha: "",
  dirty_files: [], stale_code_ref_count: 0, missing_code_ref_count: 0,
};

describe("Code Mode Copilot", () => {
  const client = {
    listAgentRuns: vi.fn<MemCanvasApiClient["listAgentRuns"]>(),
    listCodingAgents: vi.fn<MemCanvasApiClient["listCodingAgents"]>(),
    streamCodingAgent: vi.fn<MemCanvasApiClient["streamCodingAgent"]>(),
    streamAgent: vi.fn<MemCanvasApiClient["streamAgent"]>(),
    cancelAgentRun: vi.fn<MemCanvasApiClient["cancelAgentRun"]>(),
    approveAgentTool: vi.fn<MemCanvasApiClient["approveAgentTool"]>(),
    answerAgentQuestion: vi.fn<MemCanvasApiClient["answerAgentQuestion"]>(),
    listWorktrees: vi.fn<MemCanvasApiClient["listWorktrees"]>(),
    cleanupWorktree: vi.fn<MemCanvasApiClient["cleanupWorktree"]>(),
    previewWorktreeMerge: vi.fn<MemCanvasApiClient["previewWorktreeMerge"]>(),
    mergeWorktree: vi.fn<MemCanvasApiClient["mergeWorktree"]>(),
    getCodeSymbols: vi.fn<MemCanvasApiClient["getCodeSymbols"]>(),
    artifactRawUrl: vi.fn((uri: string) => `/api/artifacts/raw/${uri}`),
    syncDrift: vi.fn(),
    getRepoStatus: vi.fn(),
    getCanvasDetail: vi.fn(),
    listCanvasEvents: vi.fn(),
    lintCanvas: vi.fn(),
  };

  beforeEach(() => {
    vi.resetAllMocks();
    client.listAgentRuns.mockResolvedValue([]);
    client.streamCodingAgent.mockResolvedValue(undefined);
    client.listWorktrees.mockResolvedValue({ worktrees: [] });
    client.cleanupWorktree.mockResolvedValue({ run_id: runId, removed: true, branch_deleted: false });
    client.previewWorktreeMerge.mockResolvedValue({
      run_id: runId,
      source_branch: "memcanvas/run_code",
      target_branch: "main",
      can_merge: true,
      can_fast_forward: true,
      has_conflicts: false,
      conflict_files: [],
      commits_ahead: 1,
      commit_subjects: ["Implement parser fix"],
      changed_files: [stale.uri],
      diff_stat: report.diff_stat,
      uncommitted_in_worktree: false,
      worktree_dirty_files: [],
      main_repo_dirty: false,
      main_dirty_files: [],
      blocking_reasons: [],
    });
    client.mergeWorktree.mockResolvedValue({
      run_id: runId,
      merged: true,
      strategy: "ff-only",
      source_branch: "memcanvas/run_code",
      target_branch: "main",
      merge_commit: "1234567890abcdef",
      changed_files: [stale.uri],
      cleaned_up: true,
      branch_deleted: true,
      drift_report: null,
    });
    client.getCodeSymbols.mockResolvedValue({
      repo_bound: true,
      repo_root: repoRoot,
      file_path: stale.uri,
      symbol_name: null,
      matched_symbols: [
        { name: "parseTree", kind: "function", file_path: stale.uri, line_start: 1, line_end: 12, parent: null },
      ],
      direct_imports: [],
      direct_importers: ["src/index.ts"],
      transitive_importers: [],
      affected_files: [stale.uri, "src/index.ts"],
      total_files_indexed: 2,
      total_symbols: 1,
      truncated: false,
    });
    client.cancelAgentRun.mockResolvedValue({ run_id: runId, cancelled: true });
    client.getCanvasDetail.mockResolvedValue(detail);
    client.listCanvasEvents.mockResolvedValue([]);
    client.getRepoStatus.mockResolvedValue(gitStatus);
    client.lintCanvas.mockResolvedValue(null);
    useInspectorStore.setState(useInspectorStore.getInitialState());
    useModalStore.setState(useModalStore.getInitialState());
    useWorkspaceStore.setState({
      ...useWorkspaceStore.getInitialState(),
      client: client as unknown as MemCanvasApiClient,
      workspace, repoStatus: gitStatus, codingAgents: agents, locale: "en", pushToast: vi.fn(),
    });
    useCanvasStore.setState({ ...useCanvasStore.getInitialState(), activeCanvasId: canvasId, detail });
  });

  afterEach(() => {
    cleanup();
    useInspectorStore.getState().resetForContextSwitch();
  });

  it("shows the Architect composer without a mode switch for a non-Git project", () => {
    useWorkspaceStore.setState({ repoStatus: { ...gitStatus, is_git_repo: false } });
    render(<AgentRunTab />);
    expect(screen.queryByRole("tablist", { name: "Copilot mode" })).not.toBeInTheDocument();
    expect(screen.getByRole("textbox")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Safety mode" })).toBeInTheDocument();
    expect(client.listAgentRuns).toHaveBeenCalledWith(canvasId, 15);
  });

  it("keeps an Architect run, its approvals and questions live on a child canvas", async () => {
    const child = { ...detail.canvas, id: "child", title: "Child" };
    useWorkspaceStore.setState({
      canvases: [detail.canvas, child],
      workspace: {
        ...workspace,
        hierarchy_edges: [{
          container_canvas_id: canvasId, source_canvas_id: child.id,
          capsule_id: "cap", source_version: 1, target_node_id: "mounted",
        }],
      },
    });
    client.getCanvasDetail.mockImplementation(async (id) =>
      id === child.id ? { ...detail, canvas: child, nodes: [] } : detail);
    let emit!: Parameters<MemCanvasApiClient["streamAgent"]>[2];
    let streamSignal: AbortSignal | undefined;
    client.streamAgent.mockImplementation((_canvas, _request, onEvent, signal) => {
      emit = onEvent;
      streamSignal = signal;
      return new Promise((resolve) => signal?.addEventListener("abort", () => resolve()));
    });
    render(<RightInspector />);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Map the project" } });
    fireEvent.click(screen.getByRole("button", { name: /^Run$/ }));
    act(() => emit(event("run.started")));
    act(() => emit(event("tool.approval_required", {
      approval_id: "approval", call_id: "tool", name: "upsert_node", args: {},
    })));
    await act(async () => useCanvasStore.getState().selectCanvas(child.id));
    expect(screen.getByText("Run started on Project")).toBeVisible();
    expect(useCanvasStore.getState().breadcrumbs).toEqual([{ id: canvasId, title: "Project" }]);
    expect(streamSignal?.aborted).toBe(false);
    expect(client.cancelAgentRun).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /^Approve$/ }));
    await waitFor(() => expect(client.approveAgentTool).toHaveBeenCalledWith(runId, expect.objectContaining({
      approval_id: "approval", approved: true,
    })));
    act(() => emit(event("tool.question_required", {
      question_id: "question", call_id: "ask", questions: [{ question: "Continue?", options: [{ label: "Yes" }] }],
    })));
    fireEvent.click(screen.getByRole("button", { name: "Skip" }));
    await waitFor(() => expect(client.answerAgentQuestion).toHaveBeenCalledWith(runId, expect.objectContaining({
      question_id: "question", skipped: true,
    })));
    fireEvent.click(screen.getByRole("button", { name: "Return to run canvas" }));
    await waitFor(() => expect(useCanvasStore.getState().detail?.canvas.id).toBe(canvasId));
    expect(streamSignal?.aborted).toBe(false);
  });

  it.each([
    { id: "agy", name: "Antigravity", execution: "Worktree", mode: "worktree", safety: "Auto", permission: "auto" },
    { id: "codex", name: "Codex", execution: "Direct", mode: "direct", safety: "Read-only", permission: "read-only" },
    { id: "claude", name: "Claude Code", execution: "Worktree", mode: "worktree", safety: "Ask", permission: "ask" },
    { id: "dsh", name: "DeepSeek Harness", execution: "Direct", mode: "direct", safety: "Auto", permission: "auto" },
  ])("submits the selected $id CLI and $mode settings to the coding stream", async ({
    id, name, execution, mode, safety, permission,
  }) => {
    useCanvasStore.setState({ selectedNodeId: nodeId });
    render(<AgentRunTab />);
    fireEvent.click(screen.getByRole("tab", { name: "Code" }));
    fireEvent.click(screen.getByRole("button", { name: "Code Agent" }));
    expect(screen.getByRole("menuitemradio", { name: /Custom CLI.*Unavailable/ })).toBeDisabled();
    fireEvent.click(screen.getByRole("menuitemradio", { name: new RegExp(name) }));
    expect(screen.getByTitle("1.2.3")).toBeVisible();

    fireEvent.click(screen.getByRole("tab", { name: execution }));
    fireEvent.click(screen.getByRole("button", { name: "Safety mode" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: safety }));
    fireEvent.click(screen.getByText("Advanced options"));
    const dangerous = screen.queryByRole("checkbox", { name: /bypass permission checks/ });
    if (permission === "auto") expect(dangerous).not.toBeChecked();
    else expect(dangerous).not.toBeInTheDocument();
    if (id === "agy" && dangerous) fireEvent.click(dangerous);
    if (mode === "worktree") fireEvent.change(screen.getByLabelText("Base ref (optional)"), { target: { value: "release" } });
    fireEvent.change(screen.getByLabelText("Model (optional)"), { target: { value: "cli-model" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Coding task" }), { target: { value: "Fix parsing" } });
    fireEvent.click(screen.getByRole("button", { name: "Run" }));

    await waitFor(() => expect(useInspectorStore.getState().agentRunning).toBe(false));
    expect(client.streamCodingAgent).toHaveBeenCalledWith(canvasId, expect.objectContaining({
      prompt: "Fix parsing", coding_agent: id, execution_mode: mode, focused_node_id: nodeId,
      permission_mode: permission, allow_dangerous_auto: id === "agy", model: "cli-model",
      base_ref: mode === "worktree" ? "release" : undefined,
    }), expect.any(Function), expect.any(AbortSignal));
    expect(client.streamAgent).not.toHaveBeenCalled();
    expect(client.lintCanvas).toHaveBeenCalledWith(canvasId);
    expect(client.getRepoStatus).toHaveBeenCalledWith(canvasId);
    expect(client.listWorktrees).toHaveBeenCalled();
    expect(useInspectorStore.getState().allowDangerousAuto).toBe(false);
  });

  it("honors discovery defaults and keeps valid local choices when refreshing", async () => {
    useWorkspaceStore.setState({ codingAgents: [] });
    client.listCodingAgents.mockResolvedValue({
      agents, preferred_coding_agent: "agy", default_execution_mode: "worktree",
    });
    await useWorkspaceStore.getState().refreshCodingAgents();
    expect(useInspectorStore.getState()).toMatchObject({ selectedCodingAgent: "agy", codingExecutionMode: "worktree" });
    useInspectorStore.getState().setSelectedCodingAgent("codex");
    useInspectorStore.getState().setCodingExecutionMode("direct");
    await useWorkspaceStore.getState().refreshCodingAgents();
    expect(useInspectorStore.getState()).toMatchObject({ selectedCodingAgent: "codex", codingExecutionMode: "direct" });

    client.listCodingAgents.mockResolvedValue({
      agents: agents.map((agent) => ({ ...agent, available: agent.id === "dsh" })),
      preferred_coding_agent: "agy", default_execution_mode: "worktree",
    });
    await useWorkspaceStore.getState().refreshCodingAgents();
    expect(useInspectorStore.getState().selectedCodingAgent).toBe("dsh");
  });

  it("opens a code history record, exposes caveats and safely cleans its managed Worktree", async () => {
    useWorkspaceStore.setState({ worktrees: [worktree] });
    client.listAgentRuns.mockResolvedValue([historyRow(worktreeSummary)]);
    render(<AgentRunTab />);

    fireEvent.click(await screen.findByRole("button", { name: "Run history" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: /Update the parser/ }));
    expect(screen.getByRole("tab", { name: "Code" })).toHaveAttribute("aria-selected", "true");

    const card = screen.getByRole("region", { name: "Coding result" });
    expect(within(card).getByText("src/parser.ts")).toBeVisible();
    expect(within(card).getByText(worktree.branch!)).toBeVisible();
    expect(within(card).getByText(worktree.workdir)).toBeVisible();
    expect(within(card).getByText("Exit 0")).toBeVisible();
    fireEvent.click(within(card).getByText("Mandatory caveats (2)"));
    expect(within(card).getByText("Preserve input spans.")).toBeVisible();
    expect(within(card).getByText("Keep original source offsets.")).toBeVisible();
    fireEvent.click(within(card).getByText("Diff stat"));
    expect(within(card).getByText(report.diff_stat)).toBeVisible();

    expect(screen.getByText("Managed Worktrees (1)")).toBeVisible();
    fireEvent.click(within(card).getByRole("button", { name: "Cleanup Worktree" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Cleanup Worktree" })).not.toBeInTheDocument());
    expect(client.cleanupWorktree).toHaveBeenCalledWith(runId, undefined);
    expect(screen.queryByText("Managed Worktrees (1)")).not.toBeInTheDocument();
  });

  it("refreshes SHA-256 at the report revision and drafts the new sync plan in Architect Ask mode", async () => {
    const nextReport = { ...report, working_rev: 8, stale_items: [] };
    client.listAgentRuns.mockResolvedValue([historyRow(directSummary)]);
    client.syncDrift.mockResolvedValueOnce({ refreshed_attachment_count: 1 }).mockResolvedValueOnce(nextReport);
    useInspectorStore.setState({ copilotMode: "code", permissionMode: "auto", allowDangerousAuto: true });
    render(<AgentRunTab />);

    const card = await screen.findByRole("region", { name: "Coding result" });
    expect(within(card).getByText("1 stale · 1 missing · 1 unmounted repo changes")).toBeVisible();
    fireEvent.click(within(card).getByRole("button", { name: "Refresh SHA-256" }));
    await waitFor(() => expect(within(card).getByText("0 stale · 1 missing · 1 unmounted repo changes")).toBeVisible());
    expect(client.syncDrift).toHaveBeenCalledWith(canvasId, {
      action: "refresh_fingerprints", expected_rev: 7, mark_verified: true,
    });
    expect(client.getCanvasDetail).toHaveBeenCalledWith(canvasId);
    expect(client.getRepoStatus).toHaveBeenCalledWith(canvasId);

    fireEvent.click(within(card).getByRole("button", { name: "Ask Architect to Sync" }));
    expect(screen.getByRole("tab", { name: "Architect" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("textbox")).toHaveValue(report.suggested_sync_prompt);
    expect(useInspectorStore.getState()).toMatchObject({
      copilotMode: "architect", permissionMode: "ask", draftMode: true, allowDangerousAuto: false,
    });
  });

  it.each(["cancelled", "failed"] as const)("retains the live coding summary when the run is %s", async (status) => {
    let receive!: (ev: AgentStreamEvent) => void;
    let finish!: () => void;
    client.streamCodingAgent.mockImplementation(async (_canvasId, _body, onEvent) => {
      receive = onEvent;
      onEvent(event("run.started"));
      onEvent(event("step.started"));
      onEvent(event("llm.delta", { content: "Inspecting source.", reasoning: "Checking constraints." }));
      await new Promise<void>((resolve) => { finish = resolve; });
    });
    useInspectorStore.setState({ copilotMode: "code", agentPrompt: "Fix parsing" });
    render(<AgentRunTab />);
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(screen.getByText("Inspecting source.")).toBeVisible();
    expect(useInspectorStore.getState()).toMatchObject({
      runScope: { workspaceDir: workspace.workspace_dir, canvasId, runId },
      streamingReasoning: "Checking constraints.",
    });
    if (status === "cancelled") {
      fireEvent.click(screen.getByRole("button", { name: "Stop" }));
      expect(client.cancelAgentRun).toHaveBeenCalledWith(runId);
    }

    const summary = { ...worktreeSummary, exit_code: status === "cancelled" ? null : 1, stderr_tail: "CLI error details." };
    await act(async () => {
      receive(event(`run.${status}`, {
        ...(status === "failed" ? { error: summary.stderr_tail } : {}),
        result: {
          task_id: runId, backend_name: "codex", final_answer: "", steps_taken: 1,
          terminated_reason: status, traces: [], cost, coding_summary: summary,
        } satisfies AgentRunResult,
      }));
      finish();
    });
    const card = await screen.findByRole("region", { name: "Coding result" });
    if (status === "failed") {
      fireEvent.click(within(card).getByText("CLI error output"));
      expect(within(card).getByText(summary.stderr_tail)).toBeVisible();
    } else {
      expect(within(card).getByText("Cancelled")).toBeVisible();
    }
    expect(useInspectorStore.getState().liveCodingSummary).toEqual(summary);
  });

  it("routes a node quick action to a code draft with an explicit node focus", async () => {
    useCanvasStore.setState({ selectedNodeId: nodeId });
    render(<RightInspector />);
    fireEvent.click(screen.getByRole("button", { name: "Implement with Code Agent" }));
    const prompt = screen.getByRole("textbox", { name: "Coding task" });
    expect(prompt).toHaveValue('Implement or fix "Parser". Follow its contracts and verify the changes.');
    expect(useWorkspaceStore.getState().rightSidebarOpen).toBe(true);
    expect(useInspectorStore.getState()).toMatchObject({
      rightPanelMode: "agent", copilotMode: "code", draftMode: true, focusedCodingNodeId: nodeId,
    });

    act(() => useCanvasStore.setState({ selectedNodeId: null }));
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    await waitFor(() => expect(useInspectorStore.getState().agentRunning).toBe(false));
    expect(client.streamCodingAgent).toHaveBeenCalledWith(canvasId, expect.objectContaining({
      focused_node_id: nodeId, prompt: expect.stringContaining("Parser"),
    }), expect.any(Function), expect.any(AbortSignal));
  });

  it("exposes ACP transport selector for Antigravity and submits transport='acp'", async () => {
    render(<AgentRunTab />);
    fireEvent.click(screen.getByRole("tab", { name: "Code" }));
    fireEvent.click(screen.getByRole("button", { name: "Code Agent" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: /Antigravity/ }));
    fireEvent.click(screen.getByText("Advanced options"));
    fireEvent.click(screen.getByRole("tab", { name: "ACP (JSON-RPC)" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Coding task" }), {
      target: { value: "Verify ACP run" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run" }));

    await waitFor(() =>
      expect(client.streamCodingAgent).toHaveBeenCalledWith(
        canvasId,
        expect.objectContaining({ coding_agent: "agy", transport: "acp" }),
        expect.any(Function),
        expect.any(AbortSignal)
      )
    );
  });

  it("previews and merges a managed worktree into main branch", async () => {
    client.listAgentRuns.mockResolvedValue([historyRow(worktreeSummary)]);
    client.listWorktrees.mockResolvedValue({ worktrees: [worktree] });
    useWorkspaceStore.setState({ worktrees: [worktree] });
    useInspectorStore.setState({ copilotMode: "code" });
    render(<AgentRunTab />);

    const card = await screen.findByRole("region", { name: "Coding result" });
    const previewBtn = within(card).getByRole("button", { name: "Preview & Merge" });
    fireEvent.click(previewBtn);

    expect(await within(card).findByText(/Ready · 1 commits/)).toBeInTheDocument();
    fireEvent.click(within(card).getByRole("button", { name: "Confirm Merge" }));

    await waitFor(() =>
      expect(client.mergeWorktree).toHaveBeenCalledWith(runId, {
        canvas_id: canvasId,
        auto_sync_drift: true,
        strategy: "ff-only",
        cleanup_after: true,
        delete_branch: true,
      })
    );
  });

  it("loads code symbols and callers for a mounted code_ref in NodeInspectorTab", async () => {
    useCanvasStore.setState({
      selectedNodeId: nodeId,
      detail: {
        ...detail,
        nodes: [
          {
            ...detail.nodes[0],
            attachments: [
              { id: "att-1", type: "code_ref", title: "parser.ts", uri: stale.uri },
            ],
          },
        ],
      },
    });
    render(<RightInspector />);
    fireEvent.click(screen.getByRole("button", { name: "Symbols" }));
    expect(await screen.findByText("parseTree")).toBeInTheDocument();
    expect(screen.getByText("src/index.ts")).toBeInTheDocument();
    expect(client.getCodeSymbols).toHaveBeenCalledWith({ file_path: stale.uri });
  });
});
