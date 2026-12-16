import {
  AlertTriangle,
  ArrowLeft,
  Check,
  Copy,
  Eye,
  Pin,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import type {
  CanvasDetailResponse,
  CanvasModel,
  CompileBucketName,
  CompositionFinding,
  ExpansionHintModel,
} from "../../api/types";
import {
  AnimatedNumber,
  Badge,
  Button,
  cn,
  Disclosure,
  IconButton,
  Input,
  isImeComposing,
  SegmentedControl,
} from "../../components/ui";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

const BUDGET_PRESETS = [
  { value: 1200, label: "1.2k" },
  { value: 2400, label: "2.4k" },
  { value: 4800, label: "4.8k" },
  { value: 8000, label: "8k" },
] as const;

const BUCKET_META: Record<
  CompileBucketName,
  { zh: string; en: string; barClass: string; dotClass: string }
> = {
  header_and_conflicts: {
    zh: "画布摘要与冲突",
    en: "Summary & Conflicts",
    barClass: "bg-ink-muted",
    dotClass: "bg-ink-muted",
  },
  pinned: {
    zh: "常驻重点",
    en: "Pinned",
    barClass: "bg-accent-link",
    dotClass: "bg-accent-link",
  },
  caveats_and_conflicts: {
    zh: "约束与反例",
    en: "Caveats",
    barClass: "bg-danger-accent",
    dotClass: "bg-danger-accent",
  },
  decisions_and_modules: {
    zh: "核心决策与模块",
    en: "Decisions & Modules",
    barClass: "bg-module-accent",
    dotClass: "bg-module-accent",
  },
  capsules: {
    zh: "子画布胶囊摘要",
    en: "Capsule Summaries",
    barClass: "bg-capsule-accent",
    dotClass: "bg-capsule-accent",
  },
  evidence_and_artifacts: {
    zh: "证据与产物",
    en: "Evidence & Artifacts",
    barClass: "bg-artifact-accent",
    dotClass: "bg-artifact-accent",
  },
  relations_and_hints: {
    zh: "连线关系与展开提示",
    en: "Relations & Hints",
    barClass: "bg-question-accent",
    dotClass: "bg-question-accent",
  },
};

const PLAIN_REASON_LABELS: Record<string, { zh: string; en: string }> = {
  pinned_floor_protected: { zh: "已固定常驻，优先发送", en: "Pinned — always included" },
  caveat_floor_protected: { zh: "关键边界/冲突，强制保留", en: "Key caveat — always included" },
  decision_floor_protected: { zh: "核心决策与主干，优先保留", en: "Core decision/module priority" },
  capsule_floor_protected: { zh: "子画布摘要，自动保留", en: "Capsule summary preserved" },
  direct_small_graph: { zh: "当前画布较精简，全部发送", en: "Compact canvas — sent in full" },
  score_ranked_fill: { zh: "与当前提问高度相关", en: "Relevant to your question" },
  token_budget_exceeded: { zh: "超出预算暂未发送（点图钉可强制保留）", en: "Over budget — pin to keep" },
};

type DecisionFilter = "all" | "included" | "omitted" | "hints";

function stripCapsulePrefix(title?: string): string {
  return (title ?? "").replace(/^\[Capsule\]\s*/i, "").trim();
}

function capsuleHintTitle(
  hint: ExpansionHintModel,
  detail: CanvasDetailResponse | null,
  canvases: CanvasModel[]
): string {
  const exactNode = detail?.nodes.find((node) => node.id === hint.capsule_node_id);
  const matchingTitle = detail?.nodes.find(
    (node) => node.metadata.capsule_id === hint.capsule_id && stripCapsulePrefix(node.title)
  )?.title;
  const sourceCanvasId = detail?.imported_capsules[hint.capsule_id]?.source_canvas_id;
  const sourceCanvas = canvases.find((canvas) => canvas.id === sourceCanvasId);
  return (
    stripCapsulePrefix(exactNode?.title) ||
    stripCapsulePrefix(matchingTitle) ||
    stripCapsulePrefix(sourceCanvas?.title) ||
    hint.capsule_id
  );
}

export function ContextInspectorTab() {
  const locale = useWorkspaceStore((s) => s.locale);
  const canvases = useWorkspaceStore((s) => s.canvases);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const detail = useCanvasStore((s) => s.detail);
  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const focusCanvasNode = useCanvasStore((s) => s.focusCanvasNode);
  const setHoveredNodeId = useCanvasStore((s) => s.setHoveredNodeId);
  const toggleNodePinToContext = useCanvasStore((s) => s.toggleNodePinToContext);
  const expandCapsule = useCanvasStore((s) => s.expandCapsule);
  const clearActiveCompileHighlight = useCanvasStore((s) => s.clearActiveCompileHighlight);

  const compileQuery = useInspectorStore((s) => s.compileQuery);
  const compileBudget = useInspectorStore((s) => s.compileBudget);
  const compileLoading = useInspectorStore((s) => s.compileLoading);
  const compileError = useInspectorStore((s) => s.compileError);
  const compileResult = useInspectorStore((s) => s.compileResult);
  const compileCanvasId = useInspectorStore((s) => s.compileCanvasId);
  const compileWorkingRev = useInspectorStore((s) => s.compileWorkingRev);
  const l3ReviewLoading = useInspectorStore((s) => s.l3ReviewLoading);
  const l3Findings = useInspectorStore((s) => s.l3Findings);

  const setCompileQuery = useInspectorStore((s) => s.setCompileQuery);
  const setCompileBudget = useInspectorStore((s) => s.setCompileBudget);
  const runContextCompile = useInspectorStore((s) => s.runContextCompile);
  const runSemanticCompositionReview = useInspectorStore((s) => s.runSemanticCompositionReview);
  const setRightPanelMode = useInspectorStore((s) => s.setRightPanelMode);

  const zh = locale === "zh";
  const [filter, setFilter] = useState<DecisionFilter>("all");
  const [copied, setCopied] = useState(false);
  const [pinningId, setPinningId] = useState<string | null>(null);

  // Restore normal canvas node styling whenever preview closes or unmounts.
  useEffect(() => {
    return () => {
      clearActiveCompileHighlight();
      setHoveredNodeId(null);
    };
  }, [clearActiveCompileHighlight, setHoveredNodeId]);

  // Auto-preview on initial open for the active canvas if no matching preview exists yet.
  useEffect(() => {
    if (!activeCanvasId || !detail) return;
    if (compileCanvasId !== activeCanvasId && !compileLoading) {
      void runContextCompile();
    }
  }, [activeCanvasId, detail, compileCanvasId, compileLoading, runContextCompile]);

  const activeResult =
    compileResult && compileCanvasId === activeCanvasId ? compileResult : null;
  const report = activeResult?.report ?? null;

  const isStalePreview =
    Boolean(activeResult && detail) &&
    compileWorkingRev !== null &&
    detail!.canvas.working_rev !== compileWorkingRev;

  const pinnedNodeIds = useMemo(() => {
    const set = new Set<string>();
    for (const vs of detail?.view_states ?? []) {
      if (vs.pinned_to_context) set.add(vs.node_id);
    }
    return set;
  }, [detail?.view_states]);

  const mountedCapsuleCount = useMemo(
    () =>
      (detail?.nodes ?? []).filter((n) => n.status === "active" && n.kind === "capsule").length,
    [detail]
  );

  const allCompositionFindings: CompositionFinding[] = useMemo(() => {
    const base = report?.composition_findings ?? [];
    if (!l3Findings.length) return base;
    return [...base, ...l3Findings];
  }, [report, l3Findings]);

  const includedCount = activeResult?.included_refs.length ?? 0;
  const omittedCount = activeResult?.omitted_refs.length ?? 0;
  const totalEvaluated = includedCount + omittedCount;
  const hintCount = activeResult?.expansion_hints.length ?? 0;

  const filteredDecisions = useMemo(() => {
    const list = report?.node_decisions ?? [];
    if (filter === "included") return list.filter((d) => d.decision === "included");
    if (filter === "omitted") return list.filter((d) => d.decision === "omitted");
    return list;
  }, [report, filter]);

  const budgetTotal = activeResult?.token_budget ?? compileBudget;
  const usedTokens = activeResult?.estimated_tokens ?? 0;
  const remainingTokens = Math.max(0, budgetTotal - usedTokens);
  const usagePct = budgetTotal > 0 ? Math.min(100, Math.round((usedTokens / budgetTotal) * 100)) : 0;

  const handleCopyPrompt = async () => {
    if (!activeResult?.text) return;
    try {
      await navigator.clipboard.writeText(activeResult.text);
      setCopied(true);
      pushToast(
        zh ? "已复制精简上下文，可直接粘贴给外部 AI" : "Copied AI context brief to clipboard",
        "success"
      );
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      pushToast(zh ? "复制失败" : "Copy failed", "error");
    }
  };

  const handlePresetBudget = (preset: number) => {
    setCompileBudget(preset);
    if (activeCanvasId) {
      void runContextCompile({ useCache: true });
    }
  };

  const handleTogglePin = async (nodeId: string) => {
    setPinningId(nodeId);
    try {
      await toggleNodePinToContext(nodeId);
      await runContextCompile({ useCache: false });
    } finally {
      setPinningId(null);
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col bg-surface">
      {/* Header: Clear Back-to-Agent Navigation & Human-First Title */}
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border-subtle px-3.5 py-2.5">
        <div className="flex min-w-0 items-center gap-1.5">
          <button
            type="button"
            onClick={() => setRightPanelMode("agent")}
            className="inline-flex shrink-0 items-center gap-1 rounded-sm px-1.5 py-1 text-xs font-medium text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
          >
            <ArrowLeft size={13} aria-hidden="true" />
            <span>Agent</span>
          </button>
          <span className="text-border-default" aria-hidden="true">
            /
          </span>
          <Eye size={14} className="shrink-0 text-accent-link" aria-hidden="true" />
          <h2 className="m-0 truncate text-[13.5px] font-semibold text-ink-primary">
            {zh ? "AI 上下文预览" : "AI Context Preview"}
          </h2>
        </div>
        <IconButton
          size="xs"
          aria-label={zh ? "关闭 AI 上下文预览" : "Close AI context preview"}
          onClick={() => setRightPanelMode("auto")}
        >
          <X size={14} aria-hidden="true" />
        </IconButton>
      </div>

      {/* Scrollable Body */}
      <div className="flex-1 space-y-3 overflow-y-auto px-3.5 py-3">
        {/* Stale preview notice */}
        {isStalePreview && (
          <div
            role="status"
            className="flex items-center justify-between gap-2 rounded-md border border-warning-border bg-warning-bg px-2.5 py-2 text-xs text-warning-ink"
          >
            <span className="inline-flex items-center gap-1.5 font-medium">
              <AlertTriangle size={13} aria-hidden="true" />
              {zh
                ? `画布已更新至 rev ${detail?.canvas.working_rev}，预览已过期`
                : `Canvas updated to rev ${detail?.canvas.working_rev}; preview is stale`}
            </span>
            <button
              type="button"
              onClick={() => void runContextCompile({ useCache: false })}
              className="shrink-0 font-semibold underline cursor-pointer"
            >
              {zh ? "刷新预览" : "Refresh"}
            </button>
          </div>
        )}

        {/* Hero Value Summary + 1-Click Copy for External AI + Visual Canvas Legend */}
        <section
          aria-label={zh ? "发给 AI 的上下文概览" : "AI context summary"}
          className="space-y-2.5 rounded-md border border-border-subtle bg-surface-subtle p-3"
        >
          <p className="m-0 text-xs leading-relaxed text-ink-secondary">
            {zh
              ? "预览向 Agent 提问时会自动携带哪些画布内容：可点图钉固定必发节点，或一键复制给外部 AI。"
              : "See exactly which canvas nodes are sent to the AI. Pin essentials to keep them in context, or copy the brief for external tools."}
          </p>

          {activeResult && (
            <>
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-[13px] font-semibold text-ink-primary">
                    {zh ? (
                      <>
                        已选入{" "}
                        <span className="font-mono text-artifact-ink">
                          <AnimatedNumber value={includedCount} />
                        </span>{" "}
                        / <AnimatedNumber value={totalEvaluated} /> 个节点发给 AI
                      </>
                    ) : (
                      <>
                        <span className="font-mono text-artifact-ink">
                          <AnimatedNumber value={includedCount} />
                        </span>{" "}
                        / <AnimatedNumber value={totalEvaluated} /> nodes sent to AI
                      </>
                    )}
                  </div>
                  <div className="mc-tabular mt-0.5 font-mono text-[11px] text-ink-muted">
                    <strong className="text-ink-secondary">
                      <AnimatedNumber value={usedTokens} />
                    </strong>{" "}
                    / <AnimatedNumber value={budgetTotal} /> tok (
                    <AnimatedNumber value={usagePct} suffix="%" />) ·{" "}
                    {zh ? (
                      <>
                        余 <AnimatedNumber value={remainingTokens} />
                      </>
                    ) : (
                      <>
                        <AnimatedNumber value={remainingTokens} /> free
                      </>
                    )}
                  </div>
                </div>
                <Button
                  size="xs"
                  variant="primary"
                  onClick={() => void handleCopyPrompt()}
                  disabled={!activeResult.text}
                  className="shrink-0"
                >
                  {copied ? (
                    <Check size={12} aria-hidden="true" />
                  ) : (
                    <Copy size={12} aria-hidden="true" />
                  )}
                  <span>
                    {copied
                      ? zh
                        ? "已复制"
                        : "Copied"
                      : zh
                        ? "复制给 AI"
                        : "Copy for AI"}
                  </span>
                </Button>
              </div>

              {/* Token Budget Bar */}
              <div
                aria-label={zh ? "Token 预算分配" : "Token budget allocation"}
                role="region"
                className="flex h-2 w-full overflow-hidden rounded-full bg-surface-muted"
              >
                {(report?.buckets ?? []).map((b) => {
                  if (b.tokens <= 0 || budgetTotal <= 0) return null;
                  const widthPct = Math.max(1.5, (b.tokens / budgetTotal) * 100);
                  const meta = BUCKET_META[b.bucket];
                  return (
                    <div
                      key={b.bucket}
                      className={cn("h-full transition-[width] duration-200", meta.barClass)}
                      style={{ width: `${widthPct}%` }}
                      title={`${meta[locale]}: ${b.tokens} tokens (${b.item_count})`}
                    />
                  );
                })}
              </div>

              {/* Plain Canvas Color Legend (explains why left canvas cards lit up) */}
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-border-subtle pt-2 text-[11px] text-ink-secondary">
                <span className="inline-flex items-center gap-1.5">
                  <span
                    className="h-2.5 w-2.5 rounded-[3px] border-[1.5px] border-artifact-accent bg-artifact-bg"
                    aria-hidden="true"
                  />
                  <span>
                    {zh ? `绿框 · 发给 AI (${includedCount})` : `Green · Sent (${includedCount})`}
                  </span>
                </span>
                {hintCount > 0 && (
                  <span className="inline-flex items-center gap-1.5">
                    <span
                      className="h-2.5 w-2.5 rounded-[3px] border-[1.5px] border-dashed border-capsule-accent bg-capsule-bg"
                      aria-hidden="true"
                    />
                    <span>
                      {zh ? `紫虚框 · 按需展开 (${hintCount})` : `Purple · Expandable (${hintCount})`}
                    </span>
                  </span>
                )}
                <span className="inline-flex items-center gap-1.5">
                  <span
                    className="h-2.5 w-2.5 rounded-[3px] border border-dashed border-border-strong bg-surface-muted opacity-60"
                    aria-hidden="true"
                  />
                  <span>
                    {zh ? `变暗 · 已省略 (${omittedCount})` : `Dimmed · Omitted (${omittedCount})`}
                  </span>
                </span>
              </div>
            </>
          )}
        </section>

        {/* Interactive Question Simulation & Instant Budget Presets */}
        <section className="space-y-2 rounded-md border border-border-subtle bg-surface p-2.5">
          <div className="flex items-center gap-1.5">
            <Input
              fieldSize="sm"
              aria-label={zh ? "模拟提问筛选" : "Simulate a question"}
              value={compileQuery}
              onChange={(e) => setCompileQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !isImeComposing(e)) {
                  e.preventDefault();
                  void runContextCompile({ useCache: true });
                }
              }}
              placeholder={
                zh
                  ? "模拟你想问 AI 的问题，测试会选中哪些节点…"
                  : "Simulate a question to test which nodes get picked…"
              }
              className="min-w-0 flex-1"
            />
            <Button
              size="sm"
              variant="secondary"
              disabled={compileLoading || !activeCanvasId}
              onClick={() => void runContextCompile({ useCache: false })}
              title={zh ? "按当前问题重新筛选节点" : "Refresh selection for this question"}
              className="shrink-0"
            >
              <RefreshCw
                size={13}
                className={cn(compileLoading && "animate-spin")}
                aria-hidden="true"
              />
              <span>{zh ? "筛选" : "Test"}</span>
            </Button>
          </div>

          <div className="flex items-center justify-between gap-2 text-[11px]">
            <span className="shrink-0 font-medium text-ink-muted">
              {zh ? "字数上限" : "Budget"}
            </span>
            <div className="flex items-center gap-1">
              {BUDGET_PRESETS.map((preset) => (
                <button
                  key={preset.value}
                  type="button"
                  onClick={() => handlePresetBudget(preset.value)}
                  className={cn(
                    "rounded-sm border px-2 py-0.5 font-mono text-[11px] font-medium transition-colors cursor-pointer",
                    compileBudget === preset.value
                      ? "border-accent-link bg-module-bg text-accent-link"
                      : "border-border-subtle bg-surface-subtle text-ink-secondary hover:border-border-default hover:text-ink-primary"
                  )}
                >
                  {preset.label}
                </button>
              ))}
            </div>
          </div>

          {compileError && (
            <p role="alert" className="m-0 text-xs text-danger-ink">
              {compileError}
            </p>
          )}
        </section>

        {/* Cross-Capsule Conflicts Alert + Plain-Language Deep Check */}
        {(allCompositionFindings.length > 0 || mountedCapsuleCount >= 2) && (
          <section
            className={cn(
              "space-y-2 rounded-md border p-2.5",
              allCompositionFindings.length > 0
                ? "border-danger-border bg-danger-bg/60"
                : "border-border-subtle bg-surface-subtle"
            )}
          >
            <div className="flex items-center justify-between gap-2">
              <div
                className={cn(
                  "flex items-center gap-1.5 text-xs font-semibold",
                  allCompositionFindings.length > 0 ? "text-danger-ink" : "text-ink-primary"
                )}
              >
                <ShieldAlert size={13} aria-hidden="true" />
                <span>
                  {allCompositionFindings.length > 0
                    ? zh
                      ? `发现 ${allCompositionFindings.length} 处跨胶囊冲突`
                      : `${allCompositionFindings.length} Capsule Conflicts Found`
                    : zh
                      ? "多胶囊一致性检查"
                      : "Multi-Capsule Conflict Check"}
                </span>
              </div>
              {mountedCapsuleCount >= 2 && (
                <Button
                  size="xs"
                  variant="secondary"
                  disabled={l3ReviewLoading}
                  onClick={() => void runSemanticCompositionReview()}
                  title={
                    zh
                      ? "让 AI 深度比对多个子画布胶囊之间是否存在隐含的假设或约束冲突"
                      : "Ask AI to review mounted capsules for hidden semantic conflicts"
                  }
                >
                  <Sparkles size={12} aria-hidden="true" />
                  <span>
                    {l3ReviewLoading
                      ? zh
                        ? "检查中…"
                        : "Checking…"
                      : zh
                        ? "AI 深度查冲突"
                        : "Check Hidden Conflicts"}
                  </span>
                </Button>
              )}
            </div>

            {allCompositionFindings.length > 0 && (
              <ul className="m-0 list-none space-y-1.5 p-0">
                {allCompositionFindings.map((f, idx) => (
                  <li
                    key={`${f.tier}-${f.code}-${idx}`}
                    onMouseEnter={() => {
                      if (f.node_ids[0]) setHoveredNodeId(f.node_ids[0]);
                    }}
                    onMouseLeave={() => setHoveredNodeId(null)}
                    className="rounded-sm border border-border-subtle bg-surface px-2.5 py-2 text-xs transition-colors hover:border-border-default"
                  >
                    <div className="mb-1 flex items-center justify-between gap-1.5">
                      <Badge tone={f.severity === "error" ? "danger" : "warning"}>
                        {f.tier} · {f.code}
                      </Badge>
                      {f.node_ids[0] && (
                        <button
                          type="button"
                          onClick={() => focusCanvasNode(f.node_ids[0])}
                          className="text-[11px] font-medium text-accent-link hover:underline cursor-pointer"
                        >
                          {zh ? "定位节点 →" : "Focus →"}
                        </button>
                      )}
                    </div>
                    <p className="m-0 leading-relaxed text-ink-secondary">{f.message}</p>
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}

        {/* Actionable Node Selection List with Inline Pin Controls */}
        {activeResult && (
          <section className="space-y-2">
            <SegmentedControl<DecisionFilter>
              ariaLabel={zh ? "筛选上下文节点" : "Filter context nodes"}
              size="xs"
              fullWidth
              value={filter}
              onChange={setFilter}
              options={[
                { value: "all", label: zh ? `全部 (${totalEvaluated})` : `All (${totalEvaluated})` },
                { value: "included", label: zh ? `发给 AI (${includedCount})` : `Sent (${includedCount})` },
                { value: "omitted", label: zh ? `省略 (${omittedCount})` : `Out (${omittedCount})` },
                { value: "hints", label: zh ? `胶囊 (${hintCount})` : `Capsules (${hintCount})` },
              ]}
            />

            {filter === "hints" ? (
              activeResult.expansion_hints.length === 0 ? (
                <p className="m-0 rounded-md border border-border-subtle bg-surface-subtle px-3 py-4 text-center text-xs text-ink-muted">
                  {zh
                    ? "当前没有需要额外展开的子画布胶囊。"
                    : "No capsules need on-demand expansion for this query."}
                </p>
              ) : (
                <div className="space-y-1.5">
                  <p className="m-0 px-0.5 text-[11px] text-ink-muted">
                    {zh
                      ? "胶囊默认只发摘要以节省空间；点击「展开细节」可查看内部相关节点。"
                      : "Capsules send compact summaries by default; expand to inspect matching internal nodes."}
                  </p>
                  <ul className="m-0 list-none space-y-1.5 p-0">
                    {activeResult.expansion_hints.map((h) => (
                      <li
                        key={`${h.capsule_id}-${h.capsule_node_id}`}
                        onMouseEnter={() => {
                          if (h.capsule_node_id) setHoveredNodeId(h.capsule_node_id);
                        }}
                        onMouseLeave={() => setHoveredNodeId(null)}
                        className="rounded-md border border-capsule-border bg-capsule-card p-2.5 text-xs transition-colors hover:border-capsule-accent"
                      >
                        <div className="mb-1 flex items-center justify-between gap-2">
                          <span className="truncate font-semibold text-capsule-ink">
                            {capsuleHintTitle(h, detail, canvases)}
                          </span>
                          <div className="flex shrink-0 items-center gap-2">
                            {h.capsule_node_id && (
                              <button
                                type="button"
                                onClick={() => focusCanvasNode(h.capsule_node_id)}
                                className="text-[11px] font-medium text-accent-link hover:underline cursor-pointer"
                              >
                                {zh ? "定位" : "Focus"}
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => void expandCapsule(h.capsule_id, compileQuery)}
                              className="text-[11px] font-semibold text-capsule-ink hover:underline cursor-pointer"
                            >
                              {zh ? "展开细节 →" : "Expand →"}
                            </button>
                          </div>
                        </div>
                        <p className="m-0 text-ink-secondary">{h.reason}</p>
                      </li>
                    ))}
                  </ul>
                </div>
              )
            ) : filteredDecisions.length === 0 ? (
              <p className="m-0 rounded-md border border-border-subtle bg-surface-subtle px-3 py-4 text-center text-xs text-ink-muted">
                {filter === "omitted"
                  ? zh
                    ? "所有画布节点都已放入当前预算，没有遗漏。"
                    : "Every canvas node fits in budget — nothing omitted."
                  : zh
                    ? "当前筛选下暂无节点。"
                    : "No nodes match this filter."}
              </p>
            ) : (
              <ul className="m-0 list-none space-y-1.5 p-0">
                {filteredDecisions.map((d) => {
                  const reasonText = PLAIN_REASON_LABELS[d.reason]?.[locale] ?? d.reason;
                  const bucketMeta = BUCKET_META[d.bucket as CompileBucketName];
                  const isPinned = pinnedNodeIds.has(d.node_id) || d.reason === "pinned_floor_protected";
                  const cleanTitle = stripCapsulePrefix(d.title) || d.title;
                  return (
                    <li
                      key={d.node_ref}
                      onMouseEnter={() => setHoveredNodeId(d.node_id)}
                      onMouseLeave={() => setHoveredNodeId(null)}
                      className={cn(
                        "flex items-start gap-2 rounded-md border p-2 transition-colors",
                        d.decision === "included"
                          ? "border-border-subtle bg-surface hover:border-accent-link"
                          : "border-dashed border-border-subtle bg-surface-subtle/70 opacity-85 hover:opacity-100"
                      )}
                    >
                      <button
                        type="button"
                        onClick={() => {
                          setHoveredNodeId(null);
                          focusCanvasNode(d.node_id);
                        }}
                        className="min-w-0 flex-1 text-left cursor-pointer"
                      >
                        <div className="flex items-center gap-1.5">
                          <span
                            className={cn(
                              "h-2 w-2 shrink-0 rounded-full",
                              bucketMeta?.dotClass ?? "bg-ink-muted"
                            )}
                            aria-hidden="true"
                          />
                          <span className="truncate text-xs font-semibold text-ink-primary">
                            {cleanTitle}
                          </span>
                        </div>
                        <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px]">
                          <Badge tone={isPinned ? "module" : d.decision === "included" ? "success" : "neutral"}>
                            {isPinned
                              ? zh
                                ? "常驻必发"
                                : "Pinned"
                              : d.decision === "included"
                                ? zh
                                  ? "发给 AI"
                                  : "Sent"
                                : zh
                                  ? "已省略"
                                  : "Omitted"}
                          </Badge>
                          <span className="truncate text-ink-muted">{reasonText}</span>
                        </div>
                      </button>

                      <div className="flex shrink-0 flex-col items-end gap-1">
                        <span className="mc-tabular font-mono text-[11px] text-ink-muted">
                          {d.tokens} tok
                        </span>
                        <button
                          type="button"
                          disabled={pinningId === d.node_id}
                          aria-pressed={isPinned}
                          aria-label={
                            isPinned
                              ? zh
                                ? `取消常驻 ${cleanTitle}`
                                : `Unpin ${cleanTitle}`
                              : zh
                                ? `常驻保留 ${cleanTitle}`
                                : `Pin ${cleanTitle} to AI context`
                          }
                          title={
                            isPinned
                              ? zh
                                ? "已固定给 AI，点击取消常驻"
                                : "Pinned to AI context — click to unpin"
                              : zh
                                ? "点此固定，下次发给 AI 时优先保留"
                                : "Pin to always include for AI"
                          }
                          onClick={() => void handleTogglePin(d.node_id)}
                          className={cn(
                            "inline-flex h-6 w-6 items-center justify-center rounded-sm border transition-colors cursor-pointer disabled:opacity-45",
                            isPinned
                              ? "border-accent-link/50 bg-surface-active text-accent-link"
                              : "border-transparent text-ink-muted hover:border-border-default hover:bg-surface-muted hover:text-ink-primary"
                          )}
                        >
                          <Pin size={12} aria-hidden="true" />
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        )}

        {/* Progressive Disclosure: Raw Prompt Preview & Advanced Bucket Breakdown */}
        {activeResult && (
          <div className="space-y-2 border-t border-border-subtle pt-2">
            <Disclosure
              className="rounded-md border border-border-subtle bg-surface-subtle px-2.5 py-2"
              summary={zh ? "查看发给 AI 的完整文本" : "View raw prompt sent to AI"}
              summaryClassName="text-xs font-medium text-ink-secondary hover:text-ink-primary"
              contentClassName="mt-2"
            >
              <pre className="m-0 max-h-60 overflow-auto rounded-sm border border-border-subtle bg-surface p-2.5 font-mono text-[11px] leading-relaxed whitespace-pre-wrap text-ink-secondary">
                {activeResult.text || (zh ? "(空上下文)" : "(empty context)")}
              </pre>
            </Disclosure>

            <Disclosure
              className="rounded-md border border-border-subtle bg-surface-subtle px-2.5 py-2"
              summary={
                zh
                  ? `预算分桶明细与自定义上限${report?.cache_hit ? " · 缓存命中" : ""}`
                  : `Budget breakdown & custom limit${report?.cache_hit ? " · Cached" : ""}`
              }
              summaryClassName="text-xs font-medium text-ink-secondary hover:text-ink-primary"
              contentClassName="mt-2 space-y-2.5 border-t border-border-subtle pt-2"
            >
              <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-ink-secondary">
                {(report?.buckets ?? [])
                  .filter((b) => b.tokens > 0)
                  .map((b) => {
                    const meta = BUCKET_META[b.bucket];
                    return (
                      <span key={b.bucket} className="inline-flex items-center gap-1.5">
                        <span className={cn("h-2 w-2 rounded-full", meta.dotClass)} />
                        <span>{meta[locale]}</span>
                        <span className="font-mono text-ink-muted">
                          <AnimatedNumber value={b.tokens} />
                        </span>
                      </span>
                    );
                  })}
              </div>

              <div className="flex items-center justify-between gap-2 text-xs">
                <span className="text-ink-muted">
                  {zh ? "自定义 Token 上限" : "Custom token limit"}
                </span>
                <div className="flex items-center gap-1.5">
                  <Input
                    fieldSize="xs"
                    type="number"
                    min={200}
                    max={32000}
                    step={200}
                    aria-label={zh ? "Token 预算" : "Token budget"}
                    value={compileBudget}
                    onChange={(e) => setCompileBudget(Number(e.target.value) || 1200)}
                    className="w-20 shrink-0 font-mono text-right"
                  />
                  <Button
                    size="xs"
                    variant="secondary"
                    disabled={compileLoading}
                    onClick={() => void runContextCompile({ useCache: false })}
                  >
                    {zh ? "应用" : "Apply"}
                  </Button>
                </div>
              </div>
            </Disclosure>
          </div>
        )}
      </div>
    </div>
  );
}
