import { create } from "zustand";

import type {
  AgentQuestionItem,
  AgentRunRecord,
  AgentRunResult,
  AgentTraceToolCall,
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
  prepareAgentSyncPrompt: (prompt: string) => void;
  startNewAgentDraft: () => void;
  setCompilerLensOpen: (open: boolean) => void;
  setCompileQuery: (query: string) => void;
  setCompileBudget: (budget: number) => void;
  setCorpusQuery: (query: string) => void;
  setSelectedModel: (model: string) => void;
  setSelectedSkillId: (skillId: string) => void;
  setAgentPrompt: (prompt: string) => void;
  setPermissionMode: (mode: AgentPermissionMode) => void;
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
  loadCanvasRuns: (canvasId: string) => Promise<void>;
  runAgent: () => Promise<void>;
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
    const { locale, setRightSidebarOpen } = useWorkspaceStore.getState();
    const prefix =
      locale === "zh"
        ? `请围绕「${nodeTitle}」(${nodeId}) `
        : `Focusing on "${nodeTitle}" (${nodeId}), `;
    set((state) => ({
      rightPanelMode: "agent",
      draftMode: true,
      agentPrompt: state.agentPrompt.trim() ? state.agentPrompt : prefix,
    }));
    setRightSidebarOpen(true);
  },

  prepareAgentSyncPrompt: (agentPrompt) => {
    get().setCompilerLensOpen(false);
    set({ rightPanelMode: "agent", draftMode: true, permissionMode: "ask", agentPrompt });
    useWorkspaceStore.getState().setRightSidebarOpen(true);
  },

  startNewAgentDraft: () => {
    const activeCanvasId = useCanvasStore.getState().activeCanvasId;
    const { pushToast, locale } = useWorkspaceStore.getState();
    const nowIso = new Date().toISOString();
    set((state) => ({
      draftMode: true,
      agentPrompt: "",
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
  setPermissionMode: (permissionMode) => set({ permissionMode }),
  setActiveRunIndex: (activeRunIndex) => set({ activeRunIndex, draftMode: false }),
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
      streamingText: "",
      streamingReasoning: "",
      liveSteps: [],
      pendingApproval: null,
      pendingQuestion: null,
      ...(opts?.clearCorpus
        ? {
            corpusHits: [],
            corpusQuery: "",
            runHistory: [],
            activeRunIndex: 0,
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

  loadCanvasRuns: async (canvasId) => {
    const { client } = useWorkspaceStore.getState();
    if (!client || !canvasId) return;
    try {
      const rows = await client.listAgentRuns(canvasId, 15);
      const history: AgentRunRecord[] = rows.map((r) => ({
        id: r.id,
        createdAt: new Date(r.created_at).toLocaleTimeString(),
        prompt: r.prompt,
        model: r.model,
        status: r.status,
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
          },
          traces: r.traces ?? [],
        },
      }));
      set({ runHistory: history, activeRunIndex: 0 });
    } catch {
      // Ignore history fetch failures on older servers.
    }
  },

  runAgent: async () => {
    const { client, models, selectedProvider, pushToast, refreshWorkspaceLists } =
      useWorkspaceStore.getState();
    const activeCanvasId = useCanvasStore.getState().activeCanvasId;
    const prompt = get().agentPrompt.trim();
    if (!client || !activeCanvasId || !prompt) return;

    const focusedNodeId = useCanvasStore.getState().selectedNodeId;
    const defaultModelForProvider =
      selectedProvider === "openai"
        ? "gpt-4o-mini"
        : selectedProvider === "deepseek"
          ? "deepseek-chat"
          : "deepseek-v3.2";
    const fallbackModel =
      models.find((m) => m.tool_call)?.id || models[0]?.id || defaultModelForProvider;
    const model = get().selectedModel.trim() || fallbackModel;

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
    });

    if (activeStreamAbort) {
      activeStreamAbort.abort();
    }
    const streamAbort = new AbortController();
    activeStreamAbort = streamAbort;

    try {
      await client.streamAgent(
        activeCanvasId,
        {
          prompt,
          provider: selectedProvider,
          model,
          working_budget: get().compileBudget,
          permission_mode: get().permissionMode,
          skill_id: get().selectedSkillId || null,
          include_history: true,
          history_since: get().historySinceByCanvas[activeCanvasId] ?? null,
          focused_node_id: focusedNodeId,
        },
        (ev) => {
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
            if (toolOk && (MUTATING_TOOLS.includes(toolName) || toolName === "ingest_arxiv" || toolName === "fetch_webpage")) {
              void Promise.all([
                refreshWorkspaceLists(),
                useCanvasStore.getState().refreshActiveCanvas(),
              ]);
            }
          } else if (ev.event_type === "run.completed" || ev.event_type === "run.cancelled") {
            const result = ev.payload.result as AgentRunResult | undefined;
            if (result) {
              const record: AgentRunRecord = {
                id: ev.run_id,
                createdAt: new Date().toLocaleTimeString(),
                prompt,
                model,
                status: ev.event_type === "run.cancelled" ? "cancelled" : "completed",
                result,
              };
              set((state) => ({
                runHistory: [record, ...state.runHistory.filter((r) => r.id !== ev.run_id)].slice(
                  0,
                  15
                ),
                activeRunIndex: 0,
                draftMode: false,
              }));
              pushToast(
                ev.event_type === "run.cancelled"
                  ? "Agent run cancelled"
                  : `Agent finished (${result.steps_taken} steps · $${result.cost.estimated_cost_usd.toFixed(5)})`,
                ev.event_type === "run.cancelled" ? "info" : "success"
              );
            }
          } else if (ev.event_type === "run.failed") {
            pushToast(String(ev.payload.error ?? "Agent run failed"), "error");
          }
        },
        streamAbort.signal
      );
      if (!streamAbort.signal.aborted) {
        await Promise.all([
          refreshWorkspaceLists(),
          useCanvasStore.getState().refreshActiveCanvas(),
        ]);
      }
    } catch (err) {
      if (!(err instanceof DOMException && err.name === "AbortError")) {
        pushToast(err instanceof Error ? err.message : String(err), "error");
      }
    } finally {
      if (activeStreamAbort === streamAbort) {
        activeStreamAbort = null;
      }
      set({
        agentRunning: false,
        activeRunId: null,
        pendingApproval: null,
        pendingQuestion: null,
      });
    }
  },

  cancelActiveRun: async () => {
    const { client, pushToast } = useWorkspaceStore.getState();
    const runId = get().activeRunId;
    if (!client || !runId) return;
    try {
      await client.cancelAgentRun(runId);
      pushToast("Cancelling run...", "info");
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
