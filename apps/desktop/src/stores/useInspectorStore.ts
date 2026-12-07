import { create } from "zustand";

import type {
  AgentQuestionItem,
  AgentRunRecord,
  AgentRunResult,
  AgentStreamEvent,
  AgentTraceToolCall,
  CodingAgentId,
  CodingExecutionMode,
  CodingSummary,
  CodingTransport,
  CompiledContext,
  CorpusSearchHit,
  PendingApprovalItem,
  PendingQuestionItem,
  ResolvedSourceRef,
} from "../api/types";
import { TRANSLATIONS } from "../i18n/translations";
import { useCanvasStore } from "./useCanvasStore";
import { useWorkspaceStore } from "./useWorkspaceStore";

export type RightPanelMode = "auto" | "agent";
export type AgentPermissionMode = "read-only" | "ask" | "auto";
type CopilotMode = "architect" | "code";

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

let activeStreamAbort: AbortController | null = null;
let runHistoryRequestSeq = 0;

export interface LiveStep {
  step: number;
  compiled_tokens: number;
  expansion_hint_count: number;
  assistant_content: string;
  tool_calls: AgentTraceToolCall[];
}

interface InspectorState {
  rightPanelMode: RightPanelMode;
  // Compiler (on-demand collapsible lens inside Agent)
  compilerLensOpen: boolean;
  compileQuery: string;
  compileBudget: number;
  compiling: boolean;
  compiled: CompiledContext | null;
  // Corpus & provenance
  resolvedSource: ResolvedSourceRef | null;
  corpusQuery: string;
  corpusHits: CorpusSearchHit[];
  searchingCorpus: boolean;
  // Agent streaming + HITL + persisted history + optional Skill playbook
  selectedModel: string;
  selectedSkillId: string;
  agentPrompt: string;
  activeRunPrompt: string;
  agentRunning: boolean;
  activeRunId: string | null;
  permissionMode: AgentPermissionMode;
  copilotMode: CopilotMode;
  selectedCodingAgent: CodingAgentId;
  codingExecutionMode: CodingExecutionMode;
  codingTransport: CodingTransport;
  codingBaseRef: string;
  codingModel: string;
  allowDangerousAuto: boolean;
  focusedCodingNodeId: string | null;
  liveCodingSummary: CodingSummary | null;
  streamingText: string;
  streamingReasoning: string;
  liveSteps: LiveStep[];
  pendingApproval: PendingApprovalItem | null;
  pendingQuestion: PendingQuestionItem | null;
  draftMode: boolean;
  historySinceByCanvas: Record<string, string>;
  runHistory: AgentRunRecord[];
  activeRunIndex: number;

  setRightPanelMode: (mode: RightPanelMode) => void;
  askAgentAboutNode: (nodeTitle: string, nodeId: string) => void;
  sendNodeToCodeAgent: (nodeTitle: string, nodeId: string) => void;
  prepareAgentSyncPrompt: (prompt: string) => void;
  startProjectAiAnalysis: (
    prompt: string,
    opts?: { permissionMode?: AgentPermissionMode; maxSteps?: number }
  ) => Promise<void>;
  startNewAgentDraft: () => void;
  setCompilerLensOpen: (open: boolean) => void;
  setCompileQuery: (query: string) => void;
  setCompileBudget: (budget: number) => void;
  setCorpusQuery: (query: string) => void;
  setSelectedModel: (model: string) => void;
  setSelectedSkillId: (skillId: string) => void;
  setAgentPrompt: (prompt: string) => void;
  setPermissionMode: (mode: AgentPermissionMode) => void;
  setCopilotMode: (mode: CopilotMode) => void;
  setSelectedCodingAgent: (agent: CodingAgentId) => void;
  setCodingExecutionMode: (mode: CodingExecutionMode) => void;
  setCodingTransport: (transport: CodingTransport) => void;
  setCodingBaseRef: (ref: string) => void;
  setCodingModel: (model: string) => void;
  setAllowDangerousAuto: (allow: boolean) => void;
  setActiveRunIndex: (index: number) => void;
  clearCompiled: () => void;
  resetForContextSwitch: (opts?: { clearCorpus?: boolean }) => void;

