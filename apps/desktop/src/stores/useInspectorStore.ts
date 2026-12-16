import { create } from "zustand";

import type { MemCanvasApiClient } from "../api/client";
import type {
  AgentQuestionItem,
  AgentRunRecord,
  AgentRunResult,
  AgentStreamEvent,
  AgentTraceToolCall,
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
import { useCanvasStore } from "./useCanvasStore";
import { useWorkspaceStore } from "./useWorkspaceStore";

export type RightPanelMode = "auto" | "agent" | "context";
export type AgentPermissionMode = CodingPermissionMode;
export function codingRunOptions(
  agent: CodingAgentInfo | undefined,
  transport: CodingTransport,
  requestedPermission: CodingPermissionMode,
) {
  const effectiveTransport = agent?.supports_acp && transport === "acp" ? "acp" : "stream-json";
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

let activeStream: { controller: AbortController; client: MemCanvasApiClient } | null = null;
let runHistoryRequestSeq = 0;

export interface LiveStep {
  step: number;
  compiled_tokens: number;
  expansion_hint_count: number;
  assistant_content: string;
  tool_calls: AgentTraceToolCall[];
}

const DEFAULT_WORKING_BUDGET = 2400;

interface InspectorState {
  rightPanelMode: RightPanelMode;
  // Source preview
  resolvedSource: ResolvedSourceRef | null;
  // Agent streaming + HITL + persisted history
  selectedModel: string;
  agentPrompt: string;
  activeRunPrompt: string;
  agentRunning: boolean;
  runScope: RunScope | null;
  permissionMode: AgentPermissionMode;
  copilotMode: CopilotMode;
  selectedCodingAgent: CodingAgentId;
  codingTransport: CodingTransport;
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
  startProjectAiAnalysis: (
    prompt: string,
    opts?: { permissionMode?: AgentPermissionMode; maxSteps?: number }
  ) => Promise<void>;
  startNewAgentDraft: () => void;
  setSelectedModel: (model: string) => void;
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

  selectedModel: "",
  agentPrompt: "",
  activeRunPrompt: "",
  agentRunning: false,
  runScope: null,
  permissionMode: "ask",
  copilotMode: "architect",
  selectedCodingAgent: "claude",
  codingTransport: "auto",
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
    const selectedModel = get().selectedModel || "deepseek-v3.2";
    set({ l3ReviewLoading: true });
    try {
      const res = await client.validateCanvasComposition(activeCanvasId, {
        enable_semantic_review: true,
        model: selectedModel,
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

  startProjectAiAnalysis: async (agentPrompt, opts) => {
    set({
      rightPanelMode: "agent",
      copilotMode: "architect",
      draftMode: true,
      permissionMode: opts?.permissionMode ?? "auto",
      allowDangerousAuto: false,
      focusedCodingNodeId: null,
      agentPrompt,
    });
    useWorkspaceStore.getState().setRightSidebarOpen(true);
    await get().runAgent({ maxSteps: opts?.maxSteps ?? 32 });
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
      historySinceByCanvas: activeCanvasId
        ? { ...state.historySinceByCanvas, [activeCanvasId]: nowIso }
        : state.historySinceByCanvas,
    }));
    pushToast(locale === "zh" ? "已开启新对话" : "Started fresh conversation", "info");
  },

  setSelectedModel: (selectedModel) => set({ selectedModel }),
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
    activeStream?.controller.abort();
    activeStream = null;
    set({
      agentRunning: false,
      runScope: null,
      activeRunPrompt: "",
      agentPrompt: "",
      draftMode: false,
      ...(opts?.clearCorpus ? { historySinceByCanvas: {} } : {}),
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

  runAgent: async (opts) => {
    const {
      client, workspace, canvases, repoStatus, codingAgents, models, selectedProvider, locale, pushToast,
      refreshRepoStatus, refreshWorkspaceLists, setRightSidebarOpen,
    } = useWorkspaceStore.getState();
    const activeCanvasId = useCanvasStore.getState().activeCanvasId;
    const draft = get();
    const prompt = draft.agentPrompt.trim();
    if (!client || !activeCanvasId || !prompt || draft.agentRunning) return;

    const isCode = draft.copilotMode === "code" && Boolean(repoStatus?.bound && repoStatus.is_git_repo !== false);
    const zh = locale === "zh";
    const codingAgent = codingAgents.find((agent) => agent.id === draft.selectedCodingAgent);
    if (isCode && (!workspace?.repo_root || !codingAgent?.available)) return;
    const codingOptions = codingRunOptions(codingAgent, draft.codingTransport, draft.codingPermissionMode);
    const codingModel = codingOptions.supportsModel ? draft.codingModel.trim() : "";

    const focusedNodeId = useCanvasStore.getState().selectedNodeId;
    const defaultModelForProvider =
      selectedProvider === "openai"
        ? "gpt-4o-mini"
        : selectedProvider === "anthropic"
          ? "claude-sonnet-4-5"
          : selectedProvider === "gemini"
            ? "gemini-2.5-flash"
            : selectedProvider === "deepseek"
              ? "deepseek-chat"
              : "deepseek-v3.2";
    const fallbackModel =
      models.find((m) => m.tool_call)?.id || models[0]?.id || defaultModelForProvider;
    const trimmedModel = draft.selectedModel.trim();
    const validSelectedModel =
      trimmedModel && (models.length === 0 || models.some((m) => m.id === trimmedModel))
        ? trimmedModel
        : "";
    const model = isCode
      ? codingModel || draft.selectedCodingAgent
      : validSelectedModel || fallbackModel;

    const workspaceDir = workspace?.workspace_dir ?? null;
    const streamAbort = new AbortController();
    const stream = { controller: streamAbort, client };
    activeStream = stream;
    const isCurrentRun = () =>
      activeStream === stream && !streamAbort.signal.aborted &&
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
      if (ev.event_type === "run.started") {
        set({ runScope: { ...scope, runId: ev.run_id } });
      } else if (ev.event_type === "step.started") {
        set((state) => ({
          // Reset per-step streaming text so prior tool steps' intro text stays in step logs
          streamingText: "",
          liveSteps: [
            ...state.liveSteps,
            {
              step: ev.step,
              compiled_tokens: Number(ev.payload.compiled_tokens ?? 0),
              expansion_hint_count: Number(ev.payload.expansion_hint_count ?? 0),
              assistant_content: "",
              tool_calls: [],
            },
          ],
        }));
      } else if (ev.event_type === "llm.delta") {
        const delta = String(ev.payload.content ?? "");
        const reasoning = String(ev.payload.reasoning ?? "");
        if (delta || reasoning) {
          set((state) => {
            const nextSteps =
              delta && state.liveSteps.length > 0
                ? state.liveSteps.map((s) =>
                    s.step === ev.step
                      ? { ...s, assistant_content: s.assistant_content + delta }
                      : s
                  )
                : state.liveSteps;
            return {
              streamingText: delta ? state.streamingText + delta : state.streamingText,
              streamingReasoning: reasoning
                ? state.streamingReasoning + reasoning
                : state.streamingReasoning,
              liveSteps: nextSteps,
            };
          });
        }
      } else if (ev.event_type === "tool.approval_required") {
        set({
          rightPanelMode: "agent",
          approvalDraftEdits: null,
          pendingApproval: {
            run_id: ev.run_id,
            approval_id: String(ev.payload.approval_id ?? ""),
            call_id: String(ev.payload.call_id ?? ""),
            name: String(ev.payload.name ?? ""),
            args: (ev.payload.args as Record<string, unknown>) || {},
          },
        });
        setRightSidebarOpen(true);
      } else if (ev.event_type === "tool.question_required") {
        const rawQuestions = Array.isArray(ev.payload.questions)
          ? (ev.payload.questions as AgentQuestionItem[])
          : [];
        set({
          rightPanelMode: "agent",
          pendingQuestion: {
            run_id: ev.run_id,
            question_id: String(ev.payload.question_id ?? ""),
            call_id: String(ev.payload.call_id ?? ""),
            questions: rawQuestions,
          },
        });
        setRightSidebarOpen(true);
      } else if (ev.event_type === "tool.called") {
        const callId = String(ev.payload.call_id ?? "");
        const toolName = String(ev.payload.name ?? "");
        const args = (ev.payload.args as Record<string, unknown>) || {};
        set((state) => ({
          liveSteps: state.liveSteps.map((s) =>
            s.step === ev.step
              ? {
                  ...s,
                  tool_calls: [
                    ...s.tool_calls,
                    {
                      call_id: callId,
                      name: toolName,
                      ok: true,
                      status: "running",
                      token_cost: 0,
                      args,
                    },
                  ],
                }
              : s
          ),
        }));
      } else if (ev.event_type === "tool.completed") {
        const callId = String(ev.payload.call_id ?? "");
        const toolName = String(ev.payload.name ?? "");
        const toolOk = Boolean(ev.payload.ok);
        const errorText =
          typeof ev.payload.error === "string" && ev.payload.error
            ? ev.payload.error
            : undefined;
        const summary =
          ev.payload.summary && typeof ev.payload.summary === "object"
            ? (ev.payload.summary as Record<string, unknown>)
            : undefined;
        const durationMs =
          typeof ev.payload.duration_ms === "number" ? ev.payload.duration_ms : undefined;
        set((state) => {
          const nextSteps = state.liveSteps.map((s) => {
            if (s.step !== ev.step) return s;
            const existingIdx = callId
              ? s.tool_calls.findIndex((tc) => tc.call_id === callId)
              : -1;
            const updatedCall: AgentTraceToolCall = {
              call_id: callId || undefined,
              name: toolName,
              ok: toolOk,
              status: toolOk ? "ok" : "error",
              token_cost: Number(ev.payload.token_cost ?? 0),
              duration_ms: durationMs,
              args: (ev.payload.args as Record<string, unknown>) || {},
              error: errorText,
              summary,
            };
            if (existingIdx >= 0) {
              const copy = [...s.tool_calls];
              copy[existingIdx] = updatedCall;
              return { ...s, tool_calls: copy };
            }
            return { ...s, tool_calls: [...s.tool_calls, updatedCall] };
          });
          return {
            liveSteps: nextSteps,
            pendingApproval:
              state.pendingApproval?.call_id === callId ? null : state.pendingApproval,
            approvalDraftEdits:
              state.pendingApproval?.call_id === callId ? null : state.approvalDraftEdits,
            pendingQuestion:
              state.pendingQuestion?.call_id === callId ? null : state.pendingQuestion,
          };
        });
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
        await client.streamCodingAgent(activeCanvasId, {
          prompt,
          coding_agent: draft.selectedCodingAgent,
          transport: codingOptions.transport,
          model: codingModel || undefined,
          permission_mode: codingOptions.permission,
          allow_dangerous_auto: Boolean(
            codingAgent?.supports_dangerous_auto && codingOptions.permission === "auto" && draft.allowDangerousAuto
          ),
          focused_node_id: draft.focusedCodingNodeId ?? focusedNodeId,
          working_budget: DEFAULT_WORKING_BUDGET,
        }, onEvent, streamAbort.signal);
      } else {
        await client.streamAgent(activeCanvasId, {
          prompt,
          provider: selectedProvider,
          model,
          working_budget: DEFAULT_WORKING_BUDGET,
          max_steps: opts?.maxSteps,
          permission_mode: draft.permissionMode,
          include_history: true,
          history_since: draft.historySinceByCanvas[activeCanvasId] ?? null,
          focused_node_id: focusedNodeId,
        }, onEvent, streamAbort.signal);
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
      if (activeStream === stream) {
        activeStream = null;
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
    const { pushToast, locale, workspace } = useWorkspaceStore.getState();
    const client = activeStream?.client;
    const scope = get().runScope;
    if (!client || !scope?.runId || scope.workspaceDir !== (workspace?.workspace_dir ?? null)) return;
    try {
      await client.cancelAgentRun(scope.runId);
      pushToast(locale === "zh" ? "正在取消运行…" : "Cancelling run…", "info");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  respondApproval: async (approved, reason = "", approveAllInRun = false) => {
    const { pushToast, locale, workspace } = useWorkspaceStore.getState();
    const client = activeStream?.client;
    const { pendingApproval: pending, runScope } = get();
    if (!client || !pending || runScope?.runId !== pending.run_id ||
        runScope.workspaceDir !== (workspace?.workspace_dir ?? null)) return;
    try {
      await client.approveAgentTool(pending.run_id, {
        approval_id: pending.approval_id,
        approved,
        reason,
        approve_all_in_run: approveAllInRun,
      });
      if (get().pendingApproval === pending) set({ pendingApproval: null, approvalDraftEdits: null });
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
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  setApprovalDraftEdits: (approvalDraftEdits) => set({ approvalDraftEdits }),

  answerQuestion: async (answers, skipped = false) => {
    const { pushToast, locale, workspace } = useWorkspaceStore.getState();
    const client = activeStream?.client;
    const { pendingQuestion: pending, runScope } = get();
    if (!client || !pending || runScope?.runId !== pending.run_id ||
        runScope.workspaceDir !== (workspace?.workspace_dir ?? null)) return;
    try {
      await client.answerAgentQuestion(pending.run_id, {
        question_id: pending.question_id,
        answers,
        skipped,
      });
      if (get().pendingQuestion === pending) set({ pendingQuestion: null });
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
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },
}));

useWorkspaceStore.subscribe((state, previous) => {
  const workspaceChanged = state.workspace?.workspace_dir !== previous.workspace?.workspace_dir;
  if (workspaceChanged && previous.workspace) {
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
        codingModel: "", codingTransport: "auto" as const, allowDangerousAuto: false,
      } : {}),
    };
  });
});

useCanvasStore.subscribe((state, previous) => {
  if (state.activeCanvasId !== previous.activeCanvasId) {
    useInspectorStore.getState().clearCanvasSession();
  }
});
