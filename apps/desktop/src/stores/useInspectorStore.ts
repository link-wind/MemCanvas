import { create } from "zustand";

import type {
  AgentRunRecord,
  AgentRunResult,
  AgentStreamEvent,
  CodingAgentId,
  CodingAgentInfo,
  CodingPermissionMode,
  CodingSummary,
  CodingTransport,
  CompiledContextResponse,
  CompositionFinding,
  PendingApprovalItem,
  PendingQuestionItem,
  ResolvedSourceRef,
} from "../api/types";
import type { ApprovalDraftEdits } from "../features/canvas/approvalPreview";
import { useAgentThreadsStore, type LiveStep } from "./useAgentThreadsStore";
import { useCanvasStore } from "./useCanvasStore";
import { useWorkspaceStore } from "./useWorkspaceStore";

export type { LiveStep } from "./useAgentThreadsStore";
export type RightPanelMode = "auto" | "agent" | "context";
export type AgentPermissionMode = CodingPermissionMode;
export function codingRunOptions(
  agent: CodingAgentInfo | undefined,
  transport: CodingTransport,
  requestedPermission: CodingPermissionMode,
) {
  const effectiveTransport = agent?.supports_app_server && (transport === "auto" || transport === "app-server")
    ? "app-server"
    : agent?.supports_acp && transport === "acp" ? "acp" : "stream-json";
  const permissions = effectiveTransport === "acp"
    ? agent?.acp_supported_permissions ?? []
    : agent?.supported_permissions ?? [];
  const permission = permissions.includes(requestedPermission)
    ? requestedPermission
    : permissions.includes("ask") ? "ask" : "auto";
  const supportsModel = effectiveTransport === "acp"
    ? agent?.acp_supports_model_override
    : agent?.supports_model_override;
  return { transport: effectiveTransport, permissions, permission, supportsModel } as const;
}

type CopilotMode = "architect" | "code";
interface RunScope {
  workspaceDir: string | null;
  canvasId: string;
  canvasTitle: string;
  mode: CopilotMode;
  runId: string | null;
  restored?: boolean;
}

const MUTATING_TOOLS = [
  "mutate_graph",
  "create_canvas",
  "upsert_node",
  "link_nodes",
  "pack_canvas",
  "import_capsule",
  "compact_subcanvas",
  "delete_canvas",
  "attach_artifact",
];

let inspectorRequest = 0;
let runHistoryRequestSeq = 0;

const DEFAULT_WORKING_BUDGET = 2400;

interface InspectorState {
  rightPanelMode: RightPanelMode;
  // Source preview
  resolvedSource: ResolvedSourceRef | null;
  // Agent streaming + HITL + persisted history
  agentPrompt: string;
  activeRunPrompt: string;
  agentRunning: boolean;
  runScope: RunScope | null;
  permissionMode: AgentPermissionMode;
  copilotMode: CopilotMode;
  selectedCodingAgent: CodingAgentId;
  codingTransport: CodingTransport;
  executionLocation: "direct" | "worktree";
  codingPermissionMode: CodingPermissionMode;
  codingModel: string;
  allowDangerousAuto: boolean;
  focusedCodingNodeId: string | null;
  liveCodingSummary: CodingSummary | null;
  streamingText: string;
  streamingReasoning: string;
  liveSteps: LiveStep[];
  pendingApproval: PendingApprovalItem | null;
  approvalDraftEdits: ApprovalDraftEdits | null;
  pendingQuestion: PendingQuestionItem | null;
  draftMode: boolean;
  historySinceByCanvas: Record<string, string>;
  sessionByCanvas: Record<string, string>;
  runHistory: AgentRunRecord[];
  activeRunIndex: number;
  // Context Inspector preview state (transient, never mutates persisted canvas state)
  compileQuery: string;
  compileBudget: number;
  compileLoading: boolean;
  compileError: string | null;
  compileResult: CompiledContextResponse | null;
  compileCanvasId: string | null;
  compileWorkingRev: number | null;
  l3ReviewLoading: boolean;
  l3Findings: CompositionFinding[];