  compileContext: () => Promise<void>;
  resolveSourceRef: (sourceRef: string) => Promise<void>;
  searchCorpus: (query: string) => Promise<void>;
  uploadDocument: (file: File) => Promise<boolean>;
  uploadWorkspaceArtifact: (file: File) => Promise<{
    uri: string;
    title: string;
    type: "image" | "html" | "code_ref" | "repo" | "url" | "doc";
    mime_type: string;
    sha256: string;
  } | null>;
  ingestArxiv: (arxivId: string) => Promise<boolean>;
  loadCanvasRuns: (canvasId: string, terminalRecord?: AgentRunRecord) => Promise<void>;
  runAgent: (opts?: { maxSteps?: number }) => Promise<void>;
  cancelActiveRun: () => Promise<void>;
  respondApproval: (
    approved: boolean,
    reason?: string,
    approveAllInRun?: boolean
  ) => Promise<void>;
  answerQuestion: (
    answers: Array<{ question: string; selected: string[]; other_text?: string }>,
    skipped?: boolean
  ) => Promise<void>;
  exportActiveRunOtlp: () => Promise<void>;
}

export const useInspectorStore = create<InspectorState>((set, get) => ({
  rightPanelMode: "auto",
  compilerLensOpen: false,
  compileQuery: TRANSLATIONS.zh.defaultQuery,
  compileBudget: 650,
  compiling: false,
  compiled: null,

  resolvedSource: null,
  corpusQuery: "",
  corpusHits: [],
  searchingCorpus: false,

  selectedModel: "",
  selectedSkillId: "",
  agentPrompt: "",
  activeRunPrompt: "",
  agentRunning: false,
  activeRunId: null,
  permissionMode: "ask",
  copilotMode: "architect",
  selectedCodingAgent: "claude",
  codingExecutionMode: "direct",
  codingTransport: "auto",
  codingBaseRef: "",
  codingModel: "",
  allowDangerousAuto: false,
  focusedCodingNodeId: null,
  liveCodingSummary: null,
  streamingText: "",
  streamingReasoning: "",
  liveSteps: [],
  pendingApproval: null,
  pendingQuestion: null,
  draftMode: false,
  historySinceByCanvas: {},
  runHistory: [],
  activeRunIndex: 0,

  setRightPanelMode: (rightPanelMode) => {
    set({ rightPanelMode });
    if (rightPanelMode !== "agent" || !get().compilerLensOpen) {
      useCanvasStore.getState().setHighlightedNodeIds(new Set());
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
    get().setCompilerLensOpen(false);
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
    get().setCompilerLensOpen(false);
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
    get().setCompilerLensOpen(false);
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
    await get().runAgent({ maxSteps: opts?.maxSteps ?? 18 });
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

  setCompilerLensOpen: (compilerLensOpen) => {
    set((state) => ({
      compilerLensOpen,
      rightPanelMode: compilerLensOpen ? "agent" : state.rightPanelMode,
    }));
    if (!compilerLensOpen) {
      useCanvasStore.getState().setHighlightedNodeIds(new Set());
    } else {
      const compiled = get().compiled;
      if (compiled) {
        const includedIds = new Set(compiled.included_refs.map((r) => r.split(":")[1]));
        useCanvasStore.getState().setHighlightedNodeIds(includedIds);
      }
    }
  },

  setCompileQuery: (compileQuery) => set({ compileQuery }),
  setCompileBudget: (compileBudget) => set({ compileBudget }),
  setCorpusQuery: (corpusQuery) => set({ corpusQuery }),
  setSelectedModel: (selectedModel) => set({ selectedModel }),
  setSelectedSkillId: (selectedSkillId) => set({ selectedSkillId }),
  setAgentPrompt: (agentPrompt) => set({ agentPrompt }),
  setPermissionMode: (permissionMode) => set((state) => ({
    permissionMode,
    allowDangerousAuto: permissionMode === "auto" && state.allowDangerousAuto,
  })),
  setCopilotMode: (copilotMode) => {
    if (get().agentRunning || get().copilotMode === copilotMode) return;
    if (copilotMode === "code") get().setCompilerLensOpen(false);
    set({ copilotMode, allowDangerousAuto: false });
  },
  setSelectedCodingAgent: (selectedCodingAgent) => set((state) => ({
    selectedCodingAgent,
    allowDangerousAuto: false,
    codingTransport: selectedCodingAgent === "agy" ? state.codingTransport : "auto",
  })),
  setCodingExecutionMode: (codingExecutionMode) => set({ codingExecutionMode, allowDangerousAuto: false }),
  setCodingTransport: (codingTransport) => set({ codingTransport }),
  setCodingBaseRef: (codingBaseRef) => set({ codingBaseRef }),
  setCodingModel: (codingModel) => set({ codingModel }),
  setAllowDangerousAuto: (allowDangerousAuto) => set({
    allowDangerousAuto: get().permissionMode === "auto" && allowDangerousAuto,
  }),
  setActiveRunIndex: (activeRunIndex) => {
    const record = get().runHistory[activeRunIndex];
    if (!record) return;
    const copilotMode = record.mode ?? (record.result.coding_summary || record.result.cost.coding_summary ? "code" : "architect");
    get().setCopilotMode(copilotMode);
    set({ activeRunIndex, draftMode: false, liveCodingSummary: null });
  },
  clearCompiled: () => set({ compiled: null }),

  resetForContextSwitch: (opts) => {
    if (activeStreamAbort) {
      activeStreamAbort.abort();
      activeStreamAbort = null;
    }
    set((state) => ({
      compiled: null,
      resolvedSource: null,
      agentRunning: false,
      activeRunId: null,
      focusedCodingNodeId: null,
      liveCodingSummary: null,
      allowDangerousAuto: false,
      runHistory: [],
      activeRunIndex: 0,
      streamingText: "",
      streamingReasoning: "",
      liveSteps: [],
      pendingApproval: null,
      pendingQuestion: null,
      ...(opts?.clearCorpus
        ? {
            corpusHits: [],
            corpusQuery: "",
            historySinceByCanvas: {},
          }
        : {}),
      rightPanelMode: state.rightPanelMode,
    }));
  },

  compileContext: async () => {
    const { client, pushToast } = useWorkspaceStore.getState();
    const activeCanvasId = useCanvasStore.getState().activeCanvasId;
    if (!client || !activeCanvasId) return;
    set({ compiling: true });
    try {
      const res = await client.compileContext(
        activeCanvasId,
        get().compileQuery,
        get().compileBudget
      );
      set({ compiled: res, compiling: false });
      const includedIds = new Set(res.included_refs.map((r) => r.split(":")[1]));
      useCanvasStore.getState().setHighlightedNodeIds(includedIds);
    } catch (err) {
      set({ compiling: false });
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  resolveSourceRef: async (sourceRef) => {
    const { client, pushToast, setLeftSidebarOpen, setLeftTab } = useWorkspaceStore.getState();
    if (!client) return;
    try {
      const resolved = await client.resolveSourceRef(sourceRef);
      set({ resolvedSource: resolved });
      setLeftTab("assets");
      setLeftSidebarOpen(true);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  searchCorpus: async (query) => {
    const { client, pushToast } = useWorkspaceStore.getState();
    if (!client || !query.trim()) return;
    set({ searchingCorpus: true, corpusQuery: query });
    try {
      const res = await client.searchCorpus(query.trim(), 10);
      set({ corpusHits: res.hits, searchingCorpus: false });
    } catch (err) {
      set({ searchingCorpus: false });
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  uploadDocument: async (file) => {
    const { client, refreshWorkspaceLists, pushToast } = useWorkspaceStore.getState();
    if (!client) return false;
    try {
      const res = await client.uploadDocument(file);
      await refreshWorkspaceLists();
      pushToast(`${res.document.title} (${res.chunk_count} chunks)`, "success");
      return true;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return false;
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

  ingestArxiv: async (arxivId) => {
    const { client, refreshWorkspaceLists, pushToast } = useWorkspaceStore.getState();
    if (!client || !arxivId.trim()) return false;
    try {
      const res = await client.ingestArxiv(arxivId.trim());
      await refreshWorkspaceLists();
      pushToast(`${res.document.title} (${res.chunk_count} chunks)`, "success");
      return true;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return false;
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
      client, workspace, codingAgents, models, selectedProvider, locale, pushToast,
      refreshRepoStatus, refreshWorkspaceLists, refreshWorktrees,
    } = useWorkspaceStore.getState();
    const activeCanvasId = useCanvasStore.getState().activeCanvasId;
    const draft = get();
    const prompt = draft.agentPrompt.trim();
    if (!client || !activeCanvasId || !prompt || draft.agentRunning) return;

    const isCode = draft.copilotMode === "code";
    const zh = locale === "zh";
    if (isCode && (!workspace?.repo_root || !codingAgents.some((agent) =>
      agent.id === draft.selectedCodingAgent && agent.available
    ))) return;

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
      ? draft.codingModel.trim() || draft.selectedCodingAgent
      : validSelectedModel || fallbackModel;

    set({
      agentRunning: true,
      activeRunId: null,
      activeRunPrompt: prompt,
      agentPrompt: "",
      draftMode: false,
      streamingText: "",
      streamingReasoning: "",
      liveSteps: [],
      pendingApproval: null,
      pendingQuestion: null,
      liveCodingSummary: null,
      allowDangerousAuto: false,
    });

    if (activeStreamAbort) {
      activeStreamAbort.abort();
    }
    const streamAbort = new AbortController();
    activeStreamAbort = streamAbort;
    let terminalRecord: AgentRunRecord | undefined;
    const onEvent = (ev: AgentStreamEvent) => {
      if (streamAbort.signal.aborted) return;
      if (ev.event_type === "run.started") {
        set({ activeRunId: ev.run_id });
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
          pendingApproval: {
            run_id: ev.run_id,
            approval_id: String(ev.payload.approval_id ?? ""),
            call_id: String(ev.payload.call_id ?? ""),
            name: String(ev.payload.name ?? ""),
            args: (ev.payload.args as Record<string, unknown>) || {},
          },
        });
      } else if (ev.event_type === "tool.question_required") {
        const rawQuestions = Array.isArray(ev.payload.questions)
          ? (ev.payload.questions as AgentQuestionItem[])
          : [];
        set({
          pendingQuestion: {
            run_id: ev.run_id,
            question_id: String(ev.payload.question_id ?? ""),
            call_id: String(ev.payload.call_id ?? ""),
            questions: rawQuestions,
          },
        });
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
            pendingQuestion:
              state.pendingQuestion?.call_id === callId ? null : state.pendingQuestion,
          };
        });
        // Immediately refresh the live canvas as the agent builds nodes/edges or ingests docs.
        if (!isCode && toolOk && (MUTATING_TOOLS.includes(toolName) || toolName === "ingest_arxiv" || toolName === "fetch_webpage")) {
          void Promise.all([
            refreshWorkspaceLists(),
            useCanvasStore.getState().refreshActiveCanvas(),
          ]);
        }
      } else if (ev.event_type === "run.completed" || ev.event_type === "run.cancelled" || ev.event_type === "run.failed") {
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
            mode: draft.copilotMode,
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
          if (
            result.terminated_reason === "token_budget_exceeded" ||
            result.terminated_reason === "max_steps"
          ) {
            pushToast(
              zh
                ? `已达单次运行预算上限（${result.steps_taken} 步，已自动汇总；发送「继续」可接着完善）`
                : `Run budget reached (${result.steps_taken} steps, synthesized; send "continue" to keep going)`,
              "info"
            );
          } else {
            pushToast(
              `Agent finished (${result.steps_taken} steps · $${result.cost.estimated_cost_usd.toFixed(5)})`,
              "success"
            );
          }
        }
      }
    };

    try {
      if (isCode) {
        await client.streamCodingAgent(activeCanvasId, {
          prompt,
          coding_agent: draft.selectedCodingAgent,
          execution_mode: draft.codingExecutionMode,
          transport: draft.selectedCodingAgent === "agy" ? draft.codingTransport : "auto",
          base_ref: draft.codingExecutionMode === "worktree" ? draft.codingBaseRef.trim() || undefined : undefined,
          model: draft.codingModel.trim() || undefined,
          permission_mode: draft.permissionMode,
          allow_dangerous_auto: draft.permissionMode === "auto" && draft.allowDangerousAuto,
          focused_node_id: draft.focusedCodingNodeId ?? focusedNodeId,
          working_budget: draft.compileBudget,
        }, onEvent, streamAbort.signal);
      } else {
        await client.streamAgent(activeCanvasId, {
          prompt,
          provider: selectedProvider,
          model,
          working_budget: draft.compileBudget,
          max_steps: opts?.maxSteps,
          permission_mode: draft.permissionMode,
          skill_id: draft.selectedSkillId || null,
          include_history: true,
          history_since: draft.historySinceByCanvas[activeCanvasId] ?? null,
          focused_node_id: focusedNodeId,
        }, onEvent, streamAbort.signal);
      }
      if (!streamAbort.signal.aborted) {
        if (isCode) {
          await Promise.all([
            get().loadCanvasRuns(activeCanvasId, terminalRecord),
            refreshWorktrees(),
            refreshRepoStatus(activeCanvasId),
            useCanvasStore.getState().refreshLint(),
          ]);
        } else {
          await Promise.all([refreshWorkspaceLists(), useCanvasStore.getState().refreshActiveCanvas()]);
        }
      }
    } catch (err) {
      if (!streamAbort.signal.aborted) {
        if (!get().activeRunId && !get().agentPrompt) {
          set({ agentPrompt: prompt, draftMode: true });
        }
        pushToast(err instanceof Error ? err.message : String(err), "error");
      }
    } finally {
      if (activeStreamAbort === streamAbort) {
        activeStreamAbort = null;
        set({
          agentRunning: false,
          activeRunId: null,
          pendingApproval: null,
          pendingQuestion: null,
        });
      }
    }
  },

  cancelActiveRun: async () => {
    const { client, pushToast, locale } = useWorkspaceStore.getState();
    const runId = get().activeRunId;
    if (!client || !runId) return;
    try {
      await client.cancelAgentRun(runId);
      pushToast(locale === "zh" ? "正在取消运行…" : "Cancelling run…", "info");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  respondApproval: async (approved, reason = "", approveAllInRun = false) => {
    const { client, pushToast, locale } = useWorkspaceStore.getState();
    const pending = get().pendingApproval;
    if (!client || !pending) return;
    try {
      await client.approveAgentTool(pending.run_id, {
        approval_id: pending.approval_id,
        approved,
        reason,
        approve_all_in_run: approveAllInRun,
      });
      set({ pendingApproval: null });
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

  answerQuestion: async (answers, skipped = false) => {
    const { client, pushToast, locale } = useWorkspaceStore.getState();
    const pending = get().pendingQuestion;
    if (!client || !pending) return;
    try {
      await client.answerAgentQuestion(pending.run_id, {
        question_id: pending.question_id,
        answers,
        skipped,
      });
      set({ pendingQuestion: null });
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

  exportActiveRunOtlp: async () => {
    const { client, pushToast } = useWorkspaceStore.getState();
    const activeRecord = get().runHistory[get().activeRunIndex];
    if (!client || !activeRecord) return;
    try {
      const otlp = await client.exportRunOtlp(activeRecord.id);
      const text = JSON.stringify(otlp, null, 2);
      try {
        await navigator.clipboard.writeText(text);
        pushToast(`Copied OTLP JSON (${activeRecord.id})`, "success");
      } catch {
        pushToast(`Exported OTLP (${activeRecord.id})`, "success");
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },
}));

useWorkspaceStore.subscribe((state, previous) => {
  const bindingChanged =
    state.workspace?.workspace_dir !== previous.workspace?.workspace_dir ||
    state.workspace?.repo_root !== previous.workspace?.repo_root;
  const agentsChanged = state.codingAgents !== previous.codingAgents;
  const preferredChanged = state.preferredCodingAgent !== previous.preferredCodingAgent;
  const executionDefaultChanged = state.defaultExecutionMode !== previous.defaultExecutionMode;
  if (!bindingChanged && !agentsChanged && !preferredChanged && !executionDefaultChanged) return;

  useInspectorStore.setState((current) => {
    const selectedAvailable = state.codingAgents.some((agent) => agent.id === current.selectedCodingAgent && agent.available);
    const preferred = state.codingAgents.find((agent) => agent.id === state.preferredCodingAgent && agent.available);
    const firstAvailable = state.codingAgents.find((agent) => agent.available);
    const firstDiscovery = previous.codingAgents.length === 0 && state.codingAgents.length > 0;
    return {
      selectedCodingAgent: selectedAvailable && !bindingChanged && !preferredChanged && !firstDiscovery
        ? current.selectedCodingAgent
        : preferred?.id ?? firstAvailable?.id ?? state.preferredCodingAgent,
      ...(executionDefaultChanged || firstDiscovery
        ? { codingExecutionMode: state.defaultExecutionMode }
        : bindingChanged
        ? { codingExecutionMode: state.workspace?.repo?.default_execution_mode ?? state.defaultExecutionMode }
        : {}),
      ...(bindingChanged ? { codingBaseRef: "", codingModel: "", codingTransport: "auto" as CodingTransport, allowDangerousAuto: false } : {}),
    };
  });
});
