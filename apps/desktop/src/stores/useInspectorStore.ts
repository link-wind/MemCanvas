import { create } from "zustand";

import type {
  AgentRunRecord,
  AgentRunResult,
  CompiledContext,
  CorpusSearchHit,
  PendingApprovalItem,
  ResolvedSourceRef,
} from "../api/types";
import { TRANSLATIONS } from "../i18n/translations";
import { useCanvasStore } from "./useCanvasStore";
import { useWorkspaceStore } from "./useWorkspaceStore";

export type InspectorTab = "agent" | "inspector" | "assets";
export type AgentPermissionMode = "read-only" | "ask" | "auto";

const MUTATING_TOOLS = [
  "mutate_graph",
  "create_canvas",
  "upsert_node",
  "link_nodes",
  "pack_canvas",
  "import_capsule",
  "attach_artifact",
];

interface LiveStep {
  step: number;
  compiled_tokens: number;
  expansion_hint_count: number;
  tool_calls: Array<{ name: string; ok: boolean; token_cost: number; args: Record<string, unknown> }>;
}

interface InspectorState {
  activeTab: InspectorTab;
  // Compiler (nested inside Agent collapsible lens)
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
  agentRunning: boolean;
  activeRunId: string | null;
  permissionMode: AgentPermissionMode;
  streamingText: string;
  liveSteps: LiveStep[];
  pendingApproval: PendingApprovalItem | null;
  runHistory: AgentRunRecord[];
  activeRunIndex: number;

  setActiveTab: (tab: InspectorTab) => void;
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
  respondApproval: (approved: boolean, reason?: string) => Promise<void>;
  exportActiveRunOtlp: () => Promise<void>;
}

export const useInspectorStore = create<InspectorState>((set, get) => ({
  activeTab: "agent",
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
  agentPrompt: TRANSLATIONS.zh.defaultAgentPrompt,
  agentRunning: false,
  activeRunId: null,
  permissionMode: "ask",
  streamingText: "",
  liveSteps: [],
  pendingApproval: null,
  runHistory: [],
  activeRunIndex: 0,

  setActiveTab: (activeTab) => {
    set({ activeTab });
    if (activeTab !== "agent" || !get().compilerLensOpen) {
      useCanvasStore.getState().setHighlightedNodeIds(new Set());
    } else {
      const compiled = get().compiled;
      if (compiled) {
        const includedIds = new Set(compiled.included_refs.map((r) => r.split(":")[1]));
        useCanvasStore.getState().setHighlightedNodeIds(includedIds);
      }
    }
  },

  setCompilerLensOpen: (compilerLensOpen) => {
    set({ compilerLensOpen });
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
  setActiveRunIndex: (activeRunIndex) => set({ activeRunIndex }),
  clearCompiled: () => set({ compiled: null }),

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
    const { client, pushToast, setRightSidebarOpen } = useWorkspaceStore.getState();
    if (!client) return;
    try {
      const resolved = await client.resolveSourceRef(sourceRef);
      set({ resolvedSource: resolved, activeTab: "assets" });
      setRightSidebarOpen(true);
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
    const { client, models, pushToast, refreshWorkspaceLists } = useWorkspaceStore.getState();
    const activeCanvasId = useCanvasStore.getState().activeCanvasId;
    const prompt = get().agentPrompt.trim();
    if (!client || !activeCanvasId || !prompt) return;

    const fallbackModel =
      models.find((m) => m.tool_call)?.id || models[0]?.id || "deepseek-v3.2";
    const model = get().selectedModel.trim() || fallbackModel;

    set({
      agentRunning: true,
      activeRunId: null,
      streamingText: "",
      liveSteps: [],
      pendingApproval: null,
    });

    try {
      await client.streamAgent(
        activeCanvasId,
        {
          prompt,
          model,
          working_budget: get().compileBudget,
          permission_mode: get().permissionMode,
          skill_id: get().selectedSkillId || null,
        },
        (ev) => {
          if (ev.event_type === "run.started") {
            set({ activeRunId: ev.run_id });
          } else if (ev.event_type === "step.started") {
            set((state) => ({
              liveSteps: [
                ...state.liveSteps,
                {
                  step: ev.step,
                  compiled_tokens: Number(ev.payload.compiled_tokens ?? 0),
                  expansion_hint_count: Number(ev.payload.expansion_hint_count ?? 0),
                  tool_calls: [],
                },
              ],
            }));
          } else if (ev.event_type === "llm.delta") {
            const delta = String(ev.payload.content ?? "");
            if (delta) {
              set((state) => ({ streamingText: state.streamingText + delta }));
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
          } else if (ev.event_type === "tool.completed") {
            const toolName = String(ev.payload.name ?? "");
            const toolOk = Boolean(ev.payload.ok);
            set((state) => {
              const nextSteps = state.liveSteps.map((s) =>
                s.step === ev.step
                  ? {
                      ...s,
                      tool_calls: [
                        ...s.tool_calls,
                        {
                          name: toolName,
                          ok: toolOk,
                          token_cost: Number(ev.payload.token_cost ?? 0),
                          args: (ev.payload.args as Record<string, unknown>) || {},
                        },
                      ],
                    }
                  : s
              );
              return { liveSteps: nextSteps, pendingApproval: null };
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
        }
      );
      await Promise.all([refreshWorkspaceLists(), useCanvasStore.getState().refreshActiveCanvas()]);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    } finally {
      set({ agentRunning: false, activeRunId: null, pendingApproval: null });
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

  respondApproval: async (approved, reason = "") => {
    const { client, pushToast } = useWorkspaceStore.getState();
    const pending = get().pendingApproval;
    if (!client || !pending) return;
    try {
      await client.approveAgentTool(pending.run_id, {
        approval_id: pending.approval_id,
        approved,
        reason,
      });
      set({ pendingApproval: null });
      pushToast(approved ? `Approved ${pending.name}` : `Rejected ${pending.name}`, "info");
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