  setRightPanelMode: (mode: RightPanelMode) => void;
  setCompileQuery: (query: string) => void;
  setCompileBudget: (budget: number) => void;
  runContextCompile: (opts?: { useCache?: boolean }) => Promise<void>;
  runSemanticCompositionReview: () => Promise<void>;
  clearContextCompile: () => void;
  askAgentAboutNode: (nodeTitle: string, nodeId: string) => void;
  sendNodeToCodeAgent: (nodeTitle: string, nodeId: string) => void;
  prepareAgentSyncPrompt: (prompt: string) => void;
  startNewAgentDraft: () => void;
  setAgentPrompt: (prompt: string) => void;
  setPermissionMode: (mode: AgentPermissionMode) => void;
  setCodingPermissionMode: (mode: CodingPermissionMode) => void;
  setCopilotMode: (mode: CopilotMode) => void;
  setSelectedCodingAgent: (agent: CodingAgentId) => void;
  setCodingTransport: (transport: CodingTransport) => void;
  setCodingModel: (model: string) => void;
  setAllowDangerousAuto: (allow: boolean) => void;
  setActiveRunIndex: (index: number) => void;
  resetForContextSwitch: (opts?: { clearCorpus?: boolean }) => void;
  clearCanvasSession: () => void;

  resolveSourceRef: (sourceRef: string) => Promise<void>;
  uploadWorkspaceArtifact: (file: File) => Promise<{
    uri: string;
    title: string;
    type: "image" | "html" | "code_ref" | "repo" | "url" | "doc";
    mime_type: string;
    sha256: string;
  } | null>;
  loadCanvasRuns: (canvasId: string, terminalRecord?: AgentRunRecord) => Promise<void>;
  runAgent: (opts?: { maxSteps?: number }) => Promise<void>;
  cancelActiveRun: () => Promise<void>;
  respondApproval: (
    approved: boolean,
    reason?: string,
    approveAllInRun?: boolean
  ) => Promise<void>;
  setApprovalDraftEdits: (edits: ApprovalDraftEdits | null) => void;
  answerQuestion: (
    answers: Array<{ question: string; selected: string[]; other_text?: string }>,
    skipped?: boolean
  ) => Promise<void>;
}

