import {
  ArrowRight,
  Check,
  CheckCheck,
  Code2,
  ExternalLink,
  FileCode2,
  Globe,
  Maximize2,
  Pencil,
  RotateCcw,
  ShieldAlert,
  Trash2,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import type { NodeKind, NodeModel, PendingApprovalItem } from "../../api/types";
import {
  Badge,
  Button,
  cn,
  Dialog,
  Input,
  isImeComposing,
  SegmentedControl,
  SelectMenu,
  Textarea,
} from "../../components/ui";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import {
  countApprovalEdits,
  formatApprovalEditsReason,
  type ApprovalNodeDraftOverride,
} from "../canvas/approvalPreview";
import { injectStrictPreviewCsp } from "./SafeHtmlFrame";

interface ApprovalReviewCardProps {
  pending: PendingApprovalItem;
  nodes: NodeModel[];
  locale: Locale;
  onRespond: (approved: boolean, reason?: string, approveAllInRun?: boolean) => Promise<void>;
}

function formatByteSize(text: string): string {
  const bytes = new TextEncoder().encode(text).length;
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(1)} KB`;
}

function resolveDisplayName(
  raw: unknown,
  nodeTitleById: Map<string, string>,
  tempTitleById: Map<string, string>
): string {
  if (typeof raw !== "string" || !raw.trim()) return "—";
  const cleaned = raw.trim();
  if (tempTitleById.has(cleaned)) return tempTitleById.get(cleaned)!;
  if (tempTitleById.has(`$${cleaned}`)) return tempTitleById.get(`$${cleaned}`)!;
  const bare = cleaned.includes(":") ? cleaned.split(":")[1] : cleaned;
  return nodeTitleById.get(bare) || tempTitleById.get(bare) || bare;
}

export function ApprovalReviewCard({
  pending,
  nodes,
  locale,
  onRespond,
}: ApprovalReviewCardProps) {
  const t = TRANSLATIONS[locale];
  const canvases = useWorkspaceStore((s) => s.canvases);
  const setHoveredNodeId = useCanvasStore((s) => s.setHoveredNodeId);
  const approvalDraftEdits = useInspectorStore((s) => s.approvalDraftEdits);
  const setApprovalDraftEdits = useInspectorStore((s) => s.setApprovalDraftEdits);
  const [showJson, setShowJson] = useState(false);
  const [expandedReview, setExpandedReview] = useState(false);
  const [artifactTab, setArtifactTab] = useState<"preview" | "source">("source");
  const [lightboxOpen, setLightboxOpen] = useState(false);
  const [expandedRow, setExpandedRow] = useState<number | null>(null);
  const [editingRow, setEditingRow] = useState<number | null>(null);
  const [rejectOpen, setRejectOpen] = useState(false);
  const [rejectReason, setRejectReason] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    setShowJson(false);
    setExpandedReview(false);
    setArtifactTab("source");
    setLightboxOpen(false);
    setExpandedRow(null);
    setEditingRow(null);
    setRejectOpen(false);
    setRejectReason("");
  }, [pending.approval_id]);

  const activeNodeOverrides = useMemo(
    () =>
      approvalDraftEdits?.approvalId === pending.approval_id
        ? approvalDraftEdits.nodesByIndex
        : {},
    [approvalDraftEdits, pending.approval_id]
  );

  const editedCount = useMemo(
    () => countApprovalEdits(approvalDraftEdits, pending.approval_id),
    [approvalDraftEdits, pending.approval_id]
  );

  const updateNodeOverride = (idx: number, patch: Partial<ApprovalNodeDraftOverride>) => {
    const prevMap =
      approvalDraftEdits?.approvalId === pending.approval_id
        ? approvalDraftEdits.nodesByIndex
        : {};
    const nextEntry: ApprovalNodeDraftOverride = { ...(prevMap[idx] ?? {}), ...patch };
    setApprovalDraftEdits({
      approvalId: pending.approval_id,
      nodesByIndex: { ...prevMap, [idx]: nextEntry },
    });
  };

  const resetAllEdits = () => {
    setEditingRow(null);
    setApprovalDraftEdits(null);
  };

  const handleReviseWithEdits = async () => {
    if (submitting) return;
    const reason = formatApprovalEditsReason(pending, approvalDraftEdits, locale);
    if (!reason) return;
    setSubmitting(true);
    try {
      await onRespond(false, reason, false);
    } finally {
      setSubmitting(false);
    }
  };

  const nodeTitleById = useMemo(
    () => new Map(nodes.map((n) => [n.id, n.title])),
    [nodes]
  );

  const args = pending.args || {};

  // Keyboard shortcut: Cmd/Ctrl + Enter approves immediately when reject box is closed
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && !rejectOpen && !submitting) {
        const tag = (e.target as HTMLElement | null)?.tagName;
        if (tag === "TEXTAREA" || tag === "INPUT") return;
        e.preventDefault();
        setSubmitting(true);
        void onRespond(true, "", false).finally(() => setSubmitting(false));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onRespond, rejectOpen, submitting]);

  const handleAction = async (approved: boolean, approveAll = false) => {
    if (submitting) return;
    setSubmitting(true);
    try {
      await onRespond(approved, approved ? "" : rejectReason.trim(), approveAll);
    } finally {
      setSubmitting(false);
    }
  };

  // Compute human-friendly header summary per tool
  const headerInfo = useMemo(() => {
    if (pending.name === "attach_artifact") {
      const attType = String(args.type ?? "artifact");
      const targetId = String(args.node_id ?? "");
      const targetName = nodeTitleById.get(targetId) || targetId;
      const typeLabel =
        attType === "html"
          ? locale === "zh"
            ? "HTML 原型"
            : "HTML mockup"
          : attType === "image"
            ? locale === "zh"
              ? "图片/图表"
              : "Image"
            : attType === "code_ref"
              ? locale === "zh"
                ? "源码引用"
                : "Code ref"
              : attType === "repo"
                ? locale === "zh"
                  ? "开源仓库"
                  : "Repository"
                : locale === "zh"
                  ? "产物"
                  : "Artifact";
      return {
        title: locale === "zh" ? `挂载 ${typeLabel}` : `Attach ${typeLabel}`,
        subtitle: targetName ? `→ ${targetName}` : "",
      };
    }

    if (pending.name === "mutate_graph") {
      const upserts = Array.isArray(args.upsert_nodes) ? args.upsert_nodes : [];
      const edges = Array.isArray(args.link_edges) ? args.link_edges : [];
      const archives = Array.isArray(args.archive_node_ids) ? args.archive_node_ids : [];
      let adds = 0;
      let updates = 0;
      for (const n of upserts) {
        const nid = typeof (n as Record<string, unknown>)?.node_id === "string"
          ? String((n as Record<string, unknown>).node_id)
          : "";
        if (nid && nodeTitleById.has(nid)) updates += 1;
        else adds += 1;
      }
      const parts: string[] = [];
      if (adds > 0) parts.push(locale === "zh" ? `+${adds} 节点` : `+${adds} nodes`);
      if (updates > 0) parts.push(locale === "zh" ? `~${updates} 更新` : `~${updates} updated`);
      if (edges.length > 0) parts.push(locale === "zh" ? `+${edges.length} 连线` : `+${edges.length} edges`);
      if (archives.length > 0) parts.push(locale === "zh" ? `-${archives.length} 删除` : `-${archives.length} removed`);
      return {
        title: locale === "zh" ? "更新画布图谱" : "Update canvas graph",
        subtitle: parts.join(" · "),
      };
    }

    if (pending.name === "upsert_node") {
      const nid = typeof args.node_id === "string" ? args.node_id : "";
      const isUpdate = Boolean(nid && nodeTitleById.has(nid));
      return {
        title: isUpdate
          ? locale === "zh"
            ? "更新节点"
            : "Update node"
          : locale === "zh"
            ? "新建节点"
            : "Create node",
        subtitle: String(args.title ?? ""),
      };
    }

    if (pending.name === "link_nodes") {
      const edges = Array.isArray(args.edges) ? args.edges : [];
      return {
        title: locale === "zh" ? "建立节点连线" : "Link nodes",
        subtitle: locale === "zh" ? `${edges.length} 条关系` : `${edges.length} edges`,
      };
    }

    if (pending.name === "create_canvas") {
      return {
        title: locale === "zh" ? "新建子画布" : "Create sub-canvas",
        subtitle: String(args.title ?? ""),
      };
    }

    if (pending.name === "pack_canvas") {
      return {
        title: locale === "zh" ? "打包为胶囊" : "Pack into Capsule",
        subtitle: String(args.canvas_id ?? ""),
      };
    }

    if (pending.name === "import_capsule") {
      return {
        title: locale === "zh" ? "导入胶囊" : "Import Capsule",
        subtitle: String(args.capsule_id ?? ""),
      };
    }

    if (pending.name === "compact_subcanvas") {
      const nCount = Array.isArray(args.node_ids) ? args.node_ids.length : 0;
      const subTitle = typeof args.subcanvas_title === "string" ? args.subcanvas_title : "";
      return {
        title: locale === "zh" ? "分层折叠为子画布胶囊" : "Compact into sub-canvas Capsule",
        subtitle: subTitle
          ? `${subTitle} (${nCount}${locale === "zh" ? " 个节点" : " nodes"})`
          : `${nCount}${locale === "zh" ? " 个节点" : " nodes"}`,
      };
    }

    if (pending.name === "delete_canvas") {
      const cid = String(args.canvas_id ?? "");
      const target = canvases.find((c) => c.id === cid);
      return {
        title: locale === "zh" ? "删除画布" : "Delete canvas",
        subtitle: target ? target.title : cid,
      };
    }

    return {
      title: locale === "zh" ? `确认执行 ${pending.name}` : `Approve ${pending.name}`,
      subtitle: "",
    };
  }, [pending.name, args, nodeTitleById, canvases, locale]);

  const renderStructuredBody = () => {
    if (showJson) {
      return (
        <pre className="m-0 max-h-[210px] overflow-auto rounded-sm border border-border-subtle bg-surface p-2.5 font-mono text-xs leading-relaxed text-ink-primary">
          {JSON.stringify(args, null, 2)}
        </pre>
      );
    }

    // 1. attach_artifact structured preview (with live sandboxed HTML / SVG preview!)
    if (pending.name === "attach_artifact") {
      const attType = String(args.type ?? "doc");
      const title = String(args.title ?? "");
      const filename = String(args.filename ?? args.uri ?? "");
      const contentText = typeof args.content_text === "string" ? args.content_text : "";
      const uri = typeof args.uri === "string" ? args.uri : "";
      const isHtmlPreview = attType === "html" && contentText.trim().length > 0;
      const isSvgPreview =
        attType === "image" && contentText.trim().toLowerCase().includes("<svg");
      const hasLivePreview = isHtmlPreview || isSvgPreview;

      const svgDataUrl = isSvgPreview
        ? `data:image/svg+xml;charset=utf-8,${encodeURIComponent(contentText)}`
        : "";

      return (
        <div className="space-y-2">
          <div className="flex items-center justify-between gap-2 rounded-sm border border-border-subtle bg-surface px-2.5 py-2">
            <div className="flex min-w-0 items-center gap-2">
              {attType === "html" ? (
                <Globe size={14} className="shrink-0 text-accent-link" aria-hidden="true" />
              ) : attType === "code_ref" ? (
                <Code2 size={14} className="shrink-0 text-module-ink" aria-hidden="true" />
              ) : (
                <FileCode2 size={14} className="shrink-0 text-artifact-ink" aria-hidden="true" />
              )}
              <div className="min-w-0">
                <div className="truncate text-[13px] font-medium text-ink-primary">{title}</div>
                {filename && (
                  <div className="truncate font-mono text-xs text-ink-muted">
                    {filename}
                    {contentText ? ` · ${formatByteSize(contentText)}` : ""}
                  </div>
                )}
              </div>
            </div>
            {hasLivePreview && (
              <button
                type="button"
                onClick={() => setLightboxOpen(true)}
                title={locale === "zh" ? "放大预览" : "Expand preview"}
                className="shrink-0 rounded-sm p-1.5 text-ink-muted hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
              >
                <Maximize2 size={14} aria-hidden="true" />
              </button>
            )}
          </div>

          {hasLivePreview && (
            <div className="space-y-2">
              <SegmentedControl
                ariaLabel="Artifact preview mode"
                size="xs"
                value={artifactTab}
                onChange={setArtifactTab}
                options={[
                  { value: "preview", label: locale === "zh" ? "实时预览" : "Preview" },
                  { value: "source", label: locale === "zh" ? "源码" : "Source" },
                ]}
              />
              {artifactTab === "preview" ? (
                isHtmlPreview ? (
                  <iframe
                    srcDoc={injectStrictPreviewCsp(contentText)}
                    title={title || "HTML preview"}
                    sandbox="allow-scripts"
                    className="h-44 w-full rounded-sm border border-border-subtle bg-surface"
                  />
                ) : (
                  <div className="overflow-hidden rounded-sm border border-border-subtle bg-surface p-2">
                    <img
                      src={svgDataUrl}
                      alt={title}
                      className="max-h-44 w-full object-contain"
                    />
                  </div>
                )
              ) : (
                <pre className="m-0 max-h-40 overflow-auto rounded-sm border border-border-subtle bg-surface p-2.5 font-mono text-xs leading-relaxed text-ink-secondary">
                  {contentText.slice(0, 4000)}
                  {contentText.length > 4000 ? "\n… (已截断)" : ""}
                </pre>
              )}
            </div>
          )}

          {!hasLivePreview && uri && (
            <div className="flex items-center gap-1.5 rounded-sm border border-border-subtle bg-surface px-2.5 py-1.5 font-mono text-xs text-ink-secondary">
              <ExternalLink size={12} className="shrink-0 text-ink-muted" aria-hidden="true" />
              <span className="truncate">
                {uri}
                {args.line_start && args.line_end
                  ? `:${String(args.line_start)}-${String(args.line_end)}`
                  : ""}
              </span>
            </div>
          )}

          {!hasLivePreview && typeof args.excerpt === "string" && args.excerpt.trim() && (
            <pre className="m-0 max-h-28 overflow-auto rounded-sm border border-border-subtle bg-surface p-2 font-mono text-xs text-ink-secondary">
              {args.excerpt}
            </pre>
          )}

          {hasLivePreview && (
            <Dialog
              open={lightboxOpen}
              onClose={() => setLightboxOpen(false)}
              title={title || filename}
              size="lg"
            >
              {isHtmlPreview ? (
                <iframe
                  srcDoc={injectStrictPreviewCsp(contentText)}
                  title={title || "HTML preview"}
                  sandbox="allow-scripts"
                  className="h-[70vh] w-full rounded-sm border border-border-subtle bg-surface"
                />
              ) : (
                <img
                  src={svgDataUrl}
                  alt={title}
                  className="max-h-[75vh] w-full rounded-sm border border-border-subtle bg-surface object-contain"
                />
              )}
            </Dialog>
          )}
        </div>
      );
    }

    // 2. mutate_graph structured diff list
    if (pending.name === "mutate_graph") {
      const rawNodes = Array.isArray(args.upsert_nodes)
        ? (args.upsert_nodes as Array<Record<string, unknown>>)
        : [];
      const rawEdges = Array.isArray(args.link_edges)
        ? (args.link_edges as Array<Record<string, unknown>>)
        : [];
      const archiveIds = Array.isArray(args.archive_node_ids)
        ? args.archive_node_ids.map(String)
        : [];

      const tempTitleById = new Map<string, string>();
      for (const n of rawNodes) {
        const title = String(n.title ?? "");
        if (typeof n.temp_id === "string" && n.temp_id.trim()) {
          tempTitleById.set(n.temp_id.trim(), title);
          tempTitleById.set(n.temp_id.trim().replace(/^\$/, ""), title);
        }
        if (typeof n.node_id === "string" && n.node_id.trim()) {
          tempTitleById.set(n.node_id.trim(), title);
        }
      }

      return (
        <div className="space-y-2.5">
          {rawNodes.length > 0 && (
            <div className="space-y-1">
              {rawNodes.map((n, idx) => {
                const nid = typeof n.node_id === "string" ? n.node_id : "";
                const isUpdate = Boolean(nid && nodeTitleById.has(nid));
                const ov = activeNodeOverrides[idx];
                const isExcluded = Boolean(ov?.excluded);
                const kind = (ov?.kind ?? (typeof n.kind === "string" ? n.kind : "module")) as NodeKind;
                const title = ov?.title ?? String(n.title ?? "");
                const content = ov?.content ?? (typeof n.content === "string" ? n.content : "");
                const isOpen = expandedRow === idx;
                const isEditing = editingRow === idx;
                const isModified = Boolean(
                  ov &&
                    (ov.excluded ||
                      ov.title !== undefined ||
                      ov.kind !== undefined ||
                      ov.content !== undefined)
                );
                return (
                  <div
                    key={idx}
                    onMouseEnter={() => {
                      if (isUpdate) setHoveredNodeId(nid);
                    }}
                    onMouseLeave={() => setHoveredNodeId(null)}
                    className={cn(
                      "rounded-sm border bg-surface px-2.5 py-1.5 transition-colors",
                      isExcluded
                        ? "border-dashed border-border-subtle opacity-55"
                        : isModified
                          ? "border-accent-link/70"
                          : "border-border-subtle"
                    )}
                  >
                    <div className="flex items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={!isExcluded}
                        aria-label={
                          locale === "zh"
                            ? `包含提案节点 ${title || idx + 1}`
                            : `Include proposed node ${title || idx + 1}`
                        }
                        onChange={(e) =>
                          updateNodeOverride(idx, { excluded: !e.target.checked })
                        }
                        className="h-3.5 w-3.5 shrink-0 cursor-pointer accent-accent-link"
                      />
                      <button
                        type="button"
                        onClick={() => setExpandedRow(isOpen ? null : idx)}
                        className="flex min-w-0 flex-1 items-center gap-2 text-left cursor-pointer"
                      >
                        <span
                          className={cn(
                            "inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-sm font-mono text-xs font-bold",
                            isUpdate
                              ? "bg-evidence-bg text-accent-link"
                              : "bg-artifact-bg text-artifact-ink"
                          )}
                        >
                          {isUpdate ? "~" : "+"}
                        </span>
                        <Badge tone={kind} className="shrink-0">
                          {t.nodeKinds[kind] || kind}
                        </Badge>
                        <span
                          className={cn(
                            "min-w-0 flex-1 truncate text-[13px] font-medium text-ink-primary",
                            isExcluded && "line-through text-ink-muted"
                          )}
                        >
                          {title}
                        </span>
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditingRow(isEditing ? null : idx)}
                        aria-label={
                          locale === "zh"
                            ? `微调提案节点 ${title || idx + 1}`
                            : `Edit proposed node ${title || idx + 1}`
                        }
                        title={locale === "zh" ? "就地微调参数（画布幽灵预览同步更新）" : "Edit in place (live canvas ghost preview)"}
                        className={cn(
                          "shrink-0 rounded-sm p-1 transition-colors cursor-pointer",
                          isEditing
                            ? "bg-surface-active text-accent-link"
                            : "text-ink-muted hover:bg-surface-muted hover:text-ink-primary"
                        )}
                      >
                        <Pencil size={12} aria-hidden="true" />
                      </button>
                    </div>
                    {isEditing && !isExcluded && (
                      <div className="mt-2 space-y-1.5 border-t border-border-subtle pt-2">
                        <div className="flex items-center gap-1.5">
                          <Input
                            fieldSize="sm"
                            aria-label={locale === "zh" ? "提案节点标题" : "Proposed node title"}
                            value={title}
                            onChange={(e) => updateNodeOverride(idx, { title: e.target.value })}
                            className="flex-1"
                          />
                          <SelectMenu
                            ariaLabel={locale === "zh" ? "提案节点类型" : "Proposed node kind"}
                            size="sm"
                            value={kind}
                            onSelect={(next) =>
                              updateNodeOverride(idx, { kind: next as NodeKind })
                            }
                            options={(
                              [
                                "module",
                                "decision",
                                "evidence",
                                "artifact",
                                "claim",
                                "question",
                                "reference",
                              ] as NodeKind[]
                            ).map((k) => ({ value: k, label: t.nodeKinds[k] }))}
                          />
                        </div>
                        <Textarea
                          rows={2}
                          aria-label={locale === "zh" ? "提案节点内容" : "Proposed node content"}
                          value={content}
                          onChange={(e) => updateNodeOverride(idx, { content: e.target.value })}
                          placeholder={locale === "zh" ? "节点摘要或说明…" : "Node summary…"}
                        />
                      </div>
                    )}
                    {!isEditing && isOpen && content && (
                      <p className="m-0 mt-1.5 border-t border-border-subtle pt-1.5 text-xs leading-relaxed text-ink-secondary">
                        {content}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {archiveIds.length > 0 && (
            <div className="space-y-1">
              {archiveIds.map((aid) => (
                <div
                  key={aid}
                  className="flex items-center gap-2 rounded-sm border border-danger-border/60 bg-danger-bg/60 px-2.5 py-1.5 text-xs text-danger-ink"
                >
                  <Trash2 size={12} className="shrink-0" aria-hidden="true" />
                  <span className="truncate font-medium">
                    {locale === "zh" ? "删除节点：" : "Remove: "}
                    {nodeTitleById.get(aid) || aid}
                  </span>
                </div>
              ))}
            </div>
          )}

          {rawEdges.length > 0 && (
            <div className="space-y-1 border-t border-border-subtle pt-2">
              {rawEdges.map((e, idx) => {
                const rel = String(e.relation ?? "cites") as keyof typeof t.edgeRelations;
                return (
                  <div
                    key={idx}
                    className="flex items-center gap-1.5 text-xs text-ink-secondary"
                  >
                    <span className="max-w-[120px] truncate font-medium text-ink-primary">
                      {resolveDisplayName(e.src, nodeTitleById, tempTitleById)}
                    </span>
                    <ArrowRight size={12} className="shrink-0 text-ink-faint" aria-hidden="true" />
                    <span className="max-w-[120px] truncate font-medium text-ink-primary">
                      {resolveDisplayName(e.dst, nodeTitleById, tempTitleById)}
                    </span>
                    <Badge tone="neutral" className="ml-auto shrink-0">
                      {t.edgeRelations[rel] || rel}
                    </Badge>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      );
    }

    // 3. upsert_node (supports Edit-in-Place with live canvas ghost preview)
    if (pending.name === "upsert_node") {
      const ov = activeNodeOverrides[0];
      const kind = (ov?.kind ?? (typeof args.kind === "string" ? args.kind : "module")) as NodeKind;
      const title = ov?.title ?? String(args.title ?? "");
      const content = ov?.content ?? (typeof args.content === "string" ? args.content : "");
      const isEditing = editingRow === 0;
      return (
        <div className="space-y-1.5 rounded-sm border border-border-subtle bg-surface p-2.5">
          <div className="flex items-center gap-2">
            <Badge tone={kind}>{t.nodeKinds[kind] || kind}</Badge>
            <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-ink-primary">
              {title}
            </span>
            <button
              type="button"
              onClick={() => setEditingRow(isEditing ? null : 0)}
              aria-label={locale === "zh" ? "微调提案节点" : "Edit proposed node"}
              className={cn(
                "shrink-0 rounded-sm p-1 transition-colors cursor-pointer",
                isEditing
                  ? "bg-surface-active text-accent-link"
                  : "text-ink-muted hover:bg-surface-muted hover:text-ink-primary"
              )}
            >
              <Pencil size={12} aria-hidden="true" />
            </button>
          </div>
          {isEditing ? (
            <div className="space-y-1.5 border-t border-border-subtle pt-2">
              <Input
                fieldSize="sm"
                aria-label={locale === "zh" ? "提案节点标题" : "Proposed node title"}
                value={title}
                onChange={(e) => updateNodeOverride(0, { title: e.target.value })}
              />
              <Textarea
                rows={2}
                aria-label={locale === "zh" ? "提案节点内容" : "Proposed node content"}
                value={content}
                onChange={(e) => updateNodeOverride(0, { content: e.target.value })}
              />
            </div>
          ) : (
            content.trim() && (
              <p className="m-0 line-clamp-4 text-xs leading-relaxed text-ink-secondary">
                {content}
              </p>
            )
          )}
        </div>
      );
    }

    // 3b. compact_subcanvas preview
    if (pending.name === "compact_subcanvas") {
      const ids = Array.isArray(args.node_ids) ? args.node_ids.map(String) : [];
      return (
        <div className="space-y-2 rounded-sm border border-capsule-border bg-capsule-bg/35 p-2.5 text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="font-semibold text-ink-primary">
              {String(args.subcanvas_title || (locale === "zh" ? "新建子画布胶囊" : "New sub-canvas Capsule"))}
            </span>
            <Badge tone="capsule">
              {ids.length} {locale === "zh" ? "个节点" : "nodes"}
            </Badge>
          </div>
          {typeof args.purpose === "string" && args.purpose.trim() && (
            <p className="m-0 text-ink-secondary">{args.purpose}</p>
          )}
          {ids.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {ids.map((id) => (
                <span
                  key={id}
                  className="rounded-sm border border-border-default bg-surface px-2 py-0.5 text-xs text-ink-primary"
                >
                  {nodeTitleById.get(id) || id}
                </span>
              ))}
            </div>
          )}
        </div>
      );
    }

    if (pending.name === "delete_canvas") {
      const cid = String(args.canvas_id ?? "");
      const target = canvases.find((c) => c.id === cid);
      return (
        <div className="space-y-1.5 rounded-sm border border-danger-border/70 bg-danger-bg/50 p-2.5 text-xs text-danger-ink">
          <div className="flex items-center gap-2 font-semibold">
            <Trash2 size={13} className="shrink-0" aria-hidden="true" />
            <span>{target ? target.title : cid}</span>
          </div>
          <p className="m-0 text-ink-secondary">
            {locale === "zh"
              ? "将从工作区删除该画布及其未被引用的内部节点与快照。"
              : "Deletes this canvas and its unreferenced nodes/snapshots from the workspace."}
          </p>
        </div>
      );
    }

    // 4. Generic readable key-value summary for create_canvas / pack_canvas / link_nodes / others
    const entries = Object.entries(args).filter(([, v]) => v !== undefined && v !== null && v !== "");
    return (
      <div className="space-y-1.5 rounded-sm border border-border-subtle bg-surface p-2.5 text-xs">
        {entries.map(([k, v]) => (
          <div key={k} className="flex items-start gap-2">
            <span className="shrink-0 font-mono text-ink-muted">{k}</span>
            <span className="min-w-0 flex-1 break-words text-ink-primary">
              {typeof v === "string"
                ? v.slice(0, 200)
                : JSON.stringify(v).slice(0, 200)}
            </span>
          </div>
        ))}
      </div>
    );
  };

  return (
    <div
      role="region"
      aria-label={locale === "zh" ? "写入审批确认" : "Write approval review"}
      className="shrink-0 border-t border-warning-border bg-warning-bg-soft"
    >
      {/* Fixed Header */}
      <div className="flex items-center justify-between gap-2 border-b border-warning-border/60 px-4 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <ShieldAlert size={15} className="shrink-0 text-warning-ink" aria-hidden="true" />
          <div className="min-w-0">
            <div className="truncate text-[13.5px] font-semibold text-ink-primary">
              {headerInfo.title}
            </div>
            {headerInfo.subtitle && (
              <div className="truncate text-xs text-ink-muted">{headerInfo.subtitle}</div>
            )}
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {editedCount > 0 && (
            <button
              type="button"
              onClick={resetAllEdits}
              title={locale === "zh" ? "重置人工微调" : "Reset edits"}
              className="inline-flex items-center gap-1 rounded-sm border border-accent-link/40 bg-surface-active px-1.5 py-0.5 text-[11px] font-medium text-accent-link hover:brightness-95 cursor-pointer"
            >
              <RotateCcw size={11} aria-hidden="true" />
              <span>{locale === "zh" ? `已微调 ${editedCount}` : `${editedCount} edited`}</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => setExpandedReview(true)}
            title={locale === "zh" ? "在宽窗口中展开审阅" : "Expand review dialog"}
            aria-label={locale === "zh" ? "展开审阅" : "Expand review"}
            className="inline-flex items-center gap-1 rounded-sm border border-transparent px-1.5 py-0.5 text-xs text-ink-muted transition-colors hover:border-border-subtle hover:bg-surface hover:text-ink-primary cursor-pointer"
          >
            <Maximize2 size={12} aria-hidden="true" />
            <span>{locale === "zh" ? "展开" : "Expand"}</span>
          </button>
          <button
            type="button"
            onClick={() => setShowJson((v) => !v)}
            className={cn(
              "shrink-0 rounded-sm border px-2 py-0.5 font-mono text-xs transition-colors cursor-pointer",
              showJson
                ? "border-border-strong bg-surface text-ink-primary"
                : "border-transparent text-ink-muted hover:border-border-subtle hover:bg-surface hover:text-ink-primary"
            )}
          >
            JSON
          </button>
        </div>
      </div>

      {/* Bounded Scrollable Preview Area */}
      <div className="max-h-[min(36dvh,230px)] overflow-y-auto px-4 py-2.5">{renderStructuredBody()}</div>

      {/* Optional inline reject reason box */}
      {rejectOpen && (
        <div className="flex items-center gap-1.5 border-t border-warning-border/50 bg-surface px-4 py-2">
          <Input
            autoFocus
            fieldSize="sm"
            value={rejectReason}
            onChange={(e) => setRejectReason(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !isImeComposing(e) && !submitting) {
                e.preventDefault();
                void handleAction(false);
              }
            }}
            placeholder={locale === "zh" ? "可选：告诉 Agent 怎么调整..." : "Optional feedback for Agent..."}
            className="flex-1"
          />
          <Button
            variant="danger"
            size="sm"
            disabled={submitting}
            onClick={() => void handleAction(false)}
          >
            {locale === "zh" ? "确认拒绝" : "Reject"}
          </Button>
          <button
            type="button"
            onClick={() => setRejectOpen(false)}
            aria-label="Cancel reject"
            className="rounded-sm p-1 text-ink-muted hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
          >
            <X size={14} aria-hidden="true" />
          </button>
        </div>
      )}

      {/* Fixed Action Bar — ALWAYS visible */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-warning-border/60 bg-surface px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-1.5">
          {editedCount > 0 ? (
            <>
              <Button
                variant="primary"
                size="sm"
                disabled={submitting}
                onClick={() => void handleReviseWithEdits()}
                title={
                  locale === "zh"
                    ? "将您的修改说明发回给 Agent 重新生成该写入提案"
                    : "Send your edits to the Agent to re-propose this mutation"
                }
              >
                <Pencil size={12} aria-hidden="true" />
                {locale === "zh" ? "按修改让 Agent 重提" : "Revise with Edits"}
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={submitting}
                onClick={() => void handleAction(true, false)}
              >
                <Check size={13} aria-hidden="true" />
                {locale === "zh" ? "按原案批准" : "Approve Original"}
              </Button>
            </>
          ) : (
            <>
              <Button
                variant="primary"
                size="sm"
                disabled={submitting}
                onClick={() => void handleAction(true, false)}
              >
                <Check size={13} aria-hidden="true" />
                {locale === "zh" ? "批准" : "Approve"}
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={submitting}
                onClick={() => void handleAction(true, true)}
                title={locale === "zh" ? "仅对本次运行剩余写入生效" : "Auto-approve remaining writes in this run"}
              >
                <CheckCheck size={13} aria-hidden="true" />
                {locale === "zh" ? "本轮全部批准" : "Approve all"}
              </Button>
            </>
          )}
        </div>
        <Button
          variant="ghost"
          size="sm"
          disabled={submitting}
          onClick={() => (rejectOpen ? void handleAction(false) : setRejectOpen(true))}
        >
          {locale === "zh" ? "拒绝" : "Reject"}
        </Button>
      </div>

      <Dialog
        open={expandedReview}
        onClose={() => setExpandedReview(false)}
        title={headerInfo.title}
        description={headerInfo.subtitle}
        size="lg"
        footer={
          <>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setShowJson((v) => !v)}
            >
              {showJson
                ? locale === "zh"
                  ? "结构化视图"
                  : "Structured View"
                : "JSON"}
            </Button>
            <Button
              variant="danger"
              size="sm"
              disabled={submitting}
              onClick={() => {
                setExpandedReview(false);
                setRejectOpen(true);
              }}
            >
              {locale === "zh" ? "拒绝" : "Reject"}
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={submitting}
              onClick={() => {
                setExpandedReview(false);
                void handleAction(true, false);
              }}
            >
              <Check size={13} aria-hidden="true" />
              {locale === "zh" ? "批准" : "Approve"}
            </Button>
          </>
        }
      >
        <div className="p-5">{renderStructuredBody()}</div>
      </Dialog>
    </div>
  );
}
