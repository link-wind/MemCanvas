import {
  ArrowUp,
  BookMarked,
  Bot,
  CheckCircle2,
  ChevronRight,
  Download,
  Loader2,
  Lock,
  Plus,
  Shield,
  ShieldAlert,
  SlidersHorizontal,
  Square,
  XCircle,
  Zap,
} from "lucide-react";
import { useEffect, useMemo } from "react";

import { Badge, Button, cn, EmptyState } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import {
  type AgentPermissionMode,
  useInspectorStore,
} from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { CompilerLensTab } from "./CompilerLensTab";

export function AgentRunTab() {
  const locale = useWorkspaceStore((s) => s.locale);
  const models = useWorkspaceStore((s) => s.models);
  const skills = useWorkspaceStore((s) => s.skills);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const detail = useCanvasStore((s) => s.detail);
  const setSelectedNodeId = useCanvasStore((s) => s.setSelectedNodeId);
  const expandCapsule = useCanvasStore((s) => s.expandCapsule);
  const upsertNode = useCanvasStore((s) => s.upsertNode);

  const selectedModel = useInspectorStore((s) => s.selectedModel);
  const selectedSkillId = useInspectorStore((s) => s.selectedSkillId);
  const agentPrompt = useInspectorStore((s) => s.agentPrompt);
  const agentRunning = useInspectorStore((s) => s.agentRunning);
  const permissionMode = useInspectorStore((s) => s.permissionMode);
  const compilerLensOpen = useInspectorStore((s) => s.compilerLensOpen);
  const streamingText = useInspectorStore((s) => s.streamingText);
  const liveSteps = useInspectorStore((s) => s.liveSteps);
  const pendingApproval = useInspectorStore((s) => s.pendingApproval);
  const runHistory = useInspectorStore((s) => s.runHistory);
  const activeRunIndex = useInspectorStore((s) => s.activeRunIndex);
  const compileBudget = useInspectorStore((s) => s.compileBudget);

  const setSelectedModel = useInspectorStore((s) => s.setSelectedModel);
  const setSelectedSkillId = useInspectorStore((s) => s.setSelectedSkillId);
  const setAgentPrompt = useInspectorStore((s) => s.setAgentPrompt);
  const setPermissionMode = useInspectorStore((s) => s.setPermissionMode);
  const setCompilerLensOpen = useInspectorStore((s) => s.setCompilerLensOpen);
  const setActiveRunIndex = useInspectorStore((s) => s.setActiveRunIndex);
  const loadCanvasRuns = useInspectorStore((s) => s.loadCanvasRuns);
  const runAgent = useInspectorStore((s) => s.runAgent);
  const cancelActiveRun = useInspectorStore((s) => s.cancelActiveRun);
  const respondApproval = useInspectorStore((s) => s.respondApproval);
  const exportActiveRunOtlp = useInspectorStore((s) => s.exportActiveRunOtlp);

  const t = TRANSLATIONS[locale];

  useEffect(() => {
    if (activeCanvasId) {
      void loadCanvasRuns(activeCanvasId);
    }
  }, [activeCanvasId, loadCanvasRuns]);

  const discoveredToolModels = useMemo(() => {
    const toolCapable = models.filter((m) => m.tool_call);
    return toolCapable.length > 0 ? toolCapable : models;
  }, [models]);

  useEffect(() => {
    if (!selectedModel && discoveredToolModels.length > 0) {
      setSelectedModel(discoveredToolModels[0].id);
    }
  }, [selectedModel, discoveredToolModels, setSelectedModel]);

  const activeRecord = runHistory[activeRunIndex] ?? null;

  const focusFromToolArgs = (args: Record<string, unknown>, toolName: string) => {
    const nodeId =
      typeof args.node_id === "string"
        ? args.node_id
        : typeof args.capsule_node_id === "string"
          ? args.capsule_node_id
          : null;
    if (nodeId && detail?.nodes.some((n) => n.id === nodeId)) {
      setSelectedNodeId(nodeId);
      pushToast(`${toolName} → ${nodeId}`, "info");
      return;
    }
    const capsuleId = typeof args.capsule_id === "string" ? args.capsule_id : null;
    if (capsuleId) {
      const capNode = detail?.nodes.find((n) => n.metadata.capsule_id === capsuleId);
      if (capNode) setSelectedNodeId(capNode.id);
      void expandCapsule(capsuleId);
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* On-Demand Collapsible Context Compiler Lens (Native <details> disclosure) */}
      <details
        open={compilerLensOpen}
        onToggle={(e) => setCompilerLensOpen((e.currentTarget as HTMLDetailsElement).open)}
        className="mc-disclosure shrink-0 border-b border-border-subtle bg-surface-subtle"
      >
        <summary className="flex items-center justify-between gap-2 px-4 py-2 text-xs text-ink-secondary hover:text-ink-primary">
          <span className="inline-flex items-center gap-1.5 font-medium">
            <ChevronRight size={13} className="mc-chevron shrink-0 text-ink-muted" aria-hidden="true" />
            <SlidersHorizontal size={12} className="shrink-0 text-ink-muted" aria-hidden="true" />
            <span>{t.compilerLens}</span>
          </span>
          <span className="mc-tabular font-mono text-[11px] text-ink-muted">
            {compileBudget} tok
          </span>
        </summary>
        <div className="max-h-[340px] overflow-y-auto border-t border-border-subtle bg-surface">
          <CompilerLensTab />
        </div>
      </details>

      {/* Compact Run History & OTLP Export Strip */}
      {activeRecord && !agentRunning && (
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border-subtle bg-surface-subtle px-4 py-2 text-xs">
          <select
            aria-label="Run history"
            value={activeRunIndex}
            onChange={(e) => setActiveRunIndex(Number(e.target.value))}
            className="max-w-[160px] truncate rounded-sm border border-transparent bg-transparent py-0.5 font-medium text-ink-primary hover:bg-surface-muted cursor-pointer"
          >
            {runHistory.map((rec, idx) => (
              <option key={rec.id} value={idx}>
                Run #{runHistory.length - idx} · {rec.createdAt}
              </option>
            ))}
          </select>
          <div className="flex items-center gap-2">
            <span className="mc-tabular font-mono text-[11px] text-ink-muted">
              {t.runSummary(
                activeRecord.result.steps_taken,
                activeRecord.result.cost.estimated_cost_usd.toFixed(4)
              )}
            </span>
            <button
              type="button"
              title="Copy OpenTelemetry OTLP/JSON trace"
              onClick={() => void exportActiveRunOtlp()}
              className="inline-flex items-center gap-1 rounded-sm border border-border-subtle bg-surface px-1.5 py-0.5 font-mono text-[11px] text-ink-secondary hover:border-border-strong hover:text-ink-primary cursor-pointer"
            >
              <Download size={11} aria-hidden="true" />
              OTLP
            </button>
          </div>
        </div>
      )}

      {/* Scrollable Execution Feed (Live Streaming OR Persisted Run Replay) */}
      <div className="flex-1 overflow-y-auto px-4 py-4">
        {agentRunning ? (
          <div className="space-y-4">
            <div className="flex items-center justify-between text-xs text-ink-muted">
              <span className="inline-flex items-center gap-1.5 font-medium text-ink-primary">
                <Loader2 size={13} className="animate-spin text-accent-link" aria-hidden="true" />
                {locale === "zh" ? "流式执行中..." : "Streaming run..."}
              </span>
              <Button variant="danger" size="sm" onClick={() => void cancelActiveRun()}>
                <Square size={11} aria-hidden="true" />
                {locale === "zh" ? "中断" : "Cancel"}
              </Button>
            </div>

            {pendingApproval && (
              <div className="space-y-2.5 rounded-md border border-warning-border bg-warning-bg p-3 text-xs">
                <div className="flex items-center gap-1.5 font-semibold text-warning-ink">
                  <ShieldAlert size={14} aria-hidden="true" />
                  <span>
                    {locale === "zh" ? "等待人工审批 (HITL)" : "Human Approval Required"}
                  </span>
                </div>
                <div className="font-mono text-[11px] text-ink-primary">
                  {pendingApproval.name}({JSON.stringify(pendingApproval.args)})
                </div>
                <div className="flex items-center gap-2">
                  <Button
                    variant="primary"
                    size="sm"
                    onClick={() => void respondApproval(true)}
                  >
                    {locale === "zh" ? "批准执行" : "Approve"}
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => void respondApproval(false, "Rejected in UI")}
                  >
                    {locale === "zh" ? "拒绝" : "Reject"}
                  </Button>
                </div>
              </div>
            )}

            {liveSteps.length > 0 && (
              <ol className="relative m-0 list-none space-y-3 pl-4 before:absolute before:bottom-1.5 before:left-[5px] before:top-1.5 before:w-px before:bg-border-subtle">
                {liveSteps.map((st) => (
                  <li key={st.step} className="relative space-y-1.5">
                    <span
                      className="absolute -left-4 top-1 h-[11px] w-[11px] rounded-full border-2 border-accent-link bg-surface"
                      aria-hidden="true"
                    />
                    <div className="text-xs font-semibold text-ink-primary">
                      {t.stepLabel(st.step, st.compiled_tokens)}
                    </div>
                    {st.tool_calls.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {st.tool_calls.map((tc, idx) => (
                          <Badge key={idx} tone={tc.ok ? "success" : "danger"} className="font-mono">
                            {tc.name}
                          </Badge>
                        ))}
                      </div>
                    )}
                  </li>
                ))}
              </ol>
            )}

            {streamingText && (
              <pre className="m-0 whitespace-pre-wrap break-words rounded-sm border border-border-subtle bg-surface-subtle p-3 font-sans text-xs leading-relaxed text-ink-primary">
                {streamingText}
              </pre>
            )}
          </div>
        ) : activeRecord ? (
          <div className="space-y-4">
            <div className="rounded-md bg-surface-muted px-3 py-2 text-xs leading-relaxed text-ink-primary">
              {activeRecord.prompt}
            </div>

            <div className="mc-tabular flex items-center gap-3 text-[11px] text-ink-muted">
              <span>{t.tokensIn(activeRecord.result.cost.prompt_tokens)}</span>
              <span>·</span>
              <span>{t.tokensOut(activeRecord.result.cost.completion_tokens)}</span>
              <span>·</span>
              <span>{t.toolsCount(activeRecord.result.cost.tool_calls)}</span>
            </div>

            <ol className="relative m-0 list-none space-y-3 pl-4 before:absolute before:bottom-1.5 before:left-[5px] before:top-1.5 before:w-px before:bg-border-subtle">
              {activeRecord.result.traces.map((st) => (
                <li key={st.step} className="relative space-y-1.5">
                  <span
                    className="absolute -left-4 top-1 h-[11px] w-[11px] rounded-full border-2 border-accent-link bg-surface"
                    aria-hidden="true"
                  />
                  <div className="flex items-center justify-between gap-2 text-xs">
                    <span className="font-semibold text-ink-primary">
                      {t.stepLabel(st.step, st.compiled_tokens)}
                    </span>
                    {st.expansion_hint_count > 0 && (
                      <Badge tone="capsule" className="mc-tabular">
                        {st.expansion_hint_count} hints
                      </Badge>
                    )}
                  </div>

                  {st.tool_calls.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {st.tool_calls.map((tc, idx) => (
                        <button
                          key={idx}
                          type="button"
                          onClick={() => focusFromToolArgs(tc.args, tc.name)}
                          title={JSON.stringify(tc.args)}
                          className="inline-flex items-center gap-1 rounded-sm border border-border-subtle bg-surface-subtle px-2 py-0.5 font-mono text-[11px] text-ink-secondary transition-colors hover:border-accent-link hover:text-accent-link cursor-pointer"
                        >
                          {tc.ok ? (
                            <CheckCircle2
                              size={11}
                              className="text-claim-accent"
                              aria-hidden="true"
                            />
                          ) : (
                            <XCircle size={11} className="text-danger-ink" aria-hidden="true" />
                          )}
                          <span>{tc.name}</span>
                          <span className="mc-tabular text-ink-faint">{tc.token_cost}t</span>
                        </button>
                      ))}
                    </div>
                  )}
                </li>
              ))}
            </ol>

            <div className="space-y-1.5 border-t border-border-subtle pt-3">
              <div className="flex items-center justify-between gap-2">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-ink-muted">
                  {t.finalResponse}
                </div>
                {activeRecord.result.final_answer.trim() && (
                  <button
                    type="button"
                    onClick={async () => {
                      const created = await upsertNode({
                        kind: "decision",
                        progress: "verified",
                        title: activeRecord.prompt.slice(0, 48),
                        content: activeRecord.result.final_answer.slice(0, 800),
                      });
                      if (created) {
                        pushToast(
                          locale === "zh"
                            ? `已沉淀为决策节点 ${created.id}`
                            : `Saved as decision ${created.id}`,
                          "success"
                        );
                      }
                    }}
                    className="inline-flex items-center gap-1 rounded-sm border border-border-subtle bg-surface px-1.5 py-0.5 text-[11px] font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink-primary cursor-pointer"
                  >
                    <Plus size={11} aria-hidden="true" />
                    <span>{locale === "zh" ? "存为节点" : "Save Node"}</span>
                  </button>
                )}
              </div>
              <pre className="m-0 whitespace-pre-wrap break-words rounded-sm border border-border-subtle bg-surface-subtle p-3 font-sans text-xs leading-relaxed text-ink-primary">
                {activeRecord.result.final_answer}
              </pre>
            </div>
          </div>
        ) : (
          <EmptyState
            icon={<Bot size={16} aria-hidden="true" />}
            title={t.agentEmptyTitle}
            description={t.agentEmptyDesc}
          />
        )}
      </div>

      {/* Sticky Bottom AI-Native Composer */}
      <div className="shrink-0 border-t border-border-subtle bg-surface p-3">
        <div className="rounded-md border border-border-default bg-surface-subtle p-2 transition-colors focus-within:border-accent-primary focus-within:bg-surface">
          <label htmlFor="agent-prompt-input" className="sr-only">
            {t.agentPlaceholder}
          </label>
          <textarea
            id="agent-prompt-input"
            rows={2}
            value={agentPrompt}
            onChange={(e) => setAgentPrompt(e.target.value)}
            placeholder={t.agentPlaceholder}
            onKeyDown={(e) => {
              if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && !agentRunning) {
                e.preventDefault();
                void runAgent();
              }
            }}
            className="w-full resize-none border-none bg-transparent text-xs leading-relaxed text-ink-primary placeholder:text-ink-faint focus:outline-none"
          />

          {/* Optional non-binding Skill Playbook strip */}
          {skills.length > 0 && (
            <div className="mt-1 flex items-center gap-1.5 border-t border-border-subtle pt-1.5">
              <BookMarked size={11} className="shrink-0 text-ink-muted" aria-hidden="true" />
              <select
                aria-label="Optional Skill Playbook"
                value={selectedSkillId}
                onChange={(e) => setSelectedSkillId(e.target.value)}
                className="h-5 min-w-0 flex-1 truncate border-none bg-transparent text-[11px] text-ink-secondary focus:outline-none cursor-pointer"
              >
                <option value="">
                  {locale === "zh" ? "Skill 模板：默认自由模式（不限制）" : "Skill: Freeform (default)"}
                </option>
                {skills.map((s) => (
                  <option key={s.id} value={s.id} title={s.description}>
                    {s.source === "workspace" ? `[工作区] ${s.name}` : s.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div className="mt-1.5 flex items-center justify-between gap-2 border-t border-border-subtle pt-1.5">
            <div className="flex min-w-0 flex-1 items-center gap-1.5">
              {discoveredToolModels.length > 0 ? (
                <select
                  aria-label="Model"
                  value={selectedModel}
                  onChange={(e) => setSelectedModel(e.target.value)}
                  className="h-6 max-w-[140px] truncate rounded-sm border border-border-subtle bg-surface px-1.5 text-[11px] text-ink-secondary cursor-pointer"
                >
                  {discoveredToolModels.slice(0, 25).map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.display_name || m.id}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  aria-label="Model ID"
                  value={selectedModel}
                  onChange={(e) => setSelectedModel(e.target.value)}
                  placeholder={t.customModelPlaceholder}
                  className="h-6 max-w-[130px] rounded-sm border border-border-subtle bg-surface px-1.5 font-mono text-[11px] text-ink-secondary"
                />
              )}

              {/* Codex-style 3-tier Safety Permission Pill */}
              <div className="inline-flex h-6 items-center gap-1 rounded-sm border border-border-subtle bg-surface px-1.5 text-[11px] text-ink-secondary">
                {permissionMode === "read-only" ? (
                  <Lock size={11} className="shrink-0 text-ink-muted" aria-hidden="true" />
                ) : permissionMode === "ask" ? (
                  <Shield size={11} className="shrink-0 text-accent-link" aria-hidden="true" />
                ) : (
                  <Zap size={11} className="shrink-0 text-question-ink" aria-hidden="true" />
                )}
                <select
                  aria-label="Safety permission mode"
                  value={permissionMode}
                  onChange={(e) => setPermissionMode(e.target.value as AgentPermissionMode)}
                  className="border-none bg-transparent text-[11px] font-medium text-ink-secondary focus:outline-none cursor-pointer"
                >
                  <option value="read-only">{locale === "zh" ? "只读" : "Read-only"}</option>
                  <option value="ask">{locale === "zh" ? "审批写入" : "Ask"}</option>
                  <option value="auto">{locale === "zh" ? "自动执行" : "Auto"}</option>
                </select>
              </div>
            </div>

            <button
              type="button"
              aria-label={agentRunning ? t.runningAgentBtn : t.runAgentBtn}
              disabled={agentRunning || !agentPrompt.trim()}
              onClick={() => void runAgent()}
              className={cn(
                "inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-accent-primary text-white transition-colors hover:bg-accent-primary-hover cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
              )}
            >
              {agentRunning ? (
                <Loader2 size={14} className="animate-spin" aria-hidden="true" />
              ) : (
                <ArrowUp size={14} aria-hidden="true" />
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
