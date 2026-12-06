import { Handle, Position, type NodeProps } from "@xyflow/react";
import {
  AlertTriangle,
  BookOpen,
  Box,
  Check,
  CheckCircle2,
  Code2,
  FileCode2,
  GitBranch,
  Globe,
  HelpCircle,
  Layers,
  Lightbulb,
  Maximize2,
  Paperclip,
} from "lucide-react";

import type { CapsuleModel, NodeModel, NodeProgress } from "../../api/types";
import { Badge, Button, cn } from "../../components/ui";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";

export type NodeImpactRole = "none" | "source" | "hit" | "dimmed";

export interface CanvasFlowNodeData extends Record<string, unknown> {
  node: NodeModel;
  capsule?: CapsuleModel;
  highlighted?: boolean;
  impactRole?: NodeImpactRole;
  isStale?: boolean;
  isLinkSource?: boolean;
  isLinkTarget?: boolean;
  locale: Locale;
  resolveArtifactUrl?: (uri: string) => string;
  onExpandCapsule?: (capsuleId: string) => void;
  onOpenSourceRef?: (sourceRef: string) => void;
  onInspectNode?: (nodeId: string) => void;
}

const TOP_BAR_CLASSES: Record<NodeModel["kind"], string> = {
  module: "border-t-[2.5px] border-t-module-accent",
  artifact: "border-t-[2.5px] border-t-artifact-accent",
  reference: "border-t-[2.5px] border-t-reference-accent",
  decision: "border-t-[2.5px] border-t-decision-accent",
  evidence: "border-t-[2.5px] border-t-evidence-accent",
  claim: "border-t-[2.5px] border-t-claim-accent",
  question: "border-t-[2.5px] border-t-question-accent",
  capsule: "border-capsule-border bg-gradient-to-b from-[#fafbff] to-surface",
};

const PROGRESS_DOT_CLASSES: Record<NodeProgress, string> = {
  planned: "bg-ink-faint",
  building: "bg-module-accent",
  verified: "bg-artifact-accent",
  blocked: "bg-question-accent",
  stale: "bg-danger-ink",
};

function KindIcon({ kind }: { kind: NodeModel["kind"] }) {
  switch (kind) {
    case "module":
      return <Layers size={12} aria-hidden="true" />;
    case "artifact":
      return <FileCode2 size={12} aria-hidden="true" />;
    case "reference":
      return <GitBranch size={12} aria-hidden="true" />;
    case "decision":
      return <CheckCircle2 size={12} aria-hidden="true" />;
    case "evidence":
      return <BookOpen size={12} aria-hidden="true" />;
    case "claim":
      return <Lightbulb size={12} aria-hidden="true" />;
    case "question":
      return <HelpCircle size={12} aria-hidden="true" />;
    case "capsule":
      return <Box size={12} aria-hidden="true" />;
  }
}

