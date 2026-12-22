import { create } from "zustand";

import { DEFAULT_WORKING_BUDGET, inspectorContext, type InspectorState } from "./inspectorContext";
import { inspectorRuns } from "./inspectorRuns";
import { useAgentThreadsStore } from "./useAgentThreadsStore";
import { useCanvasStore } from "./useCanvasStore";
import { useWorkspaceStore } from "./useWorkspaceStore";

export type { LiveStep } from "./useAgentThreadsStore";
export type { RightPanelMode, AgentPermissionMode } from "./inspectorContext";
export { codingRunOptions } from "./inspectorRuns";

const requests = { history: 0, run: 0 };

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

  ...inspectorContext(set, get, requests),
  ...inspectorRuns(set, get, requests),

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
    requests.history += 1;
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
    requests.run++;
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
