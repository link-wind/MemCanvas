import {
  AlertCircle,
  ArrowLeft,
  ArrowUp,
  Check,
  CheckCircle2,
  ChevronRight,
  Copy,
  Cpu,
  Eye,
  History,
  Loader2,
  Lock,
  Plus,
  Shield,
  Sparkles,
  Square,
  XCircle,
  Zap,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import type { NodeModel } from "../../api/types";
import { Button, cn, Disclosure, IconButton, isImeComposing, SegmentedControl, SelectMenu } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import {
  codingRunOptions,
  type AgentPermissionMode,
  useInspectorStore,
} from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import {
  AgentProcessView,
  describeToolCall,
  extractCanvasChanges,
  type TraceStepView,
} from "./AgentTraceList";
import { ApprovalReviewCard } from "./ApprovalReviewCard";
import { CodeModeControls } from "./CodeModeControls";
import { CodingSummaryCard } from "./CodingSummaryCard";
import { MarkdownView } from "./MarkdownView";
import { QuestionOptionCard } from "./QuestionOptionCard";

export function AgentRunTab() {
  const locale = useWorkspaceStore((s) => s.locale);
  const client = useWorkspaceStore((s) => s.client);
  const providers = useWorkspaceStore((s) => s.providers);
  const selectedProvider = useWorkspaceStore((s) => s.selectedProvider);
  const selectProvider = useWorkspaceStore((s) => s.selectProvider);
  const models = useWorkspaceStore((s) => s.models);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const gitBound = useWorkspaceStore((s) => Boolean(s.repoStatus?.bound && s.repoStatus.is_git_repo !== false));
  const codingAgents = useWorkspaceStore((s) => s.codingAgents);

  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);
  const detail = useCanvasStore((s) => s.detail);
  const isReplay = useCanvasStore((s) => s.replaySnapshot !== null || s.loadingReplay);
  const selectedNodeId = useCanvasStore((s) => s.selectedNodeId);
  const setSelectedNodeId = useCanvasStore((s) => s.setSelectedNodeId);
  const setHoveredNodeId = useCanvasStore((s) => s.setHoveredNodeId);
  const expandCapsule = useCanvasStore((s) => s.expandCapsule);
  const upsertNode = useCanvasStore((s) => s.upsertNode);

  const selectedModel = useInspectorStore((s) => s.selectedModel);
  const agentPrompt = useInspectorStore((s) => s.agentPrompt);
  const activeRunPrompt = useInspectorStore((s) => s.activeRunPrompt);
  const agentRunning = useInspectorStore((s) => s.agentRunning);
  const runScope = useInspectorStore((s) => s.runScope);
  const activeRunId = runScope?.runId;
  const copilotMode = useInspectorStore((s) => s.copilotMode);
  const selectedCodingAgent = useInspectorStore((s) => s.selectedCodingAgent);
  const liveCodingSummary = useInspectorStore((s) => s.liveCodingSummary);
  const permissionMode = useInspectorStore((s) => s.permissionMode);
  const codingPermissionMode = useInspectorStore((s) => s.codingPermissionMode);
  const setCodingPermissionMode = useInspectorStore((s) => s.setCodingPermissionMode);
  const codingTransport = useInspectorStore((s) => s.codingTransport);
  const codingOptions = codingRunOptions(
    codingAgents.find((agent) => agent.id === selectedCodingAgent),
    codingTransport,
    codingPermissionMode,
  );
  const streamingText = useInspectorStore((s) => s.streamingText);
  const streamingReasoning = useInspectorStore((s) => s.streamingReasoning);
  const liveSteps = useInspectorStore((s) => s.liveSteps);
  const pendingApproval = useInspectorStore((s) => s.pendingApproval);
  const pendingQuestion = useInspectorStore((s) => s.pendingQuestion);
  const draftMode = useInspectorStore((s) => s.draftMode);
  const runHistory = useInspectorStore((s) => s.runHistory);
  const activeRunIndex = useInspectorStore((s) => s.activeRunIndex);

  const setSelectedModel = useInspectorStore((s) => s.setSelectedModel);
  const setAgentPrompt = useInspectorStore((s) => s.setAgentPrompt);
  const setPermissionMode = useInspectorStore((s) => s.setPermissionMode);
  const setCopilotMode = useInspectorStore((s) => s.setCopilotMode);
  const setRightPanelMode = useInspectorStore((s) => s.setRightPanelMode);
  const setActiveRunIndex = useInspectorStore((s) => s.setActiveRunIndex);
  const startNewAgentDraft = useInspectorStore((s) => s.startNewAgentDraft);
  const loadCanvasRuns = useInspectorStore((s) => s.loadCanvasRuns);
  const runAgent = useInspectorStore((s) => s.runAgent);
  const cancelActiveRun = useInspectorStore((s) => s.cancelActiveRun);
  const respondApproval = useInspectorStore((s) => s.respondApproval);
  const answerQuestion = useInspectorStore((s) => s.answerQuestion);

  const t = TRANSLATIONS[locale];
  const [promptExpanded, setPromptExpanded] = useState(false);
  const [copiedAnswer, setCopiedAnswer] = useState(false);
  const [remoteApproval, setRemoteApproval] = useState<{
    approvalId: string;
    nodes: NodeModel[];
  } | null>(null);

  const approvalCanvasId = runScope?.canvasId;
  const detailCanvasId = detail?.canvas.id;
  const approvalId = pendingApproval?.approval_id;
  useEffect(() => {
    if (!client || !approvalId || !approvalCanvasId || approvalCanvasId === detailCanvasId) return;
    let current = true;
    void client.getCanvasDetail(approvalCanvasId).then(({ nodes }) => {
      if (current) setRemoteApproval({ approvalId, nodes: nodes.filter((node) => node.status !== "archived") });
    }).catch(() => {});
    return () => { current = false; };
  }, [client, approvalId, approvalCanvasId, detailCanvasId]);

  useEffect(() => {
    if (activeCanvasId && !useInspectorStore.getState().agentRunning) {
      void loadCanvasRuns(activeCanvasId);
    }
  }, [activeCanvasId, loadCanvasRuns]);

  const discoveredToolModels = useMemo(() => {
    const toolCapable = models.filter((m) => m.tool_call);
    return toolCapable.length > 0 ? toolCapable : models;
  }, [models]);

  useEffect(() => {
    if (discoveredToolModels.length === 0) return;
    const valid = discoveredToolModels.some((m) => m.id === selectedModel);
    if (!selectedModel || !valid) {
      setSelectedModel(discoveredToolModels[0].id);
    }
  }, [selectedModel, discoveredToolModels, setSelectedModel]);

  const activeNodes = useMemo(
    () => (detail ? detail.nodes.filter((n) => n.status !== "archived") : []),
    [detail]
  );

  const nodeTitleById = useMemo(
    () => new Map(activeNodes.map((n) => [n.id, n.title])),
    [activeNodes]
  );

  const zh = locale === "zh";
  const isCode = agentRunning && runScope ? runScope.mode === "code" : gitBound && copilotMode === "code";
  const selectedRecord = !draftMode ? runHistory[activeRunIndex] : undefined;
  const savedCodingSummary = selectedRecord?.result.coding_summary ?? selectedRecord?.result.cost?.coding_summary;
  const recordMode = selectedRecord?.mode ?? (savedCodingSummary ? "code" : "architect");
  const activeRecord = recordMode === (isCode ? "code" : "architect") ? selectedRecord : undefined;
  const codingSummary = isCode && !draftMode ? liveCodingSummary ?? savedCodingSummary : null;
  const summaryCard = codingSummary && (
    <CodingSummaryCard key={activeRecord?.id ?? activeRunId} summary={codingSummary} status={activeRecord?.status} />
  );
  const canRun = !agentRunning && Boolean(activeCanvasId && agentPrompt.trim()) &&
    (!isCode || codingAgents.some((agent) => agent.id === selectedCodingAgent && agent.available));
  const promptLabel = isCode ? (zh ? "编码任务" : "Coding task") : t.agentPlaceholder;
  const selectedNode = useMemo(
    () => activeNodes.find((n) => n.id === selectedNodeId) ?? null,
    [activeNodes, selectedNodeId]
  );

  useEffect(() => {
    setPromptExpanded(false);
  }, [activeRunIndex, agentRunning]);

  const displaySteps: TraceStepView[] = useMemo(() => {
    if (agentRunning) return liveSteps;
    return activeRecord?.result.traces ?? [];
  }, [agentRunning, liveSteps, activeRecord]);

  const canvasChanges = useMemo(
    () => extractCanvasChanges(displaySteps, activeNodes),
    [displaySteps, activeNodes]
  );

  const latestLiveTool = useMemo(() => {
    for (let i = liveSteps.length - 1; i >= 0; i -= 1) {
      const calls = liveSteps[i].tool_calls;
      if (calls.length > 0) {
        return calls[calls.length - 1];
      }
    }
    return null;
  }, [liveSteps]);

  const starterActions = useMemo(
    () =>
      locale === "zh"
        ? [
            {
              label: "梳理架构与补全开源参照",
              prompt:
                "请梳理当前画布的系统架构，检索成熟的开源参照项目并挂载到对应模块，标注核心依赖关系。",
            },
            {
              label: "检查边界约束与代码漂移",
              prompt:
                "请运行画布体检，检查是否存在未闭合的约束、反例或源码漂移，并给出具体修复建议。",
            },
            {
              label: "细化模块并生成交互原型",
              prompt:
                "请先用选项卡片和我确认要优先细化的模块与目标平台，再生成交互原型挂载到画布上。",
            },
          ]
        : [
            {
              label: "Map architecture & open-source refs",
              prompt:
                "Audit the architecture on this canvas, find mature open-source references, and mount them onto relevant modules.",
            },
            {
              label: "Audit caveats & code drift",
              prompt:
                "Run canvas lint, check undisclosed constraints or stale code_ref drift, and recommend targeted fixes.",
            },
            {
              label: "Design UI mockup & attach",
              prompt:
                "Ask me via option cards which module & platform to prioritize, then attach an interactive HTML prototype onto the canvas.",
            },
          ],
    [locale]
  );

  const providerOptions = useMemo(
    () =>
      providers.map((p) => ({
        value: p.name,
        label: p.name,
        description: p.configured
          ? p.base_url
          : locale === "zh"
            ? "未配置密钥"
            : "API key not set",
      })),
    [providers, locale]
  );

  const fallbackModelLabel =
    selectedProvider === "openai"
      ? "gpt-4o-mini"
      : selectedProvider === "deepseek"
        ? "deepseek-chat"
        : "deepseek-v3.2";

  const modelOptions = useMemo(
    () =>
      discoveredToolModels.length > 0
        ? discoveredToolModels.slice(0, 25).map((m) => ({
            value: m.id,
            label: m.display_name || m.id,
          }))
        : [
            {
              value: selectedModel || fallbackModelLabel,
              label: selectedModel || fallbackModelLabel,
            },
          ],
    [discoveredToolModels, selectedModel, fallbackModelLabel]
  );

  const permissionOptions = useMemo(
    () => [
      {
        value: "read-only" as AgentPermissionMode,
        label: locale === "zh" ? "只读" : "Read-only",
        icon: <Lock size={12} aria-hidden="true" />,
      },
      {
        value: "ask" as AgentPermissionMode,
        label: locale === "zh" ? "审批" : "Ask",
        icon: <Shield size={12} className="text-accent-link" aria-hidden="true" />,
      },
      {
        value: "auto" as AgentPermissionMode,
        label: locale === "zh" ? "自动" : "Auto",
        icon: <Zap size={12} className="text-question-ink" aria-hidden="true" />,
      },
    ],
    [locale]
  );

  const focusNodeById = (nodeId: string) => {
    if (activeNodes.some((n) => n.id === nodeId)) {
      setSelectedNodeId(nodeId);
      setRightPanelMode("auto");
    }
  };

  const focusFromToolArgs = (args: Record<string, unknown>, toolName: string) => {
    const nodeId =
      typeof args.node_id === "string"
        ? args.node_id
        : typeof args.capsule_node_id === "string"
          ? args.capsule_node_id
          : null;
    if (nodeId && activeNodes.some((n) => n.id === nodeId)) {
      setSelectedNodeId(nodeId);
      setRightPanelMode("auto");
      pushToast(`${toolName}`, "info");
      return;
    }
    const capsuleId = typeof args.capsule_id === "string" ? args.capsule_id : null;
    if (capsuleId) {
      const capNode = activeNodes.find((n) => n.metadata.capsule_id === capsuleId);
      if (capNode) setSelectedNodeId(capNode.id);
      void expandCapsule(capsuleId);
    }
  };

  const handleCopyFinalAnswer = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedAnswer(true);
      window.setTimeout(() => setCopiedAnswer(false), 1500);
    } catch {
      pushToast(locale === "zh" ? "复制失败" : "Copy failed", "error");
    }
  };

  const hasSessionView = agentRunning || Boolean(activeRecord);
  const currentPromptText = agentRunning ? activeRunPrompt : activeRecord?.prompt ?? "";
  const activeAnswerText = agentRunning
    ? streamingText
    : activeRecord?.result.final_answer ?? "";

  const priorModeRuns = useMemo(() => {
    const targetMode = isCode ? "code" : "architect";
    return runHistory
      .map((rec, idx) => ({ rec, idx }))
      .filter(({ rec, idx }) => {
        const recSummary = rec.result.coding_summary ?? rec.result.cost?.coding_summary;
        const m = rec.mode ?? (recSummary ? "code" : "architect");
        if (m !== targetMode) return false;
        if (!agentRunning && !draftMode && idx === activeRunIndex) return false;
        return true;
      })
      .reverse();
  }, [runHistory, isCode, agentRunning, draftMode, activeRunIndex]);

  const liveStatusText = useMemo(() => {
    if (pendingQuestion) {
      return locale === "zh" ? "等待你的选项确认…" : "Waiting for your selection…";
    }
    if (pendingApproval) {
      return locale === "zh" ? "等待批准写入…" : "Waiting for write approval…";
    }
    if (latestLiveTool) {
      const desc = describeToolCall(latestLiveTool, nodeTitleById, locale);
      if (latestLiveTool.status === "running") {
        return `${desc.label}${desc.detail ? ` · ${desc.detail}` : ""}`;
      }
      return locale === "zh"
        ? `已完成 ${desc.label}，继续整理…`
        : `Finished ${desc.label}, synthesizing…`;
    }
    if (isCode) return zh ? "编码 Agent 正在运行…" : "Coding agent is running…";
    return zh ? "正在分析画布与指令…" : "Analyzing canvas…";
  }, [pendingQuestion, pendingApproval, latestLiveTool, nodeTitleById, locale, isCode, zh]);

  const header = (
    <>
      <div className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-border-subtle px-4">
        <div className="flex min-w-0 items-center gap-2">
          {selectedNode ? (
            <button
              type="button"
              onClick={() => setRightPanelMode("auto")}
              className="inline-flex items-center gap-1.5 rounded-sm px-2 py-1 text-[13.5px] font-medium text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
            >
              <ArrowLeft size={15} aria-hidden="true" />
              <span className="max-w-[170px] truncate">{selectedNode.title}</span>
            </button>
          ) : (
            <span className="inline-flex items-center gap-2 text-sm font-semibold text-ink-primary">
              <span>Agent</span>
              {agentRunning && (
                <span className="h-2 w-2 rounded-full bg-accent-link" aria-hidden="true" />
              )}
            </span>
          )}
        </div>

        <div className="flex items-center gap-1">
          {detail && (
            <button
              type="button"
              onClick={() => setRightPanelMode("context")}
              title={
                locale === "zh"
                  ? "预览并调整本次发给 AI 的画布上下文"
                  : "Preview & tune what AI sees from this canvas"
              }
              className="inline-flex h-7 items-center gap-1 rounded-sm border border-border-subtle bg-surface-subtle px-2 text-xs font-medium text-ink-secondary transition-colors hover:border-border-default hover:text-ink-primary cursor-pointer"
            >
              <Eye size={13} aria-hidden="true" />
              <span>{locale === "zh" ? "AI 上下文" : "AI Context"}</span>
            </button>
          )}
          {(hasSessionView || codingSummary) && !agentRunning && (
            <IconButton
              aria-label={locale === "zh" ? "新对话" : "New prompt"}
              title={locale === "zh" ? "新对话" : "New prompt"}
              size="sm"
              onClick={startNewAgentDraft}
            >
              <Plus size={15} aria-hidden="true" />
            </IconButton>
          )}
          {runHistory.length > 0 && !agentRunning && (
            <SelectMenu
              ariaLabel="Run history"
              value={String(activeRunIndex)}
              onSelect={(v) => setActiveRunIndex(Number(v))}
              align="end"
              size="xs"
              variant="ghost"
              leadingIcon={<History size={14} className="text-ink-muted" aria-hidden="true" />}
              triggerLabel={`#${runHistory.length - activeRunIndex}`}
              options={runHistory.map((rec, idx) => ({
                value: String(idx),
                label: `#${runHistory.length - idx} · ${rec.createdAt}`,
                description: rec.prompt.slice(0, 44),
              }))}
            />
          )}
        </div>
      </div>

    </>
  );

  const hasInteractiveSlot = Boolean(pendingQuestion || pendingApproval);

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {header}

      <div className="min-h-[140px] flex-1 space-y-3 overflow-y-auto px-4 py-3.5">
        {agentRunning && runScope && runScope.canvasId !== activeCanvasId && (
          <div className="flex items-center justify-between gap-2 rounded-md border border-border-subtle bg-surface-subtle px-3 py-2">
            <p role="status" className="m-0 min-w-0 truncate text-xs text-ink-secondary" title={runScope.canvasTitle}>
              {zh ? `运行所在画布 · ${runScope.canvasTitle}` : `Run started on ${runScope.canvasTitle}`}
            </p>
            <Button size="sm" className="shrink-0" onClick={() => void selectCanvas(runScope.canvasId)}>
              {zh ? "返回运行画布" : "Return to run canvas"}
            </Button>
          </div>
        )}
        {isCode && !agentRunning && <CodeModeControls />}
        {hasSessionView ? (
          <div className="space-y-3">
            {/* Prior Turns Timeline (chronological, compactly collapsible so multi-turn context stays visible) */}
            {priorModeRuns.length > 0 && (
              <Disclosure
                className="rounded-md border border-border-subtle bg-surface-subtle/70 px-2.5 py-1.5"
                summary={
                  zh
                    ? `此前对话轮次（${priorModeRuns.length}）`
                    : `Earlier turns (${priorModeRuns.length})`
                }
                summaryClassName="text-xs font-medium text-ink-muted hover:text-ink-primary"
                contentClassName="mt-2 space-y-2 border-t border-border-subtle pt-2"
              >
                <ol className="m-0 list-none space-y-2 p-0">
                  {priorModeRuns.map(({ rec, idx }) => {
                    const turnNumber = runHistory.length - idx;
                    const previewAnswer = (rec.result.final_answer || "").trim();
                    return (
                      <li key={rec.id}>
                        <button
                          type="button"
                          onClick={() => setActiveRunIndex(idx)}
                          className="block w-full rounded-sm border border-border-subtle bg-surface px-2.5 py-2 text-left transition-colors hover:border-border-strong cursor-pointer"
                        >
                          <div className="flex items-center justify-between gap-2 text-[11px] text-ink-muted">
                            <span className="mc-tabular font-mono font-semibold text-ink-secondary">
                              #{turnNumber}
                            </span>
                            <span className="truncate">
                              {rec.result.steps_taken} {zh ? "步" : "steps"} · {rec.createdAt}
                            </span>
                          </div>
                          <div className="mt-1 line-clamp-1 text-xs font-medium text-ink-primary">
                            {rec.prompt}
                          </div>
                          {previewAnswer && (
                            <p className="m-0 mt-0.5 line-clamp-2 text-[11.5px] leading-snug text-ink-secondary">
                              {previewAnswer}
                            </p>
                          )}
                        </button>
                      </li>
                    );
                  })}
                </ol>
              </Disclosure>
            )}

            {/* Compact User Prompt */}
            {currentPromptText && (
              <button
                type="button"
                onClick={() => setPromptExpanded((v) => !v)}
                className="block w-full rounded-md bg-surface-muted px-3.5 py-2.5 text-left text-[13.5px] leading-relaxed text-ink-primary transition-colors hover:bg-surface-muted/80 cursor-pointer"
              >
                <span className={cn(!promptExpanded && "line-clamp-2")}>{currentPromptText}</span>
              </button>
            )}

            {/* Collapsible Execution Progress / Steps Disclosure (borderless, collapsed by default) */}
            <details className="mc-disclosure">
              <summary className="flex items-center justify-between gap-2 rounded-sm px-1.5 py-1.5 text-xs text-ink-secondary transition-colors hover:bg-surface-subtle hover:text-ink-primary">
                <span className="flex min-w-0 items-center gap-2">
                  <ChevronRight
                    size={13}
                    className="mc-chevron shrink-0 text-icon-muted"
                    aria-hidden="true"
                  />
                  {agentRunning || activeRecord?.status === "running" ? (
                    <Loader2
                      size={13}
                      className="shrink-0 animate-spin text-accent-link"
                      aria-hidden="true"
                    />
                  ) : activeRecord?.status === "failed" ? (
                    <XCircle
                      size={13}
                      className="shrink-0 text-danger-ink"
                      aria-hidden="true"
                    />
                  ) : activeRecord?.status === "cancelled" || activeRecord?.status === "interrupted" ? (
                    <AlertCircle
                      size={13}
                      className="shrink-0 text-warning-ink"
                      aria-hidden="true"
                    />
                  ) : (
                    <CheckCircle2
                      size={13}
                      className="shrink-0 text-success-accent"
                      aria-hidden="true"
                    />
                  )}
                  <span className="truncate font-medium">
                    {agentRunning
                      ? liveStatusText
                      : activeRecord
                        ? `${locale === "zh" ? `${activeRecord.result.steps_taken} 步` : `${activeRecord.result.steps_taken} steps`}${
                            canvasChanges.total > 0
                              ? locale === "zh"
                                ? ` · 改动 ${canvasChanges.total} 项`
                                : ` · ${canvasChanges.total} changes`
                              : ""
                          }${
                            activeRecord.status === "running"
                              ? locale === "zh"
                                ? " · 运行中"
                                : " · running"
                              : activeRecord.status === "failed"
                                ? locale === "zh"
                                  ? " · 失败"
                                  : " · failed"
                                : ""
                          }`
                        : ""}
                  </span>
                </span>
                {agentRunning && (
                  <Button
                    variant="danger"
                    size="sm"
                    className="h-7 shrink-0 px-2.5 text-xs"
                    disabled={!activeRunId || Boolean(liveCodingSummary)}
                    onClick={(e) => {
                      e.preventDefault();
                      void cancelActiveRun();
                    }}
                  >
                    <Square size={10} aria-hidden="true" />
                    {locale === "zh" ? "停止" : "Stop"}
                  </Button>
                )}
              </summary>

              <div className="mt-1.5 pl-4 border-l border-border-subtle py-1">
                <AgentProcessView
                  steps={displaySteps}
                  nodes={activeNodes}
                  locale={locale}
                  costMeta={
                    !agentRunning && activeRecord
                      ? {
                          steps: activeRecord.result.steps_taken,
                          tokens:
                            activeRecord.result.cost.prompt_tokens +
                            activeRecord.result.cost.completion_tokens,
                          costUsd: activeRecord.result.cost.estimated_cost_usd,
                          terminatedReason: activeRecord.result.terminated_reason,
                        }
                      : undefined
                  }
                  onFocusTool={focusFromToolArgs}
                />
              </div>
            </details>

            {/* Optional Collapsible Reasoning Trace (borderless) */}
            {agentRunning && streamingReasoning.trim() && (
              <details className="mc-disclosure">
                <summary className="flex items-center gap-1.5 rounded-sm px-1.5 py-1.5 text-xs font-medium text-ink-muted transition-colors hover:bg-surface-subtle hover:text-ink-primary">
                  <ChevronRight size={13} className="mc-chevron shrink-0" aria-hidden="true" />
                  <span>{locale === "zh" ? "思考过程" : "Reasoning"}</span>
                </summary>
                <div className="mt-1 max-h-40 overflow-y-auto border-l border-border-subtle pl-3 py-1 text-xs leading-relaxed whitespace-pre-wrap text-ink-secondary">
                  {streamingReasoning}
                </div>
              </details>
            )}

            {/* Rendered GFM Markdown Output (clean borderless prose directly on panel) */}
            {activeAnswerText.trim() ? (
              <div className="space-y-2.5">
                <div className="px-0.5 py-0.5">
                  <MarkdownView
                    content={activeAnswerText}
                    nodes={activeNodes}
                    onFocusNode={focusNodeById}
                    onHoverNode={setHoveredNodeId}
                  />
                </div>

                {!agentRunning && activeRecord && (
                  <div className="flex items-center justify-end gap-1 pt-0.5">
                    <button
                      type="button"
                      onClick={() => void handleCopyFinalAnswer(activeAnswerText)}
                      className="inline-flex items-center gap-1 rounded-sm px-2 py-1 text-xs font-medium text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
                    >
                      {copiedAnswer ? (
                        <Check size={12} aria-hidden="true" />
                      ) : (
                        <Copy size={12} aria-hidden="true" />
                      )}
                      <span>
                        {copiedAnswer
                          ? locale === "zh"
                            ? "已复制"
                            : "Copied"
                          : locale === "zh"
                            ? "复制"
                            : "Copy"}
                      </span>
                    </button>
                    {!isReplay && (
                      <button
                        type="button"
                        onClick={async () => {
                          const created = await upsertNode({
                            kind: "decision",
                            progress: "verified",
                            title: activeRecord.prompt.slice(0, 48),
                            content: activeAnswerText.slice(0, 800),
                          });
                          if (created) pushToast(created.title, "success");
                        }}
                        className="inline-flex items-center gap-1 rounded-sm px-2 py-1 text-xs font-medium text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
                      >
                        <Plus size={12} aria-hidden="true" />
                        <span>{locale === "zh" ? "存为节点" : "Save"}</span>
                      </button>
                    )}
                  </div>
                )}
              </div>
            ) : !agentRunning && activeRecord && (!codingSummary || activeRecord.status === "failed") ? (
              activeRecord.status === "failed" ? (
                <div className="rounded-md border border-danger-border bg-danger-bg px-3.5 py-2.5 text-xs text-danger-ink">
                  {locale === "zh"
                    ? `请求失败：${activeRecord.result.terminated_reason || "请检查模型配置或稍后重试"}`
                    : `Request failed: ${activeRecord.result.terminated_reason || "check provider settings and retry"}`}
                </div>
              ) : activeRecord.status === "running" ? (
                <div className="flex items-center justify-between gap-2 rounded-md border border-border-subtle bg-surface-subtle px-3.5 py-2.5 text-xs text-ink-secondary">
                  <span>
                    {locale === "zh"
                      ? "该任务仍在后台等待或执行中。"
                      : "This run is still active in the background."}
                  </span>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      const client = useWorkspaceStore.getState().client;
                      if (client) {
                        void client
                          .cancelAgentRun(activeRecord.id)
                          .then(() => {
                            if (activeCanvasId) void loadCanvasRuns(activeCanvasId);
                          })
                          .catch(() => {});
                      }
                    }}
                  >
                    {locale === "zh" ? "停止" : "Stop"}
                  </Button>
                </div>
              ) : activeRecord.status === "cancelled" || activeRecord.status === "interrupted" ? (
                <div className="rounded-md border border-border-subtle bg-surface-subtle px-3.5 py-2 text-xs text-ink-muted">
                  {locale === "zh" ? "本次对话已停止。" : "Conversation stopped."}
                </div>
              ) : displaySteps.some((s) => s.tool_calls.length > 0) ? (
                <div className="rounded-md border border-border-subtle bg-surface-subtle px-3.5 py-2 text-xs text-ink-secondary">
                  {locale === "zh"
                    ? "已完成画布操作，可展开上方步骤查看详情。"
                    : "Canvas updates completed. Expand the steps above for details."}
                </div>
              ) : null
            ) : null}
          </div>
        ) : !isCode ? (
          /* Clean Actionable Starter State */
          <div className="flex h-full flex-col justify-end gap-2 pb-1">
            {starterActions.map((act) => (
              <button
                key={act.label}
                type="button"
                onClick={() => setAgentPrompt(act.prompt)}
                className="flex items-center gap-2.5 rounded-md border border-border-subtle bg-surface-subtle px-3.5 py-2.5 text-left text-[13.5px] font-medium text-ink-secondary transition-colors hover:border-border-default hover:bg-surface hover:text-ink-primary cursor-pointer"
              >
                <Sparkles size={15} className="shrink-0 text-icon-muted" aria-hidden="true" />
                <span className="truncate">{act.label}</span>
              </button>
            ))}
          </div>
        ) : null}
        {summaryCard}
      </div>

      {/* Docked Interactive Slot: Option Cards (`ask_user`) or Write Approval (`ApprovalReviewCard`) */}
      {pendingQuestion ? (
        <QuestionOptionCard
          pending={pendingQuestion}
          locale={locale}
          onSubmit={answerQuestion}
        />
      ) : pendingApproval ? (
        <ApprovalReviewCard
          pending={pendingApproval}
          nodes={approvalCanvasId && approvalCanvasId !== detailCanvasId
            ? (remoteApproval?.approvalId === approvalId ? remoteApproval?.nodes ?? [] : [])
            : activeNodes}
          locale={locale}
          onRespond={respondApproval}
        />
      ) : null}

      {/* Unified Zero-Native-Select Composer (compacts automatically while approval/question card is docked) */}
      <div
        className={cn(
          "shrink-0 border-t border-border-subtle bg-surface",
          hasInteractiveSlot ? "px-3.5 py-2" : "p-3.5"
        )}
      >
        <div
          className={cn(
            "rounded-md border border-border-default bg-surface-subtle transition-colors focus-within:border-accent-primary focus-within:bg-surface",
            hasInteractiveSlot ? "p-2" : "p-2.5"
          )}
        >
          <label htmlFor="agent-prompt-input" className="sr-only">
            {promptLabel}
          </label>
          <textarea
            id="agent-prompt-input"
            rows={hasInteractiveSlot ? 1 : 2}
            value={agentPrompt}
            onChange={(e) => setAgentPrompt(e.target.value)}
            placeholder={
              isCode
                ? (zh ? "描述要实现或修复的内容…" : "Describe what to implement or fix…")
                : (zh ? "输入指令，⌘Enter 发送..." : "Ask Agent, ⌘Enter to send...")
            }
            onKeyDown={(e) => {
              if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && !isImeComposing(e) && canRun) {
                e.preventDefault();
                void runAgent();
              }
            }}
            className="w-full resize-none border-none bg-transparent text-[14px] leading-relaxed text-ink-primary placeholder:text-ink-placeholder focus:outline-none"
          />

          {!isCode && !hasInteractiveSlot && (
            <Disclosure
              className="mb-2 text-xs text-ink-secondary"
              summary={zh ? "模型选项" : "Model options"}
              summaryClassName="w-fit rounded-sm px-1 py-1"
            >
              <fieldset disabled={agentRunning} className="m-0 flex min-w-0 flex-wrap gap-1.5 border-0 p-0 pt-1">
                {providerOptions.length > 1 && (
                  <SelectMenu
                    ariaLabel={zh ? "服务商" : "Provider"}
                    value={selectedProvider}
                    options={providerOptions}
                    onSelect={(next) => { setSelectedModel(""); void selectProvider(next); }}
                    placement="top"
                    size="xs"
                    variant="subtle"
                  />
                )}
                <SelectMenu
                  ariaLabel={zh ? "模型" : "Model"}
                  value={selectedModel || modelOptions[0]?.value}
                  options={modelOptions}
                  onSelect={setSelectedModel}
                  placement="top"
                  size="xs"
                  variant="subtle"
                  leadingIcon={<Cpu size={13} aria-hidden="true" />}
                />
              </fieldset>
            </Disclosure>
          )}

          <div className="mt-2 flex items-center justify-between gap-2 border-t border-border-subtle pt-2">
            <fieldset disabled={agentRunning} className="m-0 flex min-w-0 flex-wrap items-center gap-1.5 border-0 p-0">
              {gitBound && (
                <SegmentedControl
                  ariaLabel={zh ? "Copilot 模式" : "Copilot mode"}
                  value={copilotMode}
                  onChange={setCopilotMode}
                  size="xs"
                  options={[
                    { value: "architect", label: zh ? "架构" : "Architect" },
                    { value: "code", label: zh ? "编码" : "Code" },
                  ]}
                />
              )}
              <SelectMenu
                ariaLabel={zh ? "权限模式" : "Safety mode"}
                value={isCode ? codingOptions.permission : permissionMode}
                options={isCode ? permissionOptions.map((option) => ({
                  ...option,
                  disabled: !codingOptions.permissions.includes(option.value),
                })) : permissionOptions}
                onSelect={isCode ? setCodingPermissionMode : setPermissionMode}
                placement="top"
                align="end"
                size="xs"
                variant="subtle"
              />
            </fieldset>

            <button
              type="button"
              aria-label={agentRunning ? t.runningAgentBtn : t.runAgentBtn}
              disabled={!canRun}
              onClick={() => void runAgent()}
              className={cn(
                "ml-auto inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-accent-primary text-accent-primary-ink transition-colors hover:bg-accent-primary-hover cursor-pointer disabled:opacity-35 disabled:cursor-not-allowed"
              )}
            >
              {agentRunning ? (
                <Loader2 size={15} className="animate-spin" aria-hidden="true" />
              ) : (
                <ArrowUp size={15} aria-hidden="true" />
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
