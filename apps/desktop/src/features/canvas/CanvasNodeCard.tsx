import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { createThread } from "../agents/dispatch";
import {
  Handle,
  NodeToolbar,
  Position,
  useStore,
  type NodeProps,
  type ReactFlowState,
} from "@xyflow/react";
import {
  AlertTriangle,
  ArrowUpRight,
  BookOpen,
  Bot,
  Box,
  Check,
  CheckCircle2,
  Code2,
  Database,
  FileCode2,
  GitBranch,
  Globe,
  HelpCircle,
  Layers,
  Lightbulb,
  Link2,
  Maximize2,
  Paperclip,
  Pin,
  Plug,
  Trash2,
  Zap,
} from "lucide-react";
import { motion } from "motion/react";
import { memo, useState } from "react";

import type { CapsuleModel, CapsulePreviewData, NodeKind, NodeModel } from "../../api/types";
import { cn, FAST_TRANSITION, SPRING_SNAPPY } from "../../components/ui";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { CAPSULE_ZONE_THEME, CHILD_DOT, previewPriority } from "./capsuleTheme";
import { getNodeZone } from "./layout";

export type NodeImpactRole = "none" | "source" | "hit" | "dimmed";
export type NodeCompileState = "included" | "omitted" | "hint";
export type ReplayDiffStatus = "existing" | "added" | "modified";
export type NodeApprovalState = "ghost-add" | "updating" | "removing";

export interface CanvasFlowNodeData extends Record<string, unknown> {
  node: NodeModel;
  capsule?: CapsuleModel;
  capsulePreview?: CapsulePreviewData;
  isCapsuleUnfolded?: boolean;
  onToggleUnfoldCapsule?: (nodeId: string) => void;
  onOpenCapsuleChildNode?: (sourceCanvasId: string, childNodeId: string) => void;
  onOpenCapsule?: (sourceCanvasId: string) => void;
  capsuleSourceTitle?: string;
  isApprovalTarget?: boolean;
  approvalState?: NodeApprovalState;
  impactRole?: NodeImpactRole;
  compileState?: NodeCompileState;
  isStale?: boolean;
  isLinkSource?: boolean;
  isLinkTarget?: boolean;
  isMultiSelected?: boolean;
  isPinnedToContext?: boolean;
  replayMode?: boolean;
  replayDiffStatus?: ReplayDiffStatus;
  highlightExtensionPoints?: boolean;
  dimPlannedNodes?: boolean;
  hiddenEvidenceCount?: number;
  hiddenCaveatCount?: number;
  locale: Locale;
  resolveArtifactUrl?: (uri: string) => string;
  onExpandCapsule?: (capsuleId: string) => void;
  onOpenSourceRef?: (sourceRef: string) => void;
  onInspectNode?: (nodeId: string) => void;
  onStartLinkFromNode?: (nodeId: string) => void;
  onAskAgentAboutNode?: (title: string, nodeId: string) => void;
  onTraceImpactNode?: (nodeId: string) => void;
  onTogglePinNode?: (nodeId: string) => void;
  onArchiveNode?: (nodeId: string) => void;
  onDropFileOnNode?: (nodeId: string, file: File) => void;
}

function KindIcon({ kind, isExternal }: { kind: NodeModel["kind"]; isExternal?: boolean }) {
  if (isExternal && kind === "module") {
    return <Database size={11} aria-hidden="true" />;
  }
  switch (kind) {
    case "module":
      return <Layers size={11} aria-hidden="true" />;
    case "artifact":
      return <FileCode2 size={11} aria-hidden="true" />;
    case "reference":
      return <GitBranch size={11} aria-hidden="true" />;
    case "decision":
      return <CheckCircle2 size={11} aria-hidden="true" />;
    case "evidence":
      return <BookOpen size={11} aria-hidden="true" />;
    case "claim":
      return <Lightbulb size={11} aria-hidden="true" />;
    case "question":
      return <HelpCircle size={11} aria-hidden="true" />;
    case "capsule":
      return <Box size={11} aria-hidden="true" />;
  }
}

type ZoomLod = "full" | "compact" | "overview";
const selectZoomLod = (s: ReactFlowState): ZoomLod =>
  s.transform[2] < 0.6 ? "overview" : s.transform[2] < 0.85 ? "compact" : "full";

interface KindCardTheme {
  card: string;
  header: string;
  accentLeft: string;
  hoverBorder: string;
}

