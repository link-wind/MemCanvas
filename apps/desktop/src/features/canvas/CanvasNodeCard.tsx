import { Handle, Position, type NodeProps } from "@xyflow/react";
import {
  AlertTriangle,
  BookOpen,
  Box,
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
import { memo, useState } from "react";

import type { CapsuleModel, NodeModel, NodeProgress } from "../../api/types";
import { Badge, cn } from "../../components/ui";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";

export type NodeImpactRole = "none" | "source" | "hit" | "dimmed";

export interface CanvasFlowNodeData extends Record<string, unknown> {
  node: NodeModel;
  capsule?: CapsuleModel;
  highlighted?: boolean;
  isApprovalTarget?: boolean;
  impactRole?: NodeImpactRole;
  isStale?: boolean;
  isLinkSource?: boolean;
  isLinkTarget?: boolean;
  locale: Locale;
  resolveArtifactUrl?: (uri: string) => string;
  onExpandCapsule?: (capsuleId: string) => void;
  onOpenSourceRef?: (sourceRef: string) => void;
  onInspectNode?: (nodeId: string) => void;
  onDropFileOnNode?: (nodeId: string, file: File) => void;
}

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
      return <Layers size={13} aria-hidden="true" />;
    case "artifact":
      return <FileCode2 size={13} aria-hidden="true" />;
    case "reference":
      return <GitBranch size={13} aria-hidden="true" />;
    case "decision":
      return <CheckCircle2 size={13} aria-hidden="true" />;
    case "evidence":
      return <BookOpen size={13} aria-hidden="true" />;
    case "claim":
      return <Lightbulb size={13} aria-hidden="true" />;
    case "question":
      return <HelpCircle size={13} aria-hidden="true" />;
    case "capsule":
      return <Box size={13} aria-hidden="true" />;
  }
}