export function CanvasNodeCard({ data, selected }: NodeProps) {
  const {
    node,
    capsule,
    highlighted,
    impactRole = "none",
    isStale = false,
    isLinkSource,
    isLinkTarget,
    locale,
    resolveArtifactUrl,
    onExpandCapsule,
    onOpenSourceRef,
    onInspectNode,
  } = data as CanvasFlowNodeData;
  const t = TRANSLATIONS[locale || "zh"];
  const caveatCount = capsule ? capsule.system_caveat_refs.length : 0;
  const capsuleId =
    capsule?.id ||
    (typeof node.metadata.capsule_id === "string" ? node.metadata.capsule_id : undefined);
  const isCapsule = node.kind === "capsule";
  const attachments = node.attachments ?? [];
  const imageAtt = attachments.find((a) => a.type === "image");
  const htmlAtt = attachments.find((a) => a.type === "html");
  const codeAtt = attachments.find((a) => a.type === "code_ref");
  const repoAtt = attachments.find((a) => a.type === "repo" || a.type === "url");
  const effectiveProgress: NodeProgress | null = isStale ? "stale" : node.progress ?? null;

  return (
    <div
      className={cn(
        "rounded-md border bg-surface p-3 text-ink-primary shadow-xs transition-[border-color,box-shadow,opacity] duration-150",
        isCapsule || imageAtt ? "w-[292px]" : "w-[264px]",
        isCapsule ? TOP_BAR_CLASSES.capsule : cn("border-border-default", TOP_BAR_CLASSES[node.kind]),
        isStale && impactRole === "none" && "border-danger-border",
        selected &&
          impactRole === "none" &&
          "border-accent-link shadow-[0_0_0_3px_rgba(37,99,235,0.12),0_4px_12px_rgba(17,24,39,0.06)]",
        highlighted &&
          !selected &&
          impactRole === "none" &&
          "border-accent-link shadow-[0_0_0_2px_rgba(37,99,235,0.16)]",
        isLinkSource && "border-accent-primary shadow-[0_0_0_3px_rgba(17,24,39,0.14)]",
        isLinkTarget && "cursor-crosshair hover:border-accent-link",
        impactRole === "source" &&
          "border-danger-ink shadow-[0_0_0_3px_rgba(220,38,38,0.16),0_4px_12px_rgba(220,38,38,0.08)]",
        impactRole === "hit" &&
          "border-question-accent shadow-[0_0_0_3px_rgba(217,119,6,0.18),0_4px_12px_rgba(217,119,6,0.08)]",
        impactRole === "dimmed" && "opacity-30"
      )}
    >
      <Handle id="top-tgt" type="target" position={Position.Top} className="mc-flow-handle" />
      <Handle
        id="top-src"
        type="source"
        position={Position.Top}
        className="mc-flow-handle opacity-0"
      />

      {/* Header: Universal Kind Badge + Progress Indicator / Source Pill */}
      <div className="mb-2 flex items-center justify-between gap-2">
        <Badge tone={node.kind}>
          <KindIcon kind={node.kind} />
          <span>
            {isCapsule && capsule
              ? `${t.nodeKinds.capsule} · v${capsule.source_version}`
              : t.nodeKinds[node.kind]}
          </span>
        </Badge>

        <div className="flex min-w-0 items-center gap-1.5">
          {effectiveProgress && (
            <span
              title={t.nodeProgress[effectiveProgress]}
              className={cn(
                "inline-flex items-center gap-1 rounded-full border px-1.5 py-0.5 text-[10px] font-medium",
                effectiveProgress === "stale"
                  ? "border-danger-border bg-danger-bg text-danger-ink"
                  : "border-border-subtle bg-surface-subtle text-ink-secondary"
              )}
            >
              <span
                className={cn("h-1.5 w-1.5 rounded-full", PROGRESS_DOT_CLASSES[effectiveProgress])}
                aria-hidden="true"
              />
              <span>{t.nodeProgress[effectiveProgress]}</span>
            </span>
          )}

          {!effectiveProgress && node.source_ref && (
            <button
              type="button"
              className="nodrag max-w-[128px] truncate rounded-sm bg-surface-muted px-1.5 py-0.5 font-mono text-[11px] text-ink-secondary transition-colors hover:bg-evidence-bg hover:text-accent-link cursor-pointer"
              title={node.source_ref}
              onClick={(e) => {
                e.stopPropagation();
                onOpenSourceRef?.(node.source_ref!);
              }}
            >
              {node.source_ref}
            </button>
          )}
        </div>
      </div>

      {/* Node Title & Content */}
      <div className="text-[13px] font-semibold leading-snug text-ink-primary">{node.title}</div>

      {node.content && (
        <p className="m-0 mt-1 line-clamp-2 whitespace-pre-line text-xs leading-relaxed text-ink-secondary">
          {node.content}
        </p>
      )}

      {/* Multimodal Attachment Micro-Previews */}
      {imageAtt && resolveArtifactUrl && (
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onInspectNode?.(node.id);
          }}
          className="nodrag mt-2 block w-full overflow-hidden rounded-sm border border-border-subtle bg-surface-subtle text-left transition-colors hover:border-border-strong cursor-pointer"
          title={imageAtt.title}
        >
          <div className="aspect-[16/10] w-full overflow-hidden bg-surface-subtle">
            <img
              src={resolveArtifactUrl(imageAtt.uri)}
              alt={imageAtt.title}
              loading="lazy"
              width={266}
              height={166}
              className="h-full w-full object-cover"
            />
          </div>
          <div className="flex items-center justify-between gap-2 border-t border-border-subtle bg-surface px-2 py-1 text-[11px] text-ink-muted">
            <span className="truncate font-mono">{imageAtt.title}</span>
            {attachments.length > 1 && (
              <span className="shrink-0 font-mono text-[10px] text-ink-faint">
                +{attachments.length - 1}
              </span>
            )}
          </div>
        </button>
      )}

      {!imageAtt && htmlAtt && (
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onInspectNode?.(node.id);
          }}
          className="nodrag mt-2 flex w-full items-center justify-between gap-2 rounded-sm border border-border-subtle bg-surface-subtle px-2 py-1.5 text-left text-[11px] text-ink-secondary transition-colors hover:border-accent-link hover:text-accent-link cursor-pointer"
        >
          <span className="inline-flex min-w-0 items-center gap-1.5">
            <Globe size={12} className="shrink-0 text-accent-link" aria-hidden="true" />
            <span className="truncate font-mono">{htmlAtt.title}</span>
          </span>
          <span className="shrink-0 rounded-sm bg-module-bg px-1.5 py-0.5 text-[10px] font-semibold text-module-ink">
            HTML
          </span>
        </button>
      )}

      {codeAtt && (
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onInspectNode?.(node.id);
          }}
          className={cn(
            "nodrag mt-2 flex w-full items-center justify-between gap-2 rounded-sm border px-2 py-1.5 text-left font-mono text-[11px] transition-colors cursor-pointer",
            isStale
              ? "border-danger-border bg-danger-bg text-danger-ink hover:border-danger-ink"
              : "border-border-subtle bg-surface-subtle text-ink-secondary hover:border-border-strong hover:text-ink-primary"
          )}
          title={codeAtt.uri}
        >
          <span className="inline-flex min-w-0 items-center gap-1.5">
            <Code2 size={12} className="shrink-0" aria-hidden="true" />
            <span className="truncate">
              {codeAtt.title}
              {codeAtt.line_start && codeAtt.line_end
                ? ` · L${codeAtt.line_start}-${codeAtt.line_end}`
                : ""}
            </span>
          </span>
          {isStale ? (
            <AlertTriangle size={12} className="shrink-0 text-danger-ink" aria-hidden="true" />
          ) : (
            <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-artifact-accent" aria-hidden="true" />
          )}
        </button>
      )}

      {!imageAtt && !htmlAtt && !codeAtt && repoAtt && (
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onInspectNode?.(node.id);
          }}
          className="nodrag mt-2 flex w-full items-center justify-between gap-2 rounded-sm border border-border-subtle bg-surface-subtle px-2 py-1 text-left font-mono text-[11px] text-ink-secondary transition-colors hover:border-border-strong hover:text-ink-primary cursor-pointer"
          title={repoAtt.uri}
        >
          <span className="inline-flex min-w-0 items-center gap-1.5">
            <GitBranch size={11} className="shrink-0 text-ink-muted" aria-hidden="true" />
            <span className="truncate">{repoAtt.title}</span>
          </span>
          <span className="shrink-0 text-[10px] text-ink-faint">
            {repoAtt.type === "repo" ? "repo" : "url"}
          </span>
        </button>
      )}

      {!imageAtt && !htmlAtt && !codeAtt && !repoAtt && attachments.length > 0 && (
        <div className="mt-2 inline-flex items-center gap-1 rounded-sm bg-surface-subtle px-1.5 py-0.5 font-mono text-[11px] text-ink-muted">
          <Paperclip size={11} aria-hidden="true" />
          <span>{attachments[0].title}</span>
          {attachments.length > 1 && <span>+{attachments.length - 1}</span>}
        </div>
      )}

      {/* Capsule Footer */}
      {isCapsule && capsuleId && (
        <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-border-subtle pt-2">
          {caveatCount > 0 ? (
            <Badge tone="warning" pill title={t.caveatTooltip} className="mc-tabular">
              <AlertTriangle size={11} aria-hidden="true" />
              {t.caveatCount(caveatCount)}
            </Badge>
          ) : (
            <Badge tone="success" pill>
              <Check size={11} aria-hidden="true" />
              {t.contractClean}
            </Badge>
          )}
          <Button
            variant="primary"
            size="sm"
            className="nodrag h-6 min-h-6 px-2 text-[11px]"
            onClick={(e) => {
              e.stopPropagation();
              onExpandCapsule?.(capsuleId);
            }}
          >
            <Maximize2 size={11} aria-hidden="true" />
            {t.expandBtn}
          </Button>
        </div>
      )}

      <Handle id="bottom-src" type="source" position={Position.Bottom} className="mc-flow-handle" />
      <Handle
        id="bottom-tgt"
        type="target"
        position={Position.Bottom}
        className="mc-flow-handle opacity-0"
      />
    </div>
  );
}
