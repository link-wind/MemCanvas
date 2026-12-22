import type {
  AgentRunRecord, AgentRunResult, AgentStreamEvent, CodingAgentInfo, CodingPermissionMode,
  CodingSummary, CodingTransport,
} from "../api/types";
import { DEFAULT_WORKING_BUDGET, type InspectorActions } from "./inspectorContext";
import { useAgentThreadsStore } from "./useAgentThreadsStore";
import { useCanvasStore } from "./useCanvasStore";
import { useWorkspaceStore } from "./useWorkspaceStore";

export function codingRunOptions(
  agent: CodingAgentInfo | undefined,
  transport: CodingTransport,
  requestedPermission: CodingPermissionMode,
) {
  const preferAcp = agent?.id === "agy" || agent?.id === "gemini" || !agent?.supports_stream_json;
  const effectiveTransport = agent?.supports_app_server && (transport === "auto" || transport === "app-server")
    ? "app-server"
    : agent?.supports_acp && (transport === "acp" || (transport === "auto" && preferAcp)) ? "acp" : "stream-json";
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

export const inspectorRuns: InspectorActions<
  "runAgent" | "cancelActiveRun" | "respondApproval" | "setApprovalDraftEdits" | "answerQuestion"
> = (set, get, requests) => ({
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
    if (!codingAgent?.available) return;
    const codingOptions = codingRunOptions(codingAgent, isCode ? draft.codingTransport : "auto",
      isCode ? draft.codingPermissionMode : "read-only");
    if (!isCode && !codingOptions.permissions.includes("read-only")) return;
    const codingModel = isCode && codingOptions.supportsModel ? draft.codingModel.trim() : "";
    const focusedNodeId = useCanvasStore.getState().selectedNodeId;
    const model = codingModel || draft.selectedCodingAgent;

    const workspaceDir = workspace?.workspace_dir ?? null;
    const request = ++requests.run;
    const isCurrentRun = () =>
      requests.run === request && useWorkspaceStore.getState().client === client &&
      (useWorkspaceStore.getState().workspace?.workspace_dir ?? null) === workspaceDir;
    const refreshRunCanvas = () =>
      useCanvasStore.getState().activeCanvasId === activeCanvasId
        ? useCanvasStore.getState().refreshActiveCanvas()
        : Promise.resolve();
    requests.history += 1;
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
    const request = requests.run;
    const scope = get().runScope;
    if (!client || !scope?.runId || scope.workspaceDir !== (workspace?.workspace_dir ?? null)) return;
    try {
      await client.cancelAgentRun(scope.runId);
      if (request !== requests.run) return;
      pushToast(locale === "zh" ? "正在取消运行…" : "Cancelling run…", "info");
    } catch (err) {
      if (request !== requests.run) return;
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  respondApproval: async (approved, reason = "", approveAllInRun = false) => {
    const { pushToast, locale, workspace, client } = useWorkspaceStore.getState();
    const request = requests.run;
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
      if (request !== requests.run) return;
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
      if (request !== requests.run) return;
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  setApprovalDraftEdits: (approvalDraftEdits) => set({ approvalDraftEdits }),

  answerQuestion: async (answers, skipped = false, attachments) => {
    const { pushToast, locale, workspace, client } = useWorkspaceStore.getState();
    const request = requests.run;
    const { pendingQuestion: pending, runScope } = get();
    if (!client || !pending || runScope?.runId !== pending.run_id ||
        runScope.workspaceDir !== (workspace?.workspace_dir ?? null)) return;
    try {
      await useAgentThreadsStore.getState().answer(pending.run_id, {
        question_id: pending.question_id, attachments,
        answers,
        skipped,
      });
      if (get().pendingQuestion === pending) set({ pendingQuestion: null });
      if (request !== requests.run) return;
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
      if (request !== requests.run) return;
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },
});