export const useInspectorStore = create<InspectorState>((set, get) => ({
  rightPanelMode: "auto",

  resolvedSource: null,

  agentPrompt: "",
  activeRunPrompt: "",
  agentRunning: false,
  runScope: null,
  permissionMode: "ask",
  copilotMode: "architect",
  selectedCodingAgent: "codex",
  codingTransport: "auto",
  executionLocation: "direct",
  codingPermissionMode: "ask",
  codingModel: "",
  allowDangerousAuto: false,
  focusedCodingNodeId: null,
  liveCodingSummary: null,
  streamingText: "",
  streamingReasoning: "",
  liveSteps: [],
  pendingApproval: null,
  approvalDraftEdits: null,
  pendingQuestion: null,
  draftMode: false,
  historySinceByCanvas: {},
  sessionByCanvas: {},
  runHistory: [],
  activeRunIndex: 0,
  compileQuery: "",
  compileBudget: DEFAULT_WORKING_BUDGET,
  compileLoading: false,
  compileError: null,
  compileResult: null,
  compileCanvasId: null,
  compileWorkingRev: null,
  l3ReviewLoading: false,
  l3Findings: [],

  setRightPanelMode: (rightPanelMode) => {
    if (rightPanelMode !== "context") {
      useCanvasStore.getState().clearActiveCompileHighlight();
    }
    set({ rightPanelMode });
  },

  setCompileQuery: (compileQuery) => set({ compileQuery }),
  setCompileBudget: (compileBudget) =>
    set({ compileBudget: Math.max(200, Math.min(32000, Math.round(compileBudget))) }),

  clearContextCompile: () => {
    useCanvasStore.getState().clearActiveCompileHighlight();
    set({
      compileResult: null,
      compileCanvasId: null,
      compileWorkingRev: null,
      compileError: null,
      l3Findings: [],
    });
  },

  runContextCompile: async (opts) => {
    const { client } = useWorkspaceStore.getState();
    const { activeCanvasId, detail, setActiveCompileHighlight } = useCanvasStore.getState();
    if (!client || !activeCanvasId || !detail) return;
    const query = get().compileQuery;
    const tokenBudget = get().compileBudget;
    set({ compileLoading: true, compileError: null });
    try {
      const res = await client.compileCanvasContext(activeCanvasId, {
        query,
        token_budget: tokenBudget,
        enable_edges: true,
        enable_expansion_hints: true,
        enable_semantic: true,
        use_cache: opts?.useCache ?? true,
      });
      const includedIds = res.included_refs
        .map((ref) => ref.split(":")[1])
        .filter((id): id is string => Boolean(id));
      const omittedIds = res.omitted_refs
        .map((ref) => ref.split(":")[1])
        .filter((id): id is string => Boolean(id));
      const hintCapsuleNodeIds = res.expansion_hints
        .map((h) => h.capsule_node_id)
        .filter((id): id is string => Boolean(id));
      set({
        compileLoading: false,
        compileResult: res,
        compileCanvasId: activeCanvasId,
        compileWorkingRev: detail.canvas.working_rev,
        l3Findings: [],
      });
      setActiveCompileHighlight({
        canvasId: activeCanvasId,
        includedIds,
        omittedIds,
        hintCapsuleNodeIds,
      });
    } catch (err) {
      set({
        compileLoading: false,
        compileError: err instanceof Error ? err.message : String(err),
      });
    }
  },

  runSemanticCompositionReview: async () => {
    const { client, pushToast, locale } = useWorkspaceStore.getState();
    const { activeCanvasId } = useCanvasStore.getState();
    if (!client || !activeCanvasId) return;
    const agent = get().selectedCodingAgent;
    if (agent !== "codex" && agent !== "claude") {
      pushToast(locale === "zh" ? "请先选择 Codex 或 Claude Code 复核" : "Select Codex or Claude Code for this review", "error");
      return;
    }
    set({ l3ReviewLoading: true });
    try {
      const res = await client.validateCanvasComposition(activeCanvasId, {
        enable_semantic_review: true,
        coding_agent: agent,
      });
      const l3Only = res.findings.filter((f) => f.tier === "L3");
      set({ l3ReviewLoading: false, l3Findings: l3Only });
      pushToast(
        l3Only.length > 0
          ? locale === "zh"
            ? `L3 语义复核发现 ${l3Only.length} 项跨胶囊冲突`
            : `L3 review found ${l3Only.length} semantic contract conflict(s)`
          : locale === "zh"
            ? "L3 语义复核完成：未发现隐含跨胶囊冲突"
            : "L3 review complete: no implicit cross-capsule conflicts",
        l3Only.length > 0 ? "info" : "success"
      );
    } catch (err) {
      set({ l3ReviewLoading: false });
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  askAgentAboutNode: (nodeTitle, nodeId) => {
    if (get().agentRunning) return;
    const { locale, setRightSidebarOpen } = useWorkspaceStore.getState();
    const prefix =
      locale === "zh"
        ? `请围绕「${nodeTitle}」(${nodeId}) `
        : `Focusing on "${nodeTitle}" (${nodeId}), `;
    set((state) => ({
      rightPanelMode: "agent",
      copilotMode: "architect",
      draftMode: true,
      focusedCodingNodeId: null,
      allowDangerousAuto: false,
      agentPrompt: state.copilotMode === "architect" && state.agentPrompt.trim() ? state.agentPrompt : prefix,
    }));
    setRightSidebarOpen(true);
  },

  sendNodeToCodeAgent: (nodeTitle, nodeId) => {
    if (get().agentRunning) return;
    const { locale, setRightSidebarOpen } = useWorkspaceStore.getState();
    set({
      rightPanelMode: "agent",
      copilotMode: "code",
      draftMode: true,
      allowDangerousAuto: false,
      focusedCodingNodeId: nodeId,
      agentPrompt: locale === "zh"
        ? `请实现或修复「${nodeTitle}」，遵循节点契约并验证改动。`
        : `Implement or fix "${nodeTitle}". Follow its contracts and verify the changes.`,
    });
    setRightSidebarOpen(true);
  },

  prepareAgentSyncPrompt: (agentPrompt) => {
    set({
      rightPanelMode: "agent",
      copilotMode: "architect",
      draftMode: true,
      permissionMode: "ask",
      allowDangerousAuto: false,
      focusedCodingNodeId: null,
      agentPrompt,
    });
    useWorkspaceStore.getState().setRightSidebarOpen(true);
  },

  startNewAgentDraft: () => {
    const activeCanvasId = useCanvasStore.getState().activeCanvasId;
    const { pushToast, locale } = useWorkspaceStore.getState();
    const nowIso = new Date().toISOString();
    set((state) => ({
      draftMode: true,
      agentPrompt: "",
      focusedCodingNodeId: null,
      liveCodingSummary: null,
      sessionByCanvas: activeCanvasId ? { ...state.sessionByCanvas, [activeCanvasId]: "" } : state.sessionByCanvas,
      historySinceByCanvas: activeCanvasId
        ? { ...state.historySinceByCanvas, [activeCanvasId]: nowIso }
        : state.historySinceByCanvas,
    }));
    pushToast(locale === "zh" ? "已开启新对话" : "Started fresh conversation", "info");
  },

  setAgentPrompt: (agentPrompt) => set({ agentPrompt }),
  setPermissionMode: (permissionMode) => set({ permissionMode }),
  setCodingPermissionMode: (codingPermissionMode) => set({
    codingPermissionMode,
    allowDangerousAuto: false,
  }),
  setCopilotMode: (copilotMode) => {
    if (get().agentRunning || get().copilotMode === copilotMode) return;
    set({ copilotMode, allowDangerousAuto: false });
  },
  setSelectedCodingAgent: (selectedCodingAgent) => {
    if (get().selectedCodingAgent !== selectedCodingAgent) {
      set({ selectedCodingAgent, codingTransport: "auto", codingModel: "", allowDangerousAuto: false });
    }
  },
  setCodingTransport: (codingTransport) => set({ codingTransport, allowDangerousAuto: false }),
  setCodingModel: (codingModel) => set({ codingModel }),
  setAllowDangerousAuto: (allowDangerousAuto) => set({
    allowDangerousAuto,
  }),
  setActiveRunIndex: (activeRunIndex) => {
    const record = get().runHistory[activeRunIndex];
    if (!record) return;
    const copilotMode = record.mode ?? (record.result.coding_summary || record.result.cost.coding_summary ? "code" : "architect");
    get().setCopilotMode(copilotMode);
    set({ activeRunIndex, draftMode: false, liveCodingSummary: null });
  },

  clearCanvasSession: () => {
    if (get().agentRunning) return;
    runHistoryRequestSeq += 1;
    set({
      resolvedSource: null,
      focusedCodingNodeId: null,
      liveCodingSummary: null,
      allowDangerousAuto: false,
      runHistory: [],
      activeRunIndex: 0,
      streamingText: "",
      streamingReasoning: "",
      liveSteps: [],
      pendingApproval: null,
      approvalDraftEdits: null,
      pendingQuestion: null,
    });
  },

  resetForContextSwitch: (opts) => {
    inspectorRequest++;
    useAgentThreadsStore.getState().reset();
    set({
      agentRunning: false,
      runScope: null,
      activeRunPrompt: "",
      agentPrompt: "",
      draftMode: false,
      ...(opts?.clearCorpus ? { historySinceByCanvas: {}, sessionByCanvas: {} } : {}),
    });
    get().clearCanvasSession();
  },

  resolveSourceRef: async (sourceRef) => {
    const { client, workspace, pushToast, setLeftSidebarOpen, setLeftTab } = useWorkspaceStore.getState();
    if (!client) return;
    try {
      const resolved = await client.resolveSourceRef(sourceRef);
      const current = useWorkspaceStore.getState();
      if (current.client !== client || current.workspace?.workspace_dir !== workspace?.workspace_dir) return;
      set({ resolvedSource: resolved });
      setLeftTab("assets");
      setLeftSidebarOpen(true);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  uploadWorkspaceArtifact: async (file) => {
    const { client, refreshWorkspaceLists, pushToast } = useWorkspaceStore.getState();
    if (!client) return null;
    try {
      const res = await client.uploadArtifact(file);
      await refreshWorkspaceLists();
      pushToast(`${res.title}`, "success");
      return res;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return null;
    }
  },

  loadCanvasRuns: async (canvasId, terminalRecord) => {
    const { client, workspace } = useWorkspaceStore.getState();
    if (!client || !canvasId) return;
    const seq = ++runHistoryRequestSeq;
    try {
      const rows = await client.listAgentRuns(canvasId, 15);
      const currentWorkspace = useWorkspaceStore.getState();
      if (
        seq !== runHistoryRequestSeq ||
        currentWorkspace.client !== client ||
        currentWorkspace.workspace?.workspace_dir !== workspace?.workspace_dir ||
        useCanvasStore.getState().activeCanvasId !== canvasId
      ) return;
      for (const row of rows) {
        if (row.status === "running" && row.session_id) {
          void useAgentThreadsStore.getState().recoverRun(row.id).catch(() => {});
        }
      }
      const history: AgentRunRecord[] = rows.map((r) => ({
        id: r.id,
        createdAt: new Date(r.created_at).toLocaleTimeString(),
        prompt: r.prompt,
        model: r.model,
        status: r.status,
        mode: r.config?.mode === "code" || r.cost?.coding_summary ? "code" : "architect",
        result: {
          task_id: r.id,
          backend_name: "memcanvas",
          final_answer: r.final_answer,
          steps_taken: r.steps_taken,
          terminated_reason: r.terminated_reason,
          cost: {
            llm_calls: r.cost?.llm_calls ?? 0,
            prompt_tokens: r.cost?.prompt_tokens ?? 0,
            completion_tokens: r.cost?.completion_tokens ?? 0,
            cache_hit_tokens: r.cost?.cache_hit_tokens ?? 0,
            tool_calls: r.cost?.tool_calls ?? 0,
            expand_calls: r.cost?.expand_calls ?? 0,
            estimated_cost_usd: r.cost?.estimated_cost_usd ?? 0,
            coding_summary: r.cost?.coding_summary,
          },
          traces: r.traces ?? [],
        },
      }));
      if (terminalRecord && !history.some((item) => item.id === terminalRecord.id)) {
        history.unshift(terminalRecord);
      }
      set((state) => {
        const selected = state.runHistory[state.activeRunIndex];
        return {
          runHistory: history.slice(0, 15),
          activeRunIndex: Math.max(0, history.findIndex((item) => item.id === selected?.id)),
        };
      });
    } catch {
      // Ignore history fetch failures on older servers.
    }
  },

  runAgent: async () => {
    const {
      client, workspace, canvases, repoStatus, codingAgents, locale, pushToast,
      refreshRepoStatus, refreshWorkspaceLists, setRightSidebarOpen,
    } = useWorkspaceStore.getState();
    const activeCanvasId = useCanvasStore.getState().activeCanvasId;
    const draft = get();
    const prompt = draft.agentPrompt.trim();
    if (!client || !activeCanvasId || !prompt || draft.agentRunning) return;

    const isCode = draft.copilotMode === "code" && Boolean(repoStatus?.bound && repoStatus.is_git_repo !== false);
    const zh = locale === "zh";
    const codingAgent = codingAgents.find((agent) => agent.id === draft.selectedCodingAgent);
    if (!codingAgent?.available || (!repoStatus?.is_git_repo &&
      !["codex", "claude"].includes(codingAgent.id))) return;
    const codingOptions = codingRunOptions(codingAgent, isCode ? draft.codingTransport : "auto",
      isCode ? draft.codingPermissionMode : "read-only");
    if (!isCode && !codingOptions.permissions.includes("read-only")) return;
    const codingModel = isCode && codingOptions.supportsModel ? draft.codingModel.trim() : "";
    const focusedNodeId = useCanvasStore.getState().selectedNodeId;
    const model = codingModel || draft.selectedCodingAgent;

    const workspaceDir = workspace?.workspace_dir ?? null;
    const request = ++inspectorRequest;
    const isCurrentRun = () =>
      inspectorRequest === request && useWorkspaceStore.getState().client === client &&
      (useWorkspaceStore.getState().workspace?.workspace_dir ?? null) === workspaceDir;
    const refreshRunCanvas = () =>
      useCanvasStore.getState().activeCanvasId === activeCanvasId
        ? useCanvasStore.getState().refreshActiveCanvas()
        : Promise.resolve();
    runHistoryRequestSeq += 1;
    set({
      agentRunning: true,
      copilotMode: isCode ? "code" : "architect",
      runScope: {
        workspaceDir,
        canvasId: activeCanvasId,
        canvasTitle: canvases.find((canvas) => canvas.id === activeCanvasId)?.title ??
          useCanvasStore.getState().detail?.canvas.title ?? activeCanvasId,
        mode: isCode ? "code" : "architect",
        runId: null,
      },
      activeRunPrompt: prompt,
      agentPrompt: "",
      draftMode: false,
      streamingText: "",
      streamingReasoning: "",
      liveSteps: [],
      pendingApproval: null,
      approvalDraftEdits: null,
      pendingQuestion: null,
      liveCodingSummary: null,
      allowDangerousAuto: false,
    });

    let terminalRecord: AgentRunRecord | undefined;
    let terminalSeen = false;
    const onEvent = (ev: AgentStreamEvent) => {
      const scope = get().runScope;
      if (!isCurrentRun() || !scope || (scope.runId && ev.run_id !== scope.runId)) return;
      const run = useAgentThreadsStore.getState().runsById[ev.run_id];
      if (!scope.runId) {
        set({ runScope: { ...scope, runId: ev.run_id },
          streamingText: run.streamingText, streamingReasoning: run.streamingReasoning, liveSteps: run.liveSteps,
          ...(!isCode && run.sessionId !== run.id
            ? { sessionByCanvas: { ...get().sessionByCanvas, [activeCanvasId]: run.sessionId } } : {}),
        });
      }
      if (ev.event_type === "tool.approval_required" || ev.event_type === "tool.question_required") {
        set({ rightPanelMode: "agent", approvalDraftEdits: null });
        setRightSidebarOpen(true);
      } else if (ev.event_type === "tool.completed") {
        const toolName = String(ev.payload.name ?? "");
        const toolOk = Boolean(ev.payload.ok);
        // Immediately refresh the live canvas as the agent builds nodes/edges or ingests docs.
        if (!isCode && toolOk && (MUTATING_TOOLS.includes(toolName) || toolName === "ingest_arxiv" || toolName === "fetch_webpage")) {
          void Promise.all([refreshWorkspaceLists(), refreshRunCanvas()]).catch(() => {});
        }
      } else if (ev.event_type === "run.completed" || ev.event_type === "run.cancelled" || ev.event_type === "run.failed") {
        terminalSeen = true;
        const result = ev.payload.result as AgentRunResult | undefined;
        const summary = result?.coding_summary ?? result?.cost?.coding_summary ??
          (ev.payload.coding_summary as CodingSummary | undefined);
        if (summary) set({ liveCodingSummary: summary });
        if (result) {
          const record: AgentRunRecord = {
            id: ev.run_id,
            createdAt: new Date().toLocaleTimeString(),
            prompt,
            model,
            mode: isCode ? "code" : "architect",
            status: ev.event_type.slice("run.".length),
            result: summary ? { ...result, coding_summary: summary } : result,
          };
          terminalRecord = record;
          set((state) => ({
            runHistory: [record, ...state.runHistory.filter((r) => r.id !== ev.run_id)].slice(
              0,
              15
            ),
            activeRunIndex: 0,
          }));
        }
        if (ev.event_type === "run.failed") {
          pushToast(String(ev.payload.error ?? (zh ? "运行失败" : "Agent run failed")), "error");
        } else if (ev.event_type === "run.cancelled") {
          pushToast(zh ? "运行已取消" : "Agent run cancelled", "info");
        } else if (isCode) {
          pushToast(zh ? "编码运行已完成" : "Coding run finished", "success");
        } else if (result) {
          pushToast(
            zh
              ? `已完成（${result.steps_taken} 步）`
              : `Completed (${result.steps_taken} steps)`,
            "success"
          );
        }
      }
    };

    try {
      if (isCode) {
        await useAgentThreadsStore.getState().launch(activeCanvasId, "coding", {
          prompt,
          coding_agent: draft.selectedCodingAgent,
          execution_location: draft.executionLocation,
          transport: codingOptions.transport,
          model: codingModel || undefined,
          permission_mode: codingOptions.permission,
          allow_dangerous_auto: Boolean(
            codingOptions.transport !== "app-server" && codingAgent?.supports_dangerous_auto && codingOptions.permission === "auto" && draft.allowDangerousAuto
          ),
          focused_node_id: draft.focusedCodingNodeId ?? focusedNodeId,
          working_budget: DEFAULT_WORKING_BUDGET,
        }, onEvent);
      } else {
        await useAgentThreadsStore.getState().launch(activeCanvasId, "coding", {
          prompt,
          coding_agent: draft.selectedCodingAgent,
          transport: codingOptions.transport,
          working_budget: DEFAULT_WORKING_BUDGET,
          permission_mode: "read-only",
          execution_location: "direct",
          focused_node_id: focusedNodeId,
        }, onEvent);
      }
      if (isCurrentRun()) {
        if (get().runScope?.runId && !terminalSeen) {
          pushToast(zh ? "运行连接在完成前断开" : "The run disconnected before it finished.", "error");
        }
        if (isCode) {
          await Promise.all([
            get().loadCanvasRuns(activeCanvasId, terminalRecord),
            ...(useCanvasStore.getState().activeCanvasId === activeCanvasId
              ? [refreshRepoStatus(activeCanvasId), useCanvasStore.getState().refreshLint()]
              : []),
          ]);
        } else {
          await Promise.all([refreshWorkspaceLists(), refreshRunCanvas()]);
        }
      }
    } catch (err) {
      if (isCurrentRun()) {
        if (!get().runScope?.runId && !get().agentPrompt) {
          set({ agentPrompt: prompt, draftMode: true });
        }
        pushToast(err instanceof Error ? err.message : String(err), "error");
      }
    } finally {
      if (isCurrentRun()) {
        const currentCanvasId = useCanvasStore.getState().activeCanvasId;
        const moved = currentCanvasId !== activeCanvasId;
        set({
          agentRunning: false,
          runScope: null,
          pendingApproval: null,
          approvalDraftEdits: null,
          pendingQuestion: null,
          ...(moved ? {
            runHistory: [],
            activeRunIndex: 0,
            liveCodingSummary: null,
            streamingText: "",
            streamingReasoning: "",
            liveSteps: [],
            focusedCodingNodeId: null,
          } : {}),
        });
        if (moved && currentCanvasId) void get().loadCanvasRuns(currentCanvasId);
      }
    }
  },

  cancelActiveRun: async () => {
    const { pushToast, locale, workspace, client } = useWorkspaceStore.getState();
    const request = inspectorRequest;
    const scope = get().runScope;
    if (!client || !scope?.runId || scope.workspaceDir !== (workspace?.workspace_dir ?? null)) return;
    try {
      await client.cancelAgentRun(scope.runId);
      if (request !== inspectorRequest) return;
      pushToast(locale === "zh" ? "正在取消运行…" : "Cancelling run…", "info");
    } catch (err) {
      if (request !== inspectorRequest) return;
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  respondApproval: async (approved, reason = "", approveAllInRun = false) => {
    const { pushToast, locale, workspace, client } = useWorkspaceStore.getState();
    const request = inspectorRequest;
    const { pendingApproval: pending, runScope } = get();
    if (!client || !pending || runScope?.runId !== pending.run_id ||
        runScope.workspaceDir !== (workspace?.workspace_dir ?? null)) return;
    try {
      await useAgentThreadsStore.getState().approve(pending.run_id, {
        approval_id: pending.approval_id,
        approved,
        reason,
        approve_all_in_run: approveAllInRun,
      });
      if (get().pendingApproval === pending) set({ pendingApproval: null, approvalDraftEdits: null });
      if (request !== inspectorRequest) return;
      pushToast(
        approved
          ? approveAllInRun
            ? locale === "zh"
              ? "已批准本轮剩余写入"
              : "Approved all remaining writes"
            : locale === "zh"
              ? `已批准 ${pending.name}`
              : `Approved ${pending.name}`
          : locale === "zh"
            ? `已拒绝 ${pending.name}`
            : `Rejected ${pending.name}`,
        "info"
      );
    } catch (err) {
      if (request !== inspectorRequest) return;
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  setApprovalDraftEdits: (approvalDraftEdits) => set({ approvalDraftEdits }),

  answerQuestion: async (answers, skipped = false) => {
    const { pushToast, locale, workspace, client } = useWorkspaceStore.getState();
    const request = inspectorRequest;
    const { pendingQuestion: pending, runScope } = get();
    if (!client || !pending || runScope?.runId !== pending.run_id ||
        runScope.workspaceDir !== (workspace?.workspace_dir ?? null)) return;
    try {
      await useAgentThreadsStore.getState().answer(pending.run_id, {
        question_id: pending.question_id,
        answers,
        skipped,
      });
      if (get().pendingQuestion === pending) set({ pendingQuestion: null });
      if (request !== inspectorRequest) return;
      pushToast(
        skipped
          ? locale === "zh"
            ? "已跳过，交由 Agent 按推荐项继续"
            : "Skipped — Agent will use recommended default"
          : locale === "zh"
            ? "已提交选择，Agent 继续执行"
            : "Selection submitted",
        "info"
      );
    } catch (err) {
      if (request !== inspectorRequest) return;
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },
}));

useWorkspaceStore.subscribe((state, previous) => {
  const workspaceChanged = state.workspace?.workspace_dir !== previous.workspace?.workspace_dir;
  if ((workspaceChanged || state.client !== previous.client) && previous.workspace) {
    useInspectorStore.getState().resetForContextSwitch({ clearCorpus: true });
  }
  const bindingChanged =
    workspaceChanged ||
    state.workspace?.repo_root !== previous.workspace?.repo_root;
  const agentsChanged = state.codingAgents !== previous.codingAgents;
  const preferredChanged = state.preferredCodingAgent !== previous.preferredCodingAgent;
  if (!bindingChanged && !agentsChanged && !preferredChanged) return;

  useInspectorStore.setState((current) => {
    const selectedAvailable = state.codingAgents.some((agent) => agent.id === current.selectedCodingAgent && agent.available);
    const preferred = state.codingAgents.find((agent) => agent.id === state.preferredCodingAgent && agent.available);
    const firstAvailable = state.codingAgents.find((agent) => agent.available);
    const firstDiscovery = previous.codingAgents.length === 0 && state.codingAgents.length > 0;
    const selectedCodingAgent = selectedAvailable && !bindingChanged && !preferredChanged && !firstDiscovery
      ? current.selectedCodingAgent
      : preferred?.id ?? firstAvailable?.id ?? state.preferredCodingAgent;
    const resetCodingOptions = bindingChanged || selectedCodingAgent !== current.selectedCodingAgent;
    return {
      selectedCodingAgent,
      ...(resetCodingOptions ? {
        executionLocation: "direct" as const, codingModel: "", codingTransport: "auto" as const, allowDangerousAuto: false,
      } : {}),
    };
  });
});

useCanvasStore.subscribe((state, previous) => {
  if (state.activeCanvasId !== previous.activeCanvasId) {
    useInspectorStore.getState().clearCanvasSession();
  }
});

// Project just one run into the existing inspector. Other sessions remain live in the thread store.
type ThreadState = ReturnType<typeof useAgentThreadsStore.getState>;
function projectRun(threads: ThreadState, previous?: ThreadState) {
  const inspector = useInspectorStore.getState();
  const { workspace, canvases, setRightSidebarOpen } = useWorkspaceStore.getState();
  const scope = inspector.runScope;
  if (!scope && useWorkspaceStore.getState().activePage !== "canvas") return;
  const pending = Object.values(threads.inboxById);
  const id = scope?.runId ?? (!inspector.agentRunning ? pending[0]?.run_id : null);
  if (!id) return;
  const run = threads.runsById[id];
  if (!run || (previous && run === previous.runsById[id] && previous.inboxById === threads.inboxById)) return;
  if (scope?.restored && (run.status !== "running" || run.disconnected)) {
    useInspectorStore.setState({ agentRunning: false, runScope: null,
      pendingApproval: null, pendingQuestion: null, approvalDraftEdits: null });
    void inspector.loadCanvasRuns(run.canvasId);
    return;
  }
  if (!scope && (run.status !== "running" || run.disconnected)) return;
  if (!scope) {
    useInspectorStore.setState({
      agentRunning: true, activeRunPrompt: run.prompt, rightPanelMode: "agent",
      runScope: { restored: true, runId: id, canvasId: run.canvasId,
        canvasTitle: canvases.find(c => c.id === run.canvasId)?.title ?? run.canvasId,
        workspaceDir: workspace?.workspace_dir ?? null, mode: run.mode === "coding" ? "code" : "architect" },
    });
    setRightSidebarOpen(true);
  }
  const approval = pending.find(item => item.run_id === id && item.kind === "approval");
  const question = pending.find(item => item.run_id === id && item.kind === "question");
  useInspectorStore.setState({
    pendingApproval: approval?.kind === "approval" ? approval : null,
    pendingQuestion: question?.kind === "question" ? question : null,
    ...(!approval ? { approvalDraftEdits: null } : {}),
    streamingText: run.streamingText, streamingReasoning: run.streamingReasoning, liveSteps: run.liveSteps,
  });
}
useAgentThreadsStore.subscribe(projectRun);
useInspectorStore.subscribe((current, previous) => {
  if (previous.agentRunning && !current.agentRunning) projectRun(useAgentThreadsStore.getState());
});