const KIND_CARD_THEME: Record<NodeKind, KindCardTheme> = {
  module: {
    card: "bg-module-card border-module-border",
    header: "bg-module-bg border-module-border/70 text-module-ink",
    accentLeft: "border-l-module-accent",
    hoverBorder: "hover:border-module-accent",
  },
  capsule: {
    card: "bg-capsule-card border-capsule-border",
    header: "bg-capsule-bg border-capsule-border/80 text-capsule-ink",
    accentLeft: "border-l-capsule-accent",
    hoverBorder: "hover:border-capsule-accent",
  },
  artifact: {
    card: "bg-artifact-card border-artifact-border",
    header: "bg-artifact-bg border-artifact-border/70 text-artifact-ink",
    accentLeft: "border-l-artifact-accent",
    hoverBorder: "hover:border-artifact-accent",
  },
  decision: {
    card: "bg-decision-card border-decision-border",
    header: "bg-decision-bg border-decision-border/70 text-decision-ink",
    accentLeft: "border-l-decision-accent",
    hoverBorder: "hover:border-decision-accent",
  },
  evidence: {
    card: "bg-evidence-card border-evidence-border",
    header: "bg-evidence-bg border-evidence-border/70 text-evidence-ink",
    accentLeft: "border-l-evidence-accent",
    hoverBorder: "hover:border-evidence-accent",
  },
  claim: {
    card: "bg-claim-card border-claim-border",
    header: "bg-claim-bg border-claim-border/70 text-claim-ink",
    accentLeft: "border-l-claim-accent",
    hoverBorder: "hover:border-claim-accent",
  },
  question: {
    card: "bg-question-card border-question-border",
    header: "bg-question-bg border-question-border/70 text-question-ink",
    accentLeft: "border-l-question-accent",
    hoverBorder: "hover:border-question-accent",
  },
  reference: {
    card: "bg-reference-card border-reference-border",
    header: "bg-reference-bg border-reference-border/70 text-reference-ink",
    accentLeft: "border-l-reference-accent",
    hoverBorder: "hover:border-reference-accent",
  },
};