export const CanvasNodeCard = memo(function CanvasNodeCard({ data, selected }: NodeProps) {
  const {
    node,
    capsule,
    highlighted,
    isApprovalTarget = false,
    impactRole = "none",
    isStale = false,
    isLinkSource,
    isLinkTarget,
    locale,
    resolveArtifactUrl,
    onExpandCapsule,
    onInspectNode,
    onDropFileOnNode,
  } = data as CanvasFlowNodeData;

  const [dragOver, setDragOver] = useState(false);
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
  const displayTitle = isCapsule ? node.title.replace(/^\[Capsule\]\s*/i, "") : node.title;
  const displayContent = isCapsule ? node.content.replace(/^Purpose:\s*/i, "") : node.content;

  return (
    <div
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("Files")) {
          e.preventDefault();
          e.stopPropagation();
          setDragOver(true);
        }
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(e) => {
        const file = e.dataTransfer.files?.[0];
        if (file && onDropFileOnNode) {
          e.preventDefault();
          e.stopPropagation();
          setDragOver(false);
          onDropFileOnNode(node.id, file);
        }
      }}
      className={cn(
        "group rounded-md border bg-surface p-4 text-ink-primary shadow-xs transition-[border-color,box-shadow,opacity,transform] duration-150 hover:shadow-sm",
        isCapsule || imageAtt ? "w-[316px]" : "w-[288px]",
        isCapsule
          ? "border-capsule-border bg-gradient-to-b from-[#fafbff] to-surface"
          : "border-border-default/85 hover:border-border-strong",
        dragOver && "border-accent-link bg-surface-active shadow-[0_0_0_3px_rgba(37,99,235,0.16)]",
        isStale && impactRole === "none" && "border-danger-border",
        selected &&
          impactRole === "none" &&
          "border-accent-link shadow-[0_0_0_2.5px_rgba(37,99,235,0.14),0_6px_16px_rgba(15,23,42,0.07)]",
        highlighted &&
          !selected &&
          impactRole === "none" &&
          "border-accent-link shadow-[0_0_0_2px_rgba(37,99,235,0.14)]",
        isApprovalTarget &&
          impactRole === "none" &&
          "border-question-accent border-dashed bg-[#fffdf7] shadow-[0_0_0_3px_rgba(217,119,6,0.22),0_6px_18px_rgba(217,119,6,0.12)]",
        isLinkSource && "border-accent-primary shadow-[0_0_0_3px_rgba(17,24,39,0.14)]",
        isLinkTarget && "cursor-crosshair hover:border-accent-link",
        impactRole === "source" &&
          "border-danger-ink shadow-[0_0_0_3px_rgba(220,38,38,0.15),0_6px_16px_rgba(220,38,38,0.08)]",
        impactRole === "hit" &&
          "border-question-accent shadow-[0_0_0_3px_rgba(217,119,6,0.16),0_6px_16px_rgba(217,119,6,0.08)]",
        impactRole === "dimmed" && "opacity-25"
      )}
    >
      <Handle id="top-tgt" type="target" position={Position.Top} className="mc-flow-handle" />
      <Handle
        id="top-src"
        type="source"
        position={Position.Top}
        className="mc-flow-handle opacity-0"
      />
      <Handle
        id="left-tgt"
        type="target"
        position={Position.Left}
        isConnectable={false}
        className="mc-flow-handle opacity-0"
      />
      <Handle
        id="left-src"
        type="source"
        position={Position.Left}
        isConnectable={false}
        className="mc-flow-handle opacity-0"
      />
      <Handle
        id="right-src"
        type="source"
        position={Position.Right}
        isConnectable={false}
        className="mc-flow-handle opacity-0"
      />
      <Handle
        id="right-tgt"
        type="target"
        position={Position.Right}
        isConnectable={false}
        className="mc-flow-handle opacity-0"
      />

      {/* Minimal Header: quiet role pill + functional status dot only */}
      <div className="mb-2 flex items-center justify-between gap-2">
        <Badge tone={node.kind} className="px-2 py-0.5 text-xs font-medium">
          <KindIcon kind={node.kind} />
          <span>
            {isCapsule && capsule ? `v${capsule.source_version}` : t.nodeKinds[node.kind]}
          </span>
        </Badge>

        <div className="flex items-center gap-1.5">
          {isApprovalTarget && (
            <span className="inline-flex items-center gap-1 rounded-full border border-warning-border bg-warning-bg px-2 py-0.5 text-xs font-semibold text-warning-ink">
              {locale === "zh" ? "待审批" : "Pending"}
            </span>
          )}
          {isCapsule && caveatCount > 0 && (
            <span
              title={t.caveatTooltip}
              className="inline-flex items-center gap-1 rounded-full bg-warning-bg px-2 py-0.5 text-xs font-semibold text-warning-ink"
            >
              <AlertTriangle size={11} aria-hidden="true" />
              {caveatCount}
            </span>
          )}

          {isCapsule && capsuleId && (
            <button
              type="button"
              title={t.expandBtn}
              onClick={(e) => {
                e.stopPropagation();
                onExpandCapsule?.(capsuleId);
              }}
              className="nodrag inline-flex h-6 w-6 items-center justify-center rounded-sm text-ink-muted transition-colors hover:bg-capsule-bg hover:text-capsule-ink cursor-pointer"
            >
              <Maximize2 size={13} aria-hidden="true" />
            </button>
          )}

          {!isCapsule && effectiveProgress && (
            <span
              title={t.nodeProgress[effectiveProgress]}
              className={cn(
                "inline-flex items-center gap-1.5 text-xs font-medium",
                effectiveProgress === "stale" ? "text-danger-ink" : "text-ink-muted"
              )}
            >
              <span
                className={cn("h-2 w-2 rounded-full", PROGRESS_DOT_CLASSES[effectiveProgress])}
                aria-hidden="true"
              />
              <span>{t.nodeProgress[effectiveProgress]}</span>
            </span>
          )}
        </div>
      </div>

      {/* Title & Optional Concise Body */}
      <div className="text-[15px] font-semibold leading-snug text-ink-primary">{displayTitle}</div>

      {displayContent && !imageAtt && (
        <p className="m-0 mt-1.5 line-clamp-2 whitespace-pre-line text-[13px] leading-relaxed text-ink-secondary">
          {displayContent}
        </p>
      )}

      {/* Capsule Translucent Micro-Overview */}
      {isCapsule && capsule && (
        <div className="mt-2.5 space-y-1.5 rounded-sm border border-capsule-border/60 bg-capsule-bg/35 px-2.5 py-2">
          {Object.keys(capsule.node_stats ?? {}).length > 0 && (
            <div className="flex flex-wrap gap-1">
              {Object.entries(capsule.node_stats)
                .filter(([, count]) => count > 0)
                .slice(0, 4)
                .map(([kindKey, count]) => (
                  <span
                    key={kindKey}
                    className="mc-tabular rounded-sm border border-border-subtle bg-surface px-1.5 py-0.5 text-xs font-medium text-ink-secondary"
                  >
                    {t.nodeKinds[kindKey as NodeModel["kind"]] || kindKey} {count}
                  </span>
                ))}
            </div>
          )}
          {capsule.contract.key_claims.length > 0 && (
            <div className="truncate text-xs text-ink-secondary">
              • {capsule.contract.key_claims[0].statement}
            </div>
          )}
          <div className="flex items-center justify-between text-xs text-ink-muted">
            <span>
              {locale === "zh" ? "双击钻入子画布" : "Double-click to drill in"}
            </span>
            {capsule.contract.exported_node_ids.length > 0 && (
              <span className="mc-tabular font-mono text-capsule-ink">
                {capsule.contract.exported_node_ids.length}{" "}
                {locale === "zh" ? "导出项" : "exports"}
              </span>
            )}
          </div>
        </div>
      )}

      {/* Clean Multimodal Preview */}
      {imageAtt && resolveArtifactUrl && (
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onInspectNode?.(node.id);
          }}
          className="nodrag mt-2.5 block w-full overflow-hidden rounded-sm border border-border-subtle bg-surface-subtle transition-colors hover:border-border-strong cursor-pointer"
          title={imageAtt.title}
        >
          <div className="aspect-[16/10] w-full overflow-hidden">
            <img
              src={resolveArtifactUrl(imageAtt.uri)}
              alt={imageAtt.title}
              loading="lazy"
              width={284}
              height={178}
              className="h-full w-full object-cover"
            />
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
          className="nodrag mt-2.5 flex w-full items-center justify-between gap-2 rounded-sm border border-border-subtle bg-surface-subtle px-2.5 py-1.5 text-left text-xs text-ink-secondary transition-colors hover:border-accent-link hover:text-accent-link cursor-pointer"
        >
          <span className="inline-flex min-w-0 items-center gap-1.5">
            <Globe size={13} className="shrink-0 text-accent-link" aria-hidden="true" />
            <span className="truncate font-mono">{htmlAtt.title}</span>
          </span>
          <span className="shrink-0 font-mono text-xs font-medium text-module-ink">HTML</span>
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
            "nodrag mt-2.5 flex w-full items-center justify-between gap-2 rounded-sm border px-2.5 py-1.5 text-left font-mono text-xs transition-colors cursor-pointer",
            isStale
              ? "border-danger-border bg-danger-bg text-danger-ink"
              : "border-border-subtle bg-surface-subtle text-ink-secondary hover:border-border-strong hover:text-ink-primary"
          )}
          title={codeAtt.uri}
        >
          <span className="inline-flex min-w-0 items-center gap-1.5">
            <Code2 size={13} className="shrink-0" aria-hidden="true" />
            <span className="truncate">
              {codeAtt.title}
              {codeAtt.line_start && codeAtt.line_end
                ? `:${codeAtt.line_start}-${codeAtt.line_end}`
                : ""}
            </span>
          </span>
          {isStale && <AlertTriangle size={13} className="shrink-0" aria-hidden="true" />}
        </button>
      )}

      {!imageAtt && !htmlAtt && !codeAtt && repoAtt && (
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onInspectNode?.(node.id);
          }}
          className="nodrag mt-2.5 flex w-full items-center gap-1.5 rounded-sm border border-border-subtle bg-surface-subtle px-2.5 py-1.5 text-left font-mono text-xs text-ink-secondary transition-colors hover:border-border-strong hover:text-ink-primary cursor-pointer"
          title={repoAtt.uri}
        >
          <GitBranch size={13} className="shrink-0 text-ink-muted" aria-hidden="true" />
          <span className="truncate">{repoAtt.title}</span>
        </button>
      )}

      {!imageAtt && !htmlAtt && !codeAtt && !repoAtt && attachments.length > 0 && (
        <div className="mt-2.5 inline-flex items-center gap-1.5 rounded-sm bg-surface-subtle px-2 py-1 font-mono text-xs text-ink-muted">
          <Paperclip size={12} aria-hidden="true" />
          <span className="truncate">{attachments[0].title}</span>
          {attachments.length > 1 && <span>+{attachments.length - 1}</span>}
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
});
