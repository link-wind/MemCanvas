import {
  AlertTriangle,
  ChevronRight,
  Code2,
  Copy,
  ExternalLink,
  GitBranch,
  Globe,
  Image as ImageIcon,
  Layers,
  Maximize2,
  Paperclip,
  Plus,
  RefreshCw,
  Trash2,
  Upload,
  Zap,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import type {
  AttachmentModel,
  CodePreviewResponse,
  EdgeRelation,
  NodeKind,
  NodeProgress,
} from "../../api/types";
import { Badge, type BadgeTone, Button, cn, Dialog, EmptyState, Input, Select } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

const EDITABLE_KINDS: NodeKind[] = ["module", "artifact", "reference", "decision", "evidence"];
const PROGRESS_OPTIONS: Array<{ value: "" | NodeProgress; labelZh: string; labelEn: string }> = [
  { value: "", labelZh: "未设置状态", labelEn: "No status" },
  { value: "planned", labelZh: "规划中", labelEn: "Planned" },
  { value: "building", labelZh: "施工中", labelEn: "Building" },
  { value: "verified", labelZh: "已验证", labelEn: "Verified" },
  { value: "blocked", labelZh: "阻塞/待定", labelEn: "Blocked" },
];

const EDGE_TONE: Record<EdgeRelation, BadgeTone> = {
  contradicts: "danger",
  qualifies: "warning",
  supersedes: "warning",
  supports: "success",
  implements: "artifact",
  references: "reference",
  depends_on: "capsule",
  cites: "neutral",
};

const KIND_ACTIVE_CLASS: Record<NodeKind, string> = {
  module: "bg-module-bg text-module-ink font-semibold",
  artifact: "bg-artifact-bg text-artifact-ink font-semibold",
  reference: "bg-reference-bg text-reference-ink font-semibold",
  decision: "bg-decision-bg text-decision-ink font-semibold",
  evidence: "bg-evidence-bg text-evidence-ink font-semibold",
  claim: "bg-claim-bg text-claim-ink font-semibold",
  question: "bg-question-bg text-question-ink font-semibold",
  capsule: "bg-capsule-bg text-capsule-ink font-semibold",
};

export function NodeInspectorTab() {
  const locale = useWorkspaceStore((s) => s.locale);
  const client = useWorkspaceStore((s) => s.client);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const detail = useCanvasStore((s) => s.detail);
  const lintResult = useCanvasStore((s) => s.lintResult);
  const selectedNodeId = useCanvasStore((s) => s.selectedNodeId);
  const setSelectedNodeId = useCanvasStore((s) => s.setSelectedNodeId);
  const upsertNode = useCanvasStore((s) => s.upsertNode);
  const attachNodeArtifact = useCanvasStore((s) => s.attachNodeArtifact);
  const detachNodeArtifact = useCanvasStore((s) => s.detachNodeArtifact);
  const expandCapsule = useCanvasStore((s) => s.expandCapsule);
  const runTraceImpact = useCanvasStore((s) => s.runTraceImpact);
  const startLinkMode = useCanvasStore((s) => s.startLinkMode);

  const compileQuery = useInspectorStore((s) => s.compileQuery);
  const resolveSourceRef = useInspectorStore((s) => s.resolveSourceRef);
  const uploadWorkspaceArtifact = useInspectorStore((s) => s.uploadWorkspaceArtifact);
  const openQuickAddNodeModal = useModalStore((s) => s.openQuickAddNodeModal);

  const t = TRANSLATIONS[locale];

  const selectedNode = useMemo(
    () => detail?.nodes.find((n) => n.id === selectedNodeId) ?? null,
    [detail, selectedNodeId]
  );

  const selectedCapsule = useMemo(() => {
    if (!detail || !selectedNode || selectedNode.kind !== "capsule") return null;
    const capId =
      typeof selectedNode.metadata.capsule_id === "string"
        ? selectedNode.metadata.capsule_id
        : null;
    return capId ? detail.imported_capsules[capId] ?? null : null;
  }, [detail, selectedNode]);

  const connectedEdges = useMemo(() => {
    if (!detail || !selectedNode) return [];
    return detail.edges.filter((e) => {
      const srcId = e.src_ref.split(":")[1];
      const dstId = e.dst_ref.split(":")[1];
      return srcId === selectedNode.id || dstId === selectedNode.id;
    });
  }, [detail, selectedNode]);

  const [editKind, setEditKind] = useState<NodeKind>("module");
  const [editProgress, setEditProgress] = useState<"" | NodeProgress>("");
  const [editTitle, setEditTitle] = useState("");
  const [editContent, setEditContent] = useState("");
  const [editSourceRef, setEditSourceRef] = useState("");
  const [saving, setSaving] = useState(false);

  // Attachment preview & mount form state
  const [codePreviews, setCodePreviews] = useState<Record<string, CodePreviewResponse>>({});
  const [loadingCodeId, setLoadingCodeId] = useState<string | null>(null);
  const [lightboxAtt, setLightboxAtt] = useState<AttachmentModel | null>(null);
  const [attachMode, setAttachMode] = useState<"file" | "code" | "repo">("file");
  const [newAttTitle, setNewAttTitle] = useState("");
  const [newAttUri, setNewAttUri] = useState("");
  const [newLineStart, setNewLineStart] = useState("");
  const [newLineEnd, setNewLineEnd] = useState("");
  const [mounting, setMounting] = useState(false);

  useEffect(() => {
    if (selectedNode) {
      setEditKind(selectedNode.kind);
      setEditProgress(selectedNode.progress ?? "");
      setEditTitle(selectedNode.title);
      setEditContent(selectedNode.content);
      setEditSourceRef(selectedNode.source_ref ?? "");
      setCodePreviews({});
    }
  }, [selectedNode]);

  const isDirty = useMemo(() => {
    if (!selectedNode) return false;
    return (
      editKind !== selectedNode.kind ||
      editProgress !== (selectedNode.progress ?? "") ||
      editTitle !== selectedNode.title ||
      editContent !== selectedNode.content ||
      editSourceRef !== (selectedNode.source_ref ?? "")
    );
  }, [selectedNode, editKind, editProgress, editTitle, editContent, editSourceRef]);

  if (!detail) return null;

  if (!selectedNode) {
    return (
      <div className="flex flex-1 flex-col justify-center">
        <EmptyState
          icon={<Layers size={16} aria-hidden="true" />}
          title={t.selectedNode}
          description={t.emptySelectNote}
          action={
            <Button variant="primary" size="sm" onClick={openQuickAddNodeModal}>
              <Plus size={14} aria-hidden="true" />
              {t.newNode}
            </Button>
          }
        />
      </div>
    );
  }

  const attachments = selectedNode.attachments ?? [];
  const staleFindings = (lintResult?.findings ?? []).filter(
    (f) => f.node_id === selectedNode.id && (f.code === "STALE_CODE_REF" || f.code === "MISSING_CODE_REF")
  );
  const editableKinds = EDITABLE_KINDS.includes(selectedNode.kind)
    ? EDITABLE_KINDS
    : ([...EDITABLE_KINDS, selectedNode.kind] as NodeKind[]);

  const handleSave = async () => {
    if (!editTitle.trim()) return;
    setSaving(true);
    const updated = await upsertNode({
      node_id: selectedNode.id,
      kind: editKind,
      progress: editProgress || null,
      title: editTitle.trim(),
      content: editContent,
      source_ref: editSourceRef.trim() || null,
    });
    setSaving(false);
    if (updated) {
      pushToast(t.saveRevision(detail.canvas.working_rev), "success");
    }
  };

  const handleDiscard = () => {
    setEditKind(selectedNode.kind);
    setEditProgress(selectedNode.progress ?? "");
    setEditTitle(selectedNode.title);
    setEditContent(selectedNode.content);
    setEditSourceRef(selectedNode.source_ref ?? "");
  };

  const handleCopyRef = async () => {
    const ref = `${detail.canvas.id}@HEAD:${selectedNode.id}`;
    try {
      await navigator.clipboard.writeText(ref);
      pushToast(ref, "info");
    } catch {
      pushToast(ref, "info");
    }
  };

  const handlePreviewCode = async (att: AttachmentModel) => {
    if (!client) return;
    setLoadingCodeId(att.id);
    try {
      const res = await client.previewCodeAttachment({
        uri: att.uri,
        line_start: att.line_start,
        line_end: att.line_end,
        expected_sha256: att.sha256,
      });
      setCodePreviews((prev) => ({ ...prev, [att.id]: res }));
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    } finally {
      setLoadingCodeId(null);
    }
  };

  const handleRefreshCodeFingerprint = async (att: AttachmentModel, preview: CodePreviewResponse) => {
    if (!preview.sha256) return;
    const saved = await attachNodeArtifact(selectedNode.id, {
      ...att,
      sha256: preview.sha256,
      excerpt: preview.content.split("\n").slice(0, 8).join("\n").slice(0, 480),
    });
    if (saved) {
      setCodePreviews((prev) => ({
        ...prev,
        [att.id]: { ...preview, drift_status: "ok" },
      }));
      pushToast(locale === "zh" ? "已同步最新源码指纹" : "Synced code fingerprint", "success");
    }
  };

  const handleMountManualAttachment = async () => {
    if (!newAttUri.trim()) return;
    setMounting(true);
    const derivedTitle =
      newAttTitle.trim() || newAttUri.trim().split("/").filter(Boolean).pop() || newAttUri.trim();
    const attached = await attachNodeArtifact(selectedNode.id, {
      type: attachMode === "code" ? "code_ref" : newAttUri.includes("github.com") ? "repo" : "url",
      title: derivedTitle,
      uri: newAttUri.trim(),
      line_start: attachMode === "code" && newLineStart ? Number(newLineStart) : null,
      line_end: attachMode === "code" && newLineEnd ? Number(newLineEnd) : null,
    });
    setMounting(false);
    if (attached) {
      setNewAttTitle("");
      setNewAttUri("");
      setNewLineStart("");
      setNewLineEnd("");
      pushToast(locale === "zh" ? `已挂载 ${attached.title}` : `Mounted ${attached.title}`, "success");
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex-1 overflow-y-auto divide-y divide-border-subtle">
        {/* Inline node editor */}
        <section className="space-y-3 px-4 py-4">
          <div className="space-y-2">
            {selectedNode.kind === "capsule" ? (
              <Badge tone="capsule">{t.nodeKinds.capsule}</Badge>
            ) : (
              <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Node kind">
                {editableKinds.map((kind) => {
                  const active = editKind === kind;
                  return (
                    <button
                      key={kind}
                      type="button"
                      onClick={() => setEditKind(kind)}
                      className={cn(
                        "rounded-sm px-2 py-0.5 text-[11px] font-medium transition-colors cursor-pointer",
                        active
                          ? KIND_ACTIVE_CLASS[kind]
                          : "bg-transparent text-ink-muted hover:bg-surface-muted hover:text-ink-primary"
                      )}
                    >
                      {t.nodeKinds[kind]}
                    </button>
                  );
                })}
              </div>
            )}

            {selectedNode.kind !== "capsule" && (
              <div className="flex items-center gap-2">
                <label
                  htmlFor="node-insp-progress"
                  className="shrink-0 text-[11px] font-medium text-ink-muted"
                >
                  {locale === "zh" ? "构造进度" : "Progress"}
                </label>
                <Select
                  id="node-insp-progress"
                  aria-label="Node progress"
                  value={editProgress}
                  onChange={(e) => setEditProgress(e.target.value as "" | NodeProgress)}
                  className="h-6 w-32 py-0 text-[11px]"
                >
                  {PROGRESS_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {locale === "zh" ? opt.labelZh : opt.labelEn}
                    </option>
                  ))}
                </Select>
              </div>
            )}
          </div>

          {/* Borderless inline editable title & content */}
          <div className="space-y-1.5">
            <label htmlFor="node-insp-title" className="sr-only">
              {t.fieldTitle}
            </label>
            <input
              id="node-insp-title"
              value={editTitle}
              onChange={(e) => setEditTitle(e.target.value)}
              placeholder={t.nodeTitlePlaceholder}
              className="w-[calc(100%+12px)] -mx-1.5 rounded-sm border border-transparent bg-transparent px-1.5 py-1 text-sm font-semibold text-ink-primary transition-colors hover:bg-surface-subtle focus:border-border-default focus:bg-surface"
            />

            <label htmlFor="node-insp-content" className="sr-only">
              {t.fieldContent}
            </label>
            <textarea
              id="node-insp-content"
              rows={4}
              value={editContent}
              onChange={(e) => setEditContent(e.target.value)}
              placeholder={t.nodeContentPlaceholder}
              className="w-[calc(100%+12px)] -mx-1.5 resize-y rounded-sm border border-transparent bg-transparent px-1.5 py-1 text-xs leading-relaxed text-ink-secondary transition-colors hover:bg-surface-subtle focus:border-border-default focus:bg-surface"
            />
          </div>

          {selectedNode.kind !== "capsule" && (
            <div className="space-y-1 pt-0.5">
              <div className="flex items-center justify-between gap-2">
                <label htmlFor="node-insp-source" className="block text-[11px] font-medium text-ink-muted">
                  {t.fieldSourceRef}
                </label>
                {selectedNode.source_ref && (
                  <button
                    type="button"
                    onClick={() => void resolveSourceRef(selectedNode.source_ref!)}
                    className="inline-flex items-center gap-1 font-mono text-[11px] text-accent-link hover:underline cursor-pointer"
                  >
                    <ExternalLink size={11} aria-hidden="true" />
                    <span>{locale === "zh" ? "溯源" : "Resolve"}</span>
                  </button>
                )}
              </div>
              <Input
                id="node-insp-source"
                value={editSourceRef}
                onChange={(e) => setEditSourceRef(e.target.value)}
                placeholder={t.sourceRefPlaceholder}
                className="h-7 font-mono text-[11px]"
              />
            </div>
          )}
        </section>

        {/* Live Code Drift Warning Banner */}
        {staleFindings.length > 0 && (
          <section className="space-y-2 bg-danger-bg px-4 py-3 text-xs">
            <div className="flex items-center justify-between gap-2 font-semibold text-danger-ink">
              <span className="inline-flex items-center gap-1.5">
                <AlertTriangle size={13} aria-hidden="true" />
                <span>
                  {locale === "zh" ? "检测到挂载代码漂移" : "Mounted Code Drift Detected"}
                </span>
              </span>
              <button
                type="button"
                onClick={() => void runTraceImpact(selectedNode.id)}
                className="font-medium underline cursor-pointer"
              >
                {t.traceImpact}
              </button>
            </div>
            {staleFindings.map((f, idx) => (
              <p key={idx} className="m-0 text-[11px] leading-snug text-danger-ink">
                {f.message}
              </p>
            ))}
          </section>
        )}

        {/* Multimodal Attachments Section */}
        <section className="space-y-3 px-4 py-3.5">
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 text-xs font-medium text-ink-muted">
              <Paperclip size={12} aria-hidden="true" />
              <span>
                {locale === "zh"
                  ? `挂载产物与引用 (${attachments.length})`
                  : `Attachments (${attachments.length})`}
              </span>
            </span>
          </div>

          {attachments.length > 0 && (
            <div className="space-y-2.5">
              {attachments.map((att) => {
                const rawUrl = client ? client.artifactRawUrl(att.uri) : "";
                const codePrev = codePreviews[att.id];
                const isDriftFinding = staleFindings.some((f) => f.attachment_id === att.id);

                return (
                  <div
                    key={att.id}
                    className="space-y-2 rounded-sm border border-border-subtle bg-surface-subtle p-2.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-1.5">
                        {att.type === "image" ? (
                          <ImageIcon size={12} className="shrink-0 text-artifact-ink" aria-hidden="true" />
                        ) : att.type === "html" ? (
                          <Globe size={12} className="shrink-0 text-accent-link" aria-hidden="true" />
                        ) : att.type === "code_ref" ? (
                          <Code2 size={12} className="shrink-0 text-module-ink" aria-hidden="true" />
                        ) : (
                          <GitBranch size={12} className="shrink-0 text-ink-muted" aria-hidden="true" />
                        )}
                        <span className="truncate font-mono text-xs font-medium text-ink-primary">
                          {att.title}
                        </span>
                      </div>

                      <div className="flex shrink-0 items-center gap-1">
                        {(att.type === "image" || att.type === "html") && (
                          <button
                            type="button"
                            onClick={() => setLightboxAtt(att)}
                            title={locale === "zh" ? "放大预览" : "Expand preview"}
                            className="rounded-sm p-1 text-ink-muted hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
                          >
                            <Maximize2 size={12} aria-hidden="true" />
                          </button>
                        )}
                        <button
                          type="button"
                          aria-label="Detach attachment"
                          onClick={() => void detachNodeArtifact(selectedNode.id, att.id)}
                          className="rounded-sm p-1 text-ink-faint hover:bg-danger-bg hover:text-danger-ink cursor-pointer"
                        >
                          <Trash2 size={12} aria-hidden="true" />
                        </button>
                      </div>
                    </div>

                    {att.type === "image" && rawUrl && (
                      <button
                        type="button"
                        onClick={() => setLightboxAtt(att)}
                        className="block w-full overflow-hidden rounded-sm border border-border-subtle bg-surface cursor-pointer"
                      >
                        <div className="aspect-[16/10] w-full">
                          <img
                            src={rawUrl}
                            alt={att.title}
                            loading="lazy"
                            className="h-full w-full object-contain bg-surface"
                          />
                        </div>
                      </button>
                    )}

                    {att.type === "html" && rawUrl && (
                      <iframe
                        src={rawUrl}
                        title={att.title}
                        sandbox="allow-scripts"
                        className="h-52 w-full rounded-sm border border-border-subtle bg-surface"
                      />
                    )}

                    {att.type === "code_ref" && (
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between gap-2 text-[11px] text-ink-muted">
                          <span className="truncate font-mono" title={att.uri}>
                            {att.uri}
                            {att.line_start && att.line_end
                              ? `:${att.line_start}-${att.line_end}`
                              : ""}
                          </span>
                          <Button
                            variant="secondary"
                            size="sm"
                            className="h-6 min-h-6 px-2 text-[11px]"
                            disabled={loadingCodeId === att.id}
                            onClick={() => void handlePreviewCode(att)}
                          >
                            {loadingCodeId === att.id
                              ? "..."
                              : codePrev
                                ? locale === "zh"
                                  ? "刷新源码"
                                  : "Refresh"
                                : locale === "zh"
                                  ? "查看源码"
                                  : "Inspect Code"}
                          </Button>
                        </div>

                        {codePrev ? (
                          <div className="space-y-1.5">
                            <div className="flex items-center justify-between gap-2">
                              <Badge
                                tone={
                                  codePrev.drift_status === "ok"
                                    ? "success"
                                    : codePrev.drift_status === "untracked"
                                      ? "neutral"
                                      : "danger"
                                }
                              >
                                {codePrev.drift_status === "ok"
                                  ? locale === "zh"
                                    ? "指纹同步"
                                    : "Synced"
                                  : codePrev.drift_status === "stale"
                                    ? locale === "zh"
                                      ? "代码已漂移"
                                      : "Stale Drift"
                                    : codePrev.drift_status === "missing"
                                      ? locale === "zh"
                                        ? "文件缺失"
                                        : "Missing"
                                      : "Untracked"}
                              </Badge>
                              {codePrev.drift_status === "stale" && codePrev.sha256 && (
                                <button
                                  type="button"
                                  onClick={() => void handleRefreshCodeFingerprint(att, codePrev)}
                                  className="inline-flex items-center gap-1 text-[11px] font-medium text-accent-link hover:underline cursor-pointer"
                                >
                                  <RefreshCw size={11} aria-hidden="true" />
                                  <span>{locale === "zh" ? "同步新指纹" : "Sync SHA"}</span>
                                </button>
                              )}
                            </div>
                            {codePrev.exists && (
                              <pre className="m-0 max-h-48 overflow-auto rounded-sm border border-border-subtle bg-surface p-2 font-mono text-[11px] leading-relaxed text-ink-primary">
                                {codePrev.content}
                              </pre>
                            )}
                          </div>
                        ) : (
                          att.excerpt && (
                            <pre
                              className={cn(
                                "m-0 max-h-24 overflow-hidden rounded-sm border p-2 font-mono text-[11px] leading-relaxed",
                                isDriftFinding
                                  ? "border-danger-border bg-danger-bg text-danger-ink"
                                  : "border-border-subtle bg-surface text-ink-secondary"
                              )}
                            >
                              {att.excerpt}
                            </pre>
                          )
                        )}
                      </div>
                    )}

                    {(att.type === "repo" || att.type === "url" || att.type === "doc") && (
                      <div className="space-y-1">
                        {att.excerpt && (
                          <p className="m-0 text-[11px] leading-snug text-ink-secondary">
                            {att.excerpt}
                          </p>
                        )}
                        <a
                          href={att.uri.startsWith("http") ? att.uri : rawUrl}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex max-w-full items-center gap-1 truncate font-mono text-[11px] text-accent-link hover:underline"
                        >
                          <ExternalLink size={11} className="shrink-0" aria-hidden="true" />
                          <span className="truncate">{att.uri}</span>
                        </a>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {/* Collapsible Mount Attachment Drawer */}
          <details className="mc-disclosure rounded-sm border border-border-subtle bg-surface-subtle">
            <summary className="flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-medium text-ink-secondary hover:text-ink-primary">
              <ChevronRight size={13} className="mc-chevron shrink-0 text-ink-muted" aria-hidden="true" />
              <Plus size={12} className="shrink-0" aria-hidden="true" />
              <span>{locale === "zh" ? "挂载文件 / 源码 / 开源项目" : "Attach File / Code / Repo"}</span>
            </summary>

            <div className="space-y-2.5 border-t border-border-subtle bg-surface p-2.5">
              <div className="flex items-center gap-1">
                {(
                  [
                    { id: "file", label: locale === "zh" ? "上传文件" : "Upload" },
                    { id: "code", label: locale === "zh" ? "绑定源码" : "Code Ref" },
                    { id: "repo", label: locale === "zh" ? "开源/链接" : "Repo/URL" },
                  ] as const
                ).map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() => setAttachMode(m.id)}
                    className={cn(
                      "rounded-sm px-2 py-1 text-[11px] font-medium cursor-pointer",
                      attachMode === m.id
                        ? "bg-accent-primary text-white"
                        : "bg-surface-muted text-ink-secondary hover:text-ink-primary"
                    )}
                  >
                    {m.label}
                  </button>
                ))}
              </div>

              {attachMode === "file" ? (
                <label className="flex h-16 w-full cursor-pointer flex-col items-center justify-center gap-1 rounded-sm border border-dashed border-border-default bg-surface-subtle text-xs text-ink-secondary transition-colors hover:border-border-strong hover:text-ink-primary">
                  <Upload size={14} aria-hidden="true" />
                  <span>
                    {locale === "zh"
                      ? "上传 UI 图 / SVG / HTML 原型 / 文档"
                      : "Upload UI image, SVG, HTML, or doc"}
                  </span>
                  <input
                    type="file"
                    accept="image/*,.svg,.html,.htm,.md,.txt,.pdf,.json,.yaml,.yml,.csv"
                    className="hidden"
                    onChange={async (e) => {
                      const file = e.target.files?.[0];
                      if (!file) return;
                      const uploaded = await uploadWorkspaceArtifact(file);
                      if (uploaded) {
                        await attachNodeArtifact(selectedNode.id, {
                          type: uploaded.type,
                          title: uploaded.title,
                          uri: uploaded.uri,
                          mime_type: uploaded.mime_type,
                          sha256: uploaded.sha256,
                        });
                      }
                      e.target.value = "";
                    }}
                  />
                </label>
              ) : (
                <div className="space-y-2">
                  <Input
                    value={newAttTitle}
                    onChange={(e) => setNewAttTitle(e.target.value)}
                    placeholder={
                      attachMode === "code"
                        ? locale === "zh"
                          ? "显示名称（如 PlaybackController.ts）"
                          : "Label (e.g. PlaybackController.ts)"
                        : locale === "zh"
                          ? "仓库或资料名称（如 androidx/media3）"
                          : "Repo or doc name (e.g. androidx/media3)"
                    }
                    className="h-7 text-xs"
                  />
                  <Input
                    value={newAttUri}
                    onChange={(e) => setNewAttUri(e.target.value)}
                    placeholder={
                      attachMode === "code"
                        ? locale === "zh"
                          ? "本地代码路径（绝对路径或工作区相对路径）"
                          : "/abs/path/to/file.ts"
                        : "https://github.com/owner/repo"
                    }
                    className="h-7 font-mono text-[11px]"
                  />
                  {attachMode === "code" && (
                    <div className="grid grid-cols-2 gap-1.5">
                      <Input
                        type="number"
                        min={1}
                        value={newLineStart}
                        onChange={(e) => setNewLineStart(e.target.value)}
                        placeholder={locale === "zh" ? "起始行（可选）" : "Start line"}
                        className="h-7 font-mono text-[11px]"
                      />
                      <Input
                        type="number"
                        min={1}
                        value={newLineEnd}
                        onChange={(e) => setNewLineEnd(e.target.value)}
                        placeholder={locale === "zh" ? "结束行（可选）" : "End line"}
                        className="h-7 font-mono text-[11px]"
                      />
                    </div>
                  )}
                  <Button
                    variant="primary"
                    size="sm"
                    disabled={mounting || !newAttUri.trim()}
                    onClick={() => void handleMountManualAttachment()}
                    className="w-full"
                  >
                    {locale === "zh" ? "确认挂载" : "Mount"}
                  </Button>
                </div>
              )}
            </div>
          </details>
        </section>

        {/* Dedicated Capsule Contract View */}
        {selectedCapsule && (
          <section className="space-y-2.5 bg-[#fafbff] px-4 py-3.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-capsule-ink">
                {t.capsuleContract} · {selectedCapsule.source_canvas_id}@v
                {selectedCapsule.source_version}
              </span>
              <Button
                variant="secondary"
                size="sm"
                className="h-6 min-h-6 px-2 text-[11px]"
                onClick={() => void expandCapsule(selectedCapsule.id, compileQuery)}
              >
                <Maximize2 size={11} aria-hidden="true" />
                {t.expandBtn}
              </Button>
            </div>

            <p className="m-0 text-xs leading-relaxed text-ink-secondary">
              {selectedCapsule.contract.purpose}
            </p>

            {selectedCapsule.lint_warnings.length > 0 && (
              <div className="space-y-1.5 rounded-sm border border-warning-border bg-warning-bg p-2.5">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold text-warning-ink">
                  <AlertTriangle size={12} aria-hidden="true" />
                  <span>{t.lintWarnings(selectedCapsule.lint_warnings.length)}</span>
                </div>
                {selectedCapsule.lint_warnings.map((w, i) => (
                  <p key={i} className="m-0 text-[11px] leading-snug text-warning-ink">
                    <strong className="font-mono">{w.code}</strong>: {w.message}
                  </p>
                ))}
              </div>
            )}
          </section>
        )}

        {/* Connected Semantic Relations */}
        <section className="space-y-2 px-4 py-3.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-ink-muted">
              {t.connectedEdges} ({connectedEdges.length})
            </span>
            <button
              type="button"
              onClick={() => startLinkMode(selectedNode.id)}
              className="text-xs font-medium text-accent-link hover:text-accent-link-hover cursor-pointer"
            >
              {t.addLinkBtn}
            </button>
          </div>

          {connectedEdges.length === 0 ? (
            <p className="m-0 py-1 text-xs text-ink-faint">{t.noConnectedEdges}</p>
          ) : (
            <ul className="m-0 flex list-none flex-col gap-1 p-0" role="list">
              {connectedEdges.map((edge) => {
                const srcId = edge.src_ref.split(":")[1];
                const dstId = edge.dst_ref.split(":")[1];
                const neighborId = srcId === selectedNode.id ? dstId : srcId;
                return (
                  <li key={edge.id}>
                    <button
                      type="button"
                      onClick={() => setSelectedNodeId(neighborId)}
                      className="flex w-full items-center justify-between gap-2 rounded-sm px-2 py-1.5 -mx-2 text-left text-xs transition-colors hover:bg-surface-subtle cursor-pointer"
                    >
                      <span className="truncate font-mono text-[11px] text-ink-secondary">
                        {srcId} → {dstId}
                      </span>
                      <Badge tone={EDGE_TONE[edge.relation] || "neutral"}>
                        {t.edgeRelations[edge.relation] || edge.relation}
                      </Badge>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        {/* Actions */}
        <section className="flex items-center gap-2 px-4 py-3.5">
          <Button
            variant="danger"
            size="sm"
            className="flex-1"
            onClick={() => void runTraceImpact(selectedNode.id)}
          >
            <Zap size={14} aria-hidden="true" />
            {t.traceImpact}
          </Button>
          <Button variant="secondary" size="sm" onClick={() => void handleCopyRef()}>
            <Copy size={14} aria-hidden="true" />
            {t.copyRefBtn}
          </Button>
        </section>
      </div>

      {/* Dirty-state sticky save bar */}
      {isDirty && (
        <div className="flex shrink-0 items-center justify-between gap-2 border-t border-border-subtle bg-surface-subtle px-4 py-2.5">
          <span className="text-xs font-medium text-ink-secondary">{t.unsavedChanges}</span>
          <div className="flex items-center gap-1.5">
            <Button variant="ghost" size="sm" onClick={handleDiscard} disabled={saving}>
              {t.discard}
            </Button>
            <Button
              variant="primary"
              size="sm"
              onClick={() => void handleSave()}
              disabled={saving || !editTitle.trim()}
            >
              {t.save}
            </Button>
          </div>
        </div>
      )}

      {/* Full-size Image / Interactive HTML Preview Lightbox (<dialog>) */}
      <Dialog
        open={Boolean(lightboxAtt)}
        onClose={() => setLightboxAtt(null)}
        title={lightboxAtt?.title ?? ""}
        size="lg"
      >
        {lightboxAtt && client && (
          <div className="p-4">
            {lightboxAtt.type === "image" ? (
              <img
                src={client.artifactRawUrl(lightboxAtt.uri)}
                alt={lightboxAtt.title}
                className="max-h-[70vh] w-full rounded-sm border border-border-subtle bg-surface-subtle object-contain"
              />
            ) : (
              <iframe
                src={client.artifactRawUrl(lightboxAtt.uri)}
                title={lightboxAtt.title}
                sandbox="allow-scripts"
                className="h-[68vh] w-full rounded-sm border border-border-subtle bg-surface"
              />
            )}
          </div>
        )}
      </Dialog>
    </div>
  );
}