export const CanvasNodeCard = memo(function CanvasNodeCard({ data, selected, dragging }: NodeProps) {
  const zoomLod = useStore(selectZoomLod);
  const {
    node,
    capsule,
    capsuleSourceTitle,
    capsulePreview,
    isCapsuleUnfolded,
    onToggleUnfoldCapsule,
    onOpenCapsuleChildNode,
    onOpenCapsule,
    isApprovalTarget = false,
    approvalState,
    impactRole = "none",
    compileState,
    isStale = false,
    isLinkSource,
    isLinkTarget,
    isMultiSelected = false,
    isPinnedToContext = false,
    replayMode = false,
    replayDiffStatus = "existing",
    highlightExtensionPoints = true,
    dimPlannedNodes = true,
    hiddenEvidenceCount = 0,
    hiddenCaveatCount = 0,
    locale,
    resolveArtifactUrl,
    onExpandCapsule,
    onInspectNode,
    onStartLinkFromNode,
    onAskAgentAboutNode,
    onTraceImpactNode,
    onTogglePinNode,
    onArchiveNode,
    onDropFileOnNode,
  } = data as CanvasFlowNodeData;

  const activeRuns = useAgentThreadsStore(s => Object.keys(s.activeRunBySession).filter(id => {
    const session = s.sessionsById[id];
    return session?.canvas_id === node.canvas_id && session.bound_node_ids.includes(node.id);
  }).length);
  const isHoverLinked = useCanvasStore((s) => s.hoveredNodeId === node.id);
  const [dragOver, setDragOver] = useState(false);
  const t = TRANSLATIONS[locale || "zh"];
  const caveatCount = capsule ? capsule.system_caveat_refs.length : 0;
  const capsuleId =
    capsule?.id ||
    (typeof node.metadata.capsule_id === "string" ? node.metadata.capsule_id : undefined);
  const zone = getNodeZone(node);
  const isCapsule = node.kind === "capsule";
  const zoneTheme = isCapsule && zone ? CAPSULE_ZONE_THEME[zone] : undefined;
  const sourceId = capsulePreview?.source_canvas_id ?? capsule?.source_canvas_id;
  const version = capsulePreview?.source_version ?? capsule?.source_version;
  const preview = isCapsule && !isCapsuleUnfolded && !replayMode && capsulePreview?.nodes.length
    ? capsulePreview : undefined;
  const constraints = isCapsule && !replayMode ? capsule?.contract.constraints
    ?.filter((item) => item.severity !== "soft")
    .map((item) => item.statement?.trim() || (item.key && item.value != null ? `${item.key}=${item.value}` : ""))
    .filter(Boolean).slice(0, 2) : undefined;
  const isAnnotation = node.kind === "evidence" || node.kind === "reference";
  const isExternalService = zone === "external" && node.kind === "module";

  const extensionPointRaw = node.metadata?.extension_point;
  const hasExtensionPoint = Boolean(extensionPointRaw);
  const extensionPointLabel =
    typeof extensionPointRaw === "string" && extensionPointRaw.trim()
      ? extensionPointRaw.trim()
      : locale === "zh"
        ? "扩展点"
        : "Ext Point";

  const isPlannedDimmed =
    dimPlannedNodes &&
    node.progress === "planned" &&
    impactRole === "none" &&
    !selected &&
    (!replayMode || replayDiffStatus === "existing");
  const isBuildingFocus =
    !replayMode &&
    node.progress === "building" &&
    impactRole === "none" &&
    !selected &&
    !isStale &&
    !isApprovalTarget;

  const attachments = node.attachments ?? [];
  const imageAtt = attachments.find((a) => a.type === "image");
  const htmlAtt = attachments.find((a) => a.type === "html");
  const codeAtt = attachments.find((a) => a.type === "code_ref");
  const repoAtt = attachments.find((a) => a.type === "repo" || a.type === "url");
  const displayTitle = isCapsule ? node.title.replace(/^\[Capsule\]\s*/i, "") : node.title;
  const displayContent = isCapsule ? node.content.replace(/^Purpose:\s*/i, "") : node.content;
  const isNodeStale = isStale || node.progress === "stale";
  const isNodeBlocked = !isNodeStale && node.progress === "blocked";

  const isImpactDimmed = impactRole === "dimmed";
  const isOverview = zoomLod === "overview";
  const isCompact = zoomLod === "compact";
  const kindTheme = KIND_CARD_THEME[node.kind] ?? KIND_CARD_THEME.module;

  // Mutually-exclusive card surface & border state (zero conflicting Tailwind utilities)
  const cardSurfaceClass =
    impactRole === "source"
      ? "bg-impact-source-bg/70 border-2 border-impact-source-border shadow-ring-impact-source"
      : impactRole === "hit"
        ? "bg-impact-hit-bg/70 border-2 border-impact-hit-border shadow-ring-impact-hit"
        : isImpactDimmed
          ? "bg-surface-subtle border-border-subtle shadow-none"
          : replayMode && replayDiffStatus === "added"
            ? cn(kindTheme.card, "border-2 border-diff-added-border shadow-ring-diff-added")
            : replayMode && replayDiffStatus === "modified"
              ? cn(kindTheme.card, "border-2 border-dashed border-diff-modified-border shadow-ring-diff-modified")
              : !replayMode && dragOver
                ? "bg-surface-active border-accent-link shadow-ring-drag"
                : !replayMode && isApprovalTarget
                  ? "bg-warning-bg border-warning-accent border-dashed shadow-ring-warning"
                  : !replayMode && isLinkSource
                    ? cn(kindTheme.card, "border-accent-primary shadow-ring-link")
                    : !replayMode && isBuildingFocus
                      ? cn(kindTheme.card, "border-[1.5px] border-module-accent shadow-ring-focus")
                      : !replayMode && isNodeStale && !isAnnotation
                        ? cn(kindTheme.card, "border-danger-accent/80 shadow-xs hover:shadow-sm")
                        : !replayMode && isNodeBlocked && !isAnnotation
                          ? cn(kindTheme.card, "border-blocked-accent/80 shadow-xs hover:shadow-sm")
                          : isCapsule
                            ? cn(
                                kindTheme.card,
                                kindTheme.hoverBorder,
                                "shadow-[0_3px_0_0_var(--color-capsule-bg),0_4px_0_0_var(--color-capsule-border)] hover:shadow-sm"
                              )
                            : isPlannedDimmed
                              ? cn(kindTheme.card, "border-dashed shadow-none", kindTheme.hoverBorder)
                              : cn(kindTheme.card, "shadow-xs hover:shadow-sm", kindTheme.hoverBorder);

  const effectiveApprovalState: NodeApprovalState | undefined =
    !replayMode
      ? approvalState ?? (isApprovalTarget ? "updating" : undefined)
      : undefined;
  const isGhostPreview = effectiveApprovalState === "ghost-add";

  const showNodeToolbar = Boolean(
    selected &&
      !dragging &&
      !replayMode &&
      !isGhostPreview &&
      !isMultiSelected &&
      !isLinkSource &&
      !isLinkTarget &&
      (onStartLinkFromNode || onAskAgentAboutNode || onTraceImpactNode || onArchiveNode)
  );

  return (
    <div
      onDragOver={(e) => {
        if (!replayMode && onDropFileOnNode && e.dataTransfer.types.includes("Files")) {
          e.preventDefault();
          e.stopPropagation();
          setDragOver(true);
        }
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(e) => {
        const file = e.dataTransfer.files?.[0];
        if (!replayMode && file && onDropFileOnNode) {
          e.preventDefault();
          e.stopPropagation();
          setDragOver(false);
          onDropFileOnNode(node.id, file);
        }
      }}
      data-selected={selected ? "true" : undefined}
      data-hover-linked={isHoverLinked ? "true" : undefined}
      data-compile-state={compileState}
      data-approval-state={effectiveApprovalState}
      className={cn(
        "mc-node group relative rounded-md border text-ink-primary transition-[border-color,box-shadow,background-color] duration-150",
        preview ? "w-[328px]" : isCapsule || imageAtt ? "w-[292px]" : "w-[264px]",
        cardSurfaceClass,
        zoneTheme && "border-l-[3px]",
        zoneTheme?.accentLeft,
        isAnnotation && "border-l-[3px]",
        isAnnotation &&
          (isNodeStale
            ? "border-l-danger-accent"
            : isNodeBlocked
              ? "border-l-blocked-accent"
              : kindTheme.accentLeft),
        !replayMode && isLinkTarget && "cursor-crosshair hover:border-accent-link"
      )}
    >
      <NodeToolbar nodeId={node.id} isVisible={showNodeToolbar} position={Position.Top} offset={10}>
        <motion.div
          initial={{ opacity: 0, y: 4, scale: 0.96 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          transition={{ ...SPRING_SNAPPY, opacity: FAST_TRANSITION }}
          role="toolbar"
          aria-label={locale === "zh" ? "节点快捷操作" : "Node quick actions"}
          className="nodrag nopan flex items-center gap-0.5 rounded-full border border-border-default bg-surface p-1 shadow-sm"
        >
          {onStartLinkFromNode && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onStartLinkFromNode(node.id);
              }}
              title={locale === "zh" ? "从此节点连线 (L)" : "Link from node (L)"}
              className="inline-flex h-7 items-center gap-1 rounded-full px-2 text-xs font-medium text-ink-secondary transition-colors hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
            >
              <Link2 size={13} aria-hidden="true" />
              <span>{locale === "zh" ? "连线" : "Link"}</span>
            </button>
          )}
          <button type="button" className="h-7 rounded-full px-2 text-xs font-medium text-accent-link hover:bg-surface-active"
            onClick={e => { e.stopPropagation(); void createThread(node); }}>
            {locale === "zh" ? "派发" : "Dispatch"}
          </button>
          {onAskAgentAboutNode && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onAskAgentAboutNode(node.title, node.id);
              }}
              title={locale === "zh" ? "围绕此节点提问 Agent" : "Ask Agent about node"}
              className="inline-flex h-7 items-center gap-1 rounded-full px-2 text-xs font-medium text-ink-secondary transition-colors hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
            >
              <Bot size={13} aria-hidden="true" />
              <span>{locale === "zh" ? "问 Agent" : "Ask"}</span>
            </button>
          )}
          {onTraceImpactNode && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onTraceImpactNode(node.id);
              }}
              title={locale === "zh" ? "波及影响分析" : "Trace impact"}
              aria-label={locale === "zh" ? "波及影响分析" : "Trace impact"}
              className="inline-flex h-7 w-7 items-center justify-center rounded-full text-ink-secondary transition-colors hover:bg-impact-source-bg hover:text-impact-source-ink cursor-pointer"
            >
              <Zap size={13} aria-hidden="true" />
            </button>
          )}
          {onTogglePinNode && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onTogglePinNode(node.id);
              }}
              title={locale === "zh" ? (isPinnedToContext ? "取消常驻上下文" : "常驻到上下文") : isPinnedToContext ? "Unpin from context" : "Pin to context"}
              aria-label={locale === "zh" ? (isPinnedToContext ? "取消常驻上下文" : "常驻到上下文") : isPinnedToContext ? "Unpin from context" : "Pin to context"}
              aria-pressed={isPinnedToContext}
              className={cn(
                "inline-flex h-7 w-7 items-center justify-center rounded-full transition-colors cursor-pointer",
                isPinnedToContext
                  ? "bg-evidence-bg text-accent-link"
                  : "text-ink-secondary hover:bg-surface-muted hover:text-ink-primary"
              )}
            >
              <Pin size={13} aria-hidden="true" />
            </button>
          )}
          {onArchiveNode && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onArchiveNode(node.id);
              }}
              title={locale === "zh" ? "归档节点 (Delete)" : "Archive node (Delete)"}
              aria-label={locale === "zh" ? "归档节点" : "Archive node"}
              className="inline-flex h-7 w-7 items-center justify-center rounded-full text-ink-muted transition-colors hover:bg-danger-bg hover:text-danger-ink cursor-pointer"
            >
              <Trash2 size={13} aria-hidden="true" />
            </button>
          )}
        </motion.div>
      </NodeToolbar>

      <Handle id="top-tgt" type="target" position={Position.Top} data-visible-handle="true" className="mc-flow-handle" />
      <Handle id="top-src" type="source" position={Position.Top} className="mc-flow-handle" />
      <Handle id="left-tgt" type="target" position={Position.Left} data-visible-handle="true" className="mc-flow-handle" />
      <Handle id="left-src" type="source" position={Position.Left} className="mc-flow-handle" />
      <Handle id="right-src" type="source" position={Position.Right} data-visible-handle="true" className="mc-flow-handle" />
      <Handle id="right-tgt" type="target" position={Position.Right} className="mc-flow-handle" />

      <div className="overflow-hidden rounded-[9px]">
      {/* Mineral Kind Header Strip (each of the 8 node kinds carries its own distinct mineral hue) */}
      <div
        className={cn(
          "flex items-center justify-between gap-2 border-b px-3 py-1.5 text-[11px] leading-4",
          isImpactDimmed
            ? "border-border-subtle bg-surface-muted/70 text-ink-muted"
            : zoneTheme?.header ?? kindTheme.header
        )}
      >
        <span className="inline-flex min-w-0 items-center gap-1.5 font-mono font-semibold uppercase tracking-[0.03em]">
          {activeRuns > 0 && <span className="rounded-full bg-module-bg px-1.5 text-module-ink"
            title={locale === "zh" ? "运行中" : "Running"}>● {activeRuns}</span>}
          <KindIcon kind={node.kind} isExternal={isExternalService} />
          <span className="truncate">
            {isCapsule
              ? t.nodeKinds.capsule
              : isExternalService
                ? locale === "zh"
                  ? "外部服务"
                  : "EXTERNAL"
                : t.nodeKinds[node.kind]}
          </span>
          {isCapsule && version != null && (
            <span className="rounded-full bg-surface/70 px-1.5 normal-case">v{version}</span>
          )}
        </span>

        <div className="flex shrink-0 items-center gap-1">
          {replayMode && replayDiffStatus === "added" && (
            <span className="rounded-[3px] border border-diff-added-border bg-diff-added-bg px-1.5 py-0.5 text-[11px] font-semibold leading-none text-diff-added-ink">
              {locale === "zh" ? "+ 新增" : "+ NEW"}
            </span>
          )}
          {replayMode && replayDiffStatus === "modified" && (
            <span className="rounded-[3px] border border-dashed border-diff-modified-border bg-diff-modified-bg px-1.5 py-0.5 text-[11px] font-semibold leading-none text-diff-modified-ink">
              {locale === "zh" ? "~ 改动" : "~ MOD"}
            </span>
          )}
          {impactRole === "source" && (
            <span className="rounded-[3px] border border-impact-source-border bg-impact-source-bg px-1.5 py-0.5 text-[11px] font-semibold leading-none text-impact-source-ink">
              {locale === "zh" ? "波及源" : "Source"}
            </span>
          )}
          {impactRole === "hit" && (
            <span className="rounded-[3px] border border-impact-hit-border bg-impact-hit-bg px-1.5 py-0.5 text-[11px] font-semibold leading-none text-impact-hit-ink">
              {locale === "zh" ? "受影响" : "Impacted"}
            </span>
          )}
          {!replayMode && node.progress === "planned" && !isOverview && (
            <span className="inline-flex items-center gap-1 rounded-[4px] border border-dashed border-border-interactive bg-surface/90 px-1.5 py-0.5 text-[10.5px] font-medium leading-none text-ink-secondary">
              <span className="h-1.5 w-1.5 rounded-full bg-border-interactive" aria-hidden="true" />
              {t.nodeProgress.planned}
            </span>
          )}
          {!replayMode && node.progress === "building" && (
            <span className="inline-flex items-center gap-1 rounded-[4px] border border-module-border bg-surface/95 px-1.5 py-0.5 text-[10.5px] font-semibold leading-none text-module-ink">
              <span className="h-1.5 w-1.5 rounded-full bg-module-accent" aria-hidden="true" />
              {t.nodeProgress.building}
            </span>
          )}
          {!replayMode && node.progress === "verified" && !isNodeStale && !isOverview && (
            <span className="inline-flex items-center gap-0.5 rounded-[4px] border border-success-border bg-success-bg px-1.5 py-0.5 text-[10.5px] font-semibold leading-none text-success-ink">
              <Check size={10} strokeWidth={2.5} aria-hidden="true" />
              {t.nodeProgress.verified}
            </span>
          )}
          {hiddenCaveatCount > 0 && (
            <span
              title={
                locale === "zh"
                  ? `纯净视图已隐藏 ${hiddenCaveatCount} 条约束/冲突依据`
                  : `${hiddenCaveatCount} hidden caveat/conflict link(s)`
              }
              className="inline-flex items-center gap-0.5 rounded-[3px] bg-warning-bg px-1.5 py-0.5 text-[0.64rem] font-semibold leading-none text-warning-ink"
            >
              <AlertTriangle size={10} aria-hidden="true" />
              {hiddenCaveatCount}
            </span>
          )}
          {hiddenEvidenceCount > 0 && (
            <span
              title={
                locale === "zh"
                  ? `纯净视图已隐藏 ${hiddenEvidenceCount} 个关联证据/参考节点`
                  : `${hiddenEvidenceCount} hidden evidence/reference node(s)`
              }
              className="inline-flex items-center gap-0.5 rounded-[3px] bg-surface-muted px-1.5 py-0.5 text-[0.64rem] font-medium leading-none text-ink-secondary"
            >
              <BookOpen size={9} aria-hidden="true" />
              {hiddenEvidenceCount}
            </span>
          )}
          {effectiveApprovalState === "ghost-add" && (
            <span className="rounded-[3px] border border-diff-added-border/60 bg-diff-added-bg px-1.5 py-0.5 text-[0.63rem] font-semibold leading-none text-diff-added-ink">
              {locale === "zh" ? "+ 提案预览" : "+ Proposed"}
            </span>
          )}
          {effectiveApprovalState === "updating" && (
            <span className="rounded-[3px] bg-warning-bg px-1.5 py-0.5 text-[0.63rem] font-semibold leading-none text-warning-ink">
              {locale === "zh" ? "~ 待审批" : "~ Pending"}
            </span>
          )}
          {effectiveApprovalState === "removing" && (
            <span className="rounded-[3px] border border-diff-removed-border/60 bg-diff-removed-bg px-1.5 py-0.5 text-[0.63rem] font-semibold leading-none text-diff-removed-ink">
              {locale === "zh" ? "- 待移除" : "- Removing"}
            </span>
          )}
          {isCapsule && caveatCount > 0 && (
            <span
              title={t.caveatTooltip}
              className="inline-flex items-center gap-0.5 rounded-[3px] bg-warning-bg px-1.5 py-0.5 text-[0.63rem] font-semibold leading-none text-warning-ink"
            >
              <AlertTriangle size={10} aria-hidden="true" />
              {caveatCount}
            </span>
          )}
          {isCapsule && capsuleId && onExpandCapsule && (
            <button
              type="button"
              title={t.expandBtn}
              onClick={(e) => {
                e.stopPropagation();
                onExpandCapsule?.(capsuleId);
              }}
              className="nodrag inline-flex h-5 w-5 items-center justify-center rounded-[3px] text-ink-muted transition-colors hover:bg-surface hover:text-ink-primary cursor-pointer"
            >
              <Maximize2 size={11} aria-hidden="true" />
            </button>
          )}
          {isNodeBlocked && (
            <span className="rounded-[4px] border border-blocked-border bg-blocked-bg px-1.5 py-0.5 text-[10.5px] font-semibold leading-none text-blocked-ink">
              {t.nodeProgress.blocked}
            </span>
          )}
          {isNodeStale && (
            <span className="rounded-[4px] border border-danger-border bg-danger-bg px-1.5 py-0.5 text-[10.5px] font-semibold leading-none text-danger-ink">
              {t.nodeProgress.stale}
            </span>
          )}
        </div>
      </div>

      {/* Main Content Body */}
      <div className="px-3 py-2.5">
        <div
          className={cn(
            "font-semibold",
            isCapsule && "line-clamp-2 break-words",
            isOverview ? "text-[15px] leading-[21px]" : "text-[14px] leading-[20px]",
            isImpactDimmed ? "text-ink-muted" : "text-ink-primary"
          )}
        >
          {displayTitle}
        </div>

        {!isOverview && displayContent && (
          <p
            className={cn(
              "m-0 mt-1 whitespace-pre-line text-[12.5px] leading-[18px]",
              isCompact || attachments.length > 0 ? "line-clamp-1" : "line-clamp-2",
              isPlannedDimmed || isImpactDimmed ? "text-ink-muted" : "text-ink-secondary"
            )}
          >
            {displayContent}
          </p>
        )}

        {!isOverview && preview && (
          <div className="mt-2 grid grid-cols-2 gap-1 rounded-[6px] border border-border-subtle/80 bg-surface-subtle/60 p-1.5">
            {[...preview.nodes].sort((a, b) => previewPriority(a) - previewPriority(b)).slice(0, 5).map((child) => (
              <button
                key={child.id}
                type="button"
                title={[child.title, child.primary_code_ref].filter(Boolean).join(" · ")}
                className="nodrag nopan flex h-6 min-w-0 cursor-pointer items-center gap-1.5 rounded border border-border-subtle bg-surface px-1.5 text-[11.5px] font-medium text-ink-secondary hover:border-accent-link hover:text-accent-link"
                onDoubleClick={(e) => e.stopPropagation()}
                onClick={(e) => {
                  e.stopPropagation();
                  onOpenCapsuleChildNode?.(preview.source_canvas_id, child.id);
                }}
              >
                <span aria-hidden="true" className={cn("size-1.5 shrink-0 rounded-full", CHILD_DOT[child.kind])} />
                <span className="truncate">{child.title}</span>
              </button>
            ))}
            {preview.nodes.length > 5 && (
              <span className="place-self-center rounded-full bg-surface-muted px-2 text-[11px] font-medium text-ink-secondary">
                +{preview.nodes.length - 5}
              </span>
            )}
          </div>
        )}

        {!isOverview && Boolean(constraints?.length) && (
          <div className="mt-1.5 flex gap-1">
            {constraints?.map((text, index) => (
              <span key={index} title={text} className="inline-flex min-w-0 items-center gap-1 rounded-full border border-warning-border bg-warning-bg px-1.5 py-0.5 text-[11px] leading-4 text-warning-ink">
                <AlertTriangle size={10} className="shrink-0" aria-hidden="true" />
                <span className="truncate">{text}</span>
              </span>
            ))}
          </div>
        )}

        {isCapsule && !replayMode && (!isOverview || preview) && (
          <div className="mt-2 flex items-center gap-1 border-t border-border-subtle pt-1.5 text-[11.5px] font-medium text-ink-muted">
            <span className="mr-auto truncate">{capsuleSourceTitle || (locale === "zh" ? "子画布模块" : "Subsystem")}</span>
            {preview && onToggleUnfoldCapsule && (
              <button
                type="button"
                className="nodrag nopan h-6 shrink-0 cursor-pointer rounded border border-capsule-border bg-surface px-2 text-capsule-ink hover:bg-capsule-bg"
                onDoubleClick={(e) => e.stopPropagation()}
                onClick={(e) => {
                  e.stopPropagation();
                  onToggleUnfoldCapsule(node.id);
                }}
              >
                {t.unfold}
              </button>
            )}
            {sourceId && onOpenCapsule && (
              <button
                type="button"
                className="nodrag nopan inline-flex h-6 shrink-0 cursor-pointer items-center gap-0.5 rounded px-1 text-ink-secondary hover:bg-surface hover:text-accent-link"
                onDoubleClick={(e) => e.stopPropagation()}
                onClick={(e) => {
                  e.stopPropagation();
                  onOpenCapsule(sourceId);
                }}
              >
                {t.openCanvas}
                <ArrowUpRight size={11} aria-hidden="true" />
              </button>
            )}
          </div>
        )}

        {/* Clean Multimodal Preview */}
        {!isOverview && imageAtt && resolveArtifactUrl && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onInspectNode?.(node.id);
            }}
            className={cn(
              "nodrag mt-2 block w-full overflow-hidden rounded-[4px] border border-border-subtle bg-surface-subtle transition-colors hover:border-border-strong cursor-pointer",
              isImpactDimmed && "opacity-60"
            )}
            title={imageAtt.title}
          >
            <div className="aspect-[16/10] w-full overflow-hidden">
              <img
                src={resolveArtifactUrl(imageAtt.uri)}
                alt={imageAtt.title}
                loading="lazy"
                width={268}
                height={168}
                className="h-full w-full object-cover"
              />
            </div>
          </button>
        )}

        {!isOverview && !imageAtt && htmlAtt && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onInspectNode?.(node.id);
            }}
            className="nodrag mt-2 flex w-full items-center justify-between gap-2 rounded-[4px] border border-border-subtle bg-surface/85 px-2 py-1 text-left text-[12px] text-ink-secondary transition-colors hover:border-accent-link hover:text-accent-link cursor-pointer"
          >
            <span className="inline-flex min-w-0 items-center gap-1.5">
              <Globe size={11} className="shrink-0 text-accent-link" aria-hidden="true" />
              <span className="truncate font-mono">{htmlAtt.title}</span>
            </span>
            <span className="shrink-0 font-mono text-[11px] font-semibold text-ink-muted">
              HTML
            </span>
          </button>
        )}

        {!isOverview && !imageAtt && !htmlAtt && codeAtt && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onInspectNode?.(node.id);
            }}
            className={cn(
              "nodrag mt-2 flex w-full items-center justify-between gap-2 rounded-[4px] border px-2 py-1 text-left font-mono text-[12px] transition-colors cursor-pointer",
              isStale
                ? "border-danger-border bg-danger-bg text-danger-ink"
                : "border-border-subtle bg-surface/85 text-ink-secondary hover:border-border-strong hover:text-ink-primary"
            )}
            title={codeAtt.uri}
          >
            <span className="inline-flex min-w-0 items-center gap-1.5">
              <Code2 size={11} className="shrink-0" aria-hidden="true" />
              <span className="truncate">
                {codeAtt.title}
                {codeAtt.line_start && codeAtt.line_end
                  ? `:${codeAtt.line_start}-${codeAtt.line_end}`
                  : ""}
              </span>
            </span>
            {isStale && <AlertTriangle size={11} className="shrink-0" aria-hidden="true" />}
          </button>
        )}

        {!isOverview && !imageAtt && !htmlAtt && !codeAtt && repoAtt && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onInspectNode?.(node.id);
            }}
            className="nodrag mt-2 flex w-full items-center gap-1.5 rounded-[4px] border border-border-subtle bg-surface/85 px-2 py-1 text-left font-mono text-[12px] text-ink-secondary transition-colors hover:border-border-strong hover:text-ink-primary cursor-pointer"
            title={repoAtt.uri}
          >
            <GitBranch size={11} className="shrink-0 text-icon-muted" aria-hidden="true" />
            <span className="truncate">{repoAtt.title}</span>
          </button>
        )}

        {!isOverview && !imageAtt && !htmlAtt && !codeAtt && !repoAtt && attachments.length > 0 && (
          <div className="mt-2 inline-flex items-center gap-1.5 rounded-[4px] bg-surface-subtle px-2 py-0.5 font-mono text-[12px] text-ink-muted">
            <Paperclip size={10} aria-hidden="true" />
            <span className="truncate">{attachments[0].title}</span>
          </div>
        )}
      </div>

      {/* Inset Dashed Extension Point Slot (uses app.css warning tokens consistently) */}
      {!isOverview && highlightExtensionPoints && hasExtensionPoint && (
        <div className="flex items-center justify-between gap-2 border-t border-dashed border-warning-border bg-warning-bg px-3 py-1 font-mono text-[11px] text-warning-ink">
          <span className="inline-flex items-center gap-1">
            <Plug size={10} className="shrink-0" aria-hidden="true" />
            <span>{locale === "zh" ? "扩展点" : "EXT"}</span>
          </span>
          <span className="truncate font-semibold">{extensionPointLabel}</span>
        </div>
      )}
      </div>

      <Handle id="bottom-src" type="source" position={Position.Bottom} data-visible-handle="true" className="mc-flow-handle" />
      <Handle id="bottom-tgt" type="target" position={Position.Bottom} className="mc-flow-handle" />
    </div>
  );
});
