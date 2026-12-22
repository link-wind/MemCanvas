import type { StoreApi } from "zustand";
import type {
  AgentRunRecord,
  CodingAgentId,
  CodingPermissionMode,
  CodingSummary,
  CodingTransport,
  ComposerAttachmentRef, CompiledContextResponse,
  CompositionFinding,
  PendingApprovalItem,
  PendingQuestionItem,
  ResolvedSourceRef,
} from "../api/types";
import type { ApprovalDraftEdits } from "../features/canvas/approvalPreview";
import type { LiveStep } from "./useAgentThreadsStore";
import { useAgentThreadsStore } from "./useAgentThreadsStore";
import { useCanvasStore } from "./useCanvasStore";
import { useWorkspaceStore } from "./useWorkspaceStore";

export type RightPanelMode = "auto" | "agent" | "context";
export type AgentPermissionMode = CodingPermissionMode;
type CopilotMode = "architect" | "code";
interface RunScope {
  workspaceDir: string | null;
  canvasId: string;
  canvasTitle: string;
  mode: CopilotMode;
  runId: string | null;
  restored?: boolean;
}

export const DEFAULT_WORKING_BUDGET = 2400;

export interface InspectorState {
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
    skipped?: boolean, attachments?: ComposerAttachmentRef[]
  ) => Promise<void>;
}

export type InspectorActions<K extends keyof InspectorState> = (
  set: StoreApi<InspectorState>["setState"],
  get: StoreApi<InspectorState>["getState"],
  requests: { history: number; run: number },
) => Pick<InspectorState, K>;

export const inspectorContext: InspectorActions<
  "setRightPanelMode" | "setCompileQuery" | "setCompileBudget" | "clearContextCompile" |
  "runContextCompile" | "runSemanticCompositionReview" | "resolveSourceRef" |
  "uploadWorkspaceArtifact" | "loadCanvasRuns"
> = (set, get, requests) => ({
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
    const seq = ++requests.history;
    try {
      const rows = await client.listAgentRuns(canvasId, 15);
      const currentWorkspace = useWorkspaceStore.getState();
      if (
        seq !== requests.history ||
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
});
