import {
  AlertTriangle,
  ArrowLeft,
  ArrowUpRight,
  Bot,
  Check,
  ChevronRight,
  Code2,
  ExternalLink,
  GitBranch,
  Globe,
  Image as ImageIcon,
  Maximize2,
  Pin,
  Plus,
  RefreshCw,
  Trash2,
  Upload,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type {
  AttachmentModel,
  CodePreviewResponse,
  CodeSymbolsImpactResponse,
  EdgeRelation,
  NodeKind,
  NodeProgress,
} from "../../api/types";
import {
  Badge,
  type BadgeTone,
  Button,
  cn,
  Dialog,
  Input,
  SegmentedControl,
  SelectMenu,
} from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { isTauriRuntime, openExternalUrl } from "../../platform/bridge";
import { SafeHtmlFrame } from "./SafeHtmlFrame";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

const EDITABLE_KINDS: NodeKind[] = [
  "module",
  "artifact",
  "reference",
  "decision",
  "evidence",
  "claim",
  "question",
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

const PROGRESS_DOT: Record<NodeProgress, string> = {
  planned: "bg-ink-faint",
  building: "bg-module-accent",
  verified: "bg-artifact-accent",
  blocked: "bg-question-accent",
  stale: "bg-danger-ink",
};

export function NodeInspectorTab() {
  const locale = useWorkspaceStore((s) => s.locale);
  const client = useWorkspaceStore((s) => s.client);
  const repoRoot = useWorkspaceStore((s) => s.workspace?.repo_root);
  const capsules = useWorkspaceStore((s) => s.capsules);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const detail = useCanvasStore((s) => s.detail);
  const lintResult = useCanvasStore((s) => s.lintResult);
  const selectedNodeId = useCanvasStore((s) => s.selectedNodeId);
  const focusTitleToken = useCanvasStore((s) => s.focusTitleToken);
  const setSelectedNodeId = useCanvasStore((s) => s.setSelectedNodeId);
  const upsertNode = useCanvasStore((s) => s.upsertNode);
  const archiveNode = useCanvasStore((s) => s.archiveNode);
  const importCapsule = useCanvasStore((s) => s.importCapsule);
  const attachNodeArtifact = useCanvasStore((s) => s.attachNodeArtifact);
  const detachNodeArtifact = useCanvasStore((s) => s.detachNodeArtifact);
  const drillIntoCanvas = useCanvasStore((s) => s.drillIntoCanvas);
  const expandCapsule = useCanvasStore((s) => s.expandCapsule);
  const runTraceImpact = useCanvasStore((s) => s.runTraceImpact);
  const startLinkMode = useCanvasStore((s) => s.startLinkMode);
  const toggleNodePinToContext = useCanvasStore((s) => s.toggleNodePinToContext);

  const compileQuery = useInspectorStore((s) => s.compileQuery);
  const resolveSourceRef = useInspectorStore((s) => s.resolveSourceRef);
  const askAgentAboutNode = useInspectorStore((s) => s.askAgentAboutNode);
  const sendNodeToCodeAgent = useInspectorStore((s) => s.sendNodeToCodeAgent);
  const agentRunning = useInspectorStore((s) => s.agentRunning);
  const uploadWorkspaceArtifact = useInspectorStore((s) => s.uploadWorkspaceArtifact);

  const t = TRANSLATIONS[locale];

  const activeNodes = useMemo(
    () => (detail ? detail.nodes.filter((n) => n.status !== "archived") : []),
    [detail]
  );

  const selectedNode = useMemo(
    () => activeNodes.find((n) => n.id === selectedNodeId) ?? null,
    [activeNodes, selectedNodeId]
  );

  const isPinnedToContext = useMemo(
    () =>
      Boolean(
        selectedNode &&
          detail?.view_states.find((v) => v.node_id === selectedNode.id)?.pinned_to_context
      ),
    [detail, selectedNode]
  );

  const nodeTitleById = useMemo(
    () => new Map(activeNodes.map((n) => [n.id, n.title])),
    [activeNodes]
  );

  const selectedCapsule = useMemo(() => {
    if (!detail || !selectedNode || selectedNode.kind !== "capsule") return null;
    const capId =
      typeof selectedNode.metadata.capsule_id === "string"
        ? selectedNode.metadata.capsule_id
        : null;
    return capId ? detail.imported_capsules[capId] ?? null : null;
  }, [detail, selectedNode]);

  const newerCapsuleAvailable = useMemo(() => {
    if (!selectedCapsule) return null;
    const candidates = capsules.filter(
      (c) =>
        c.source_canvas_id === selectedCapsule.source_canvas_id &&
        c.source_version > selectedCapsule.source_version
    );
    if (candidates.length === 0) return null;
    return candidates.reduce((best, cur) => (cur.source_version > best.source_version ? cur : best));
  }, [capsules, selectedCapsule]);

  const connectedEdges = useMemo(() => {
    if (!detail || !selectedNode) return [];
    const activeIds = new Set(activeNodes.map((n) => n.id));
    const seen = new Set<string>();
    return detail.edges.filter((e) => {
      if (e.status === "archived") return false;
      const srcId = e.src_ref.split(":")[1];
      const dstId = e.dst_ref.split(":")[1];
      if (!activeIds.has(srcId) || !activeIds.has(dstId)) return false;
      if (srcId !== selectedNode.id && dstId !== selectedNode.id) return false;
      const key = `${srcId}->${dstId}:${e.relation}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }, [detail, activeNodes, selectedNode]);

  const [editKind, setEditKind] = useState<NodeKind>("module");
  const [editProgress, setEditProgress] = useState<"" | NodeProgress>("");
  const [editTitle, setEditTitle] = useState("");
  const [editContent, setEditContent] = useState("");
  const [editSourceRef, setEditSourceRef] = useState("");
  const [showSourceField, setShowSourceField] = useState(false);
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved">("idle");

  // Attachment preview & mount state
  const [codePreviews, setCodePreviews] = useState<Record<string, CodePreviewResponse>>({});
  const [loadingCodeId, setLoadingCodeId] = useState<string | null>(null);
  const [symbolImpacts, setSymbolImpacts] = useState<Record<string, CodeSymbolsImpactResponse>>({});
  const [loadingSymbolId, setLoadingSymbolId] = useState<string | null>(null);
  const [lightboxAtt, setLightboxAtt] = useState<AttachmentModel | null>(null);
  const [attachMode, setAttachMode] = useState<"file" | "code" | "repo">("file");
  const [newAttTitle, setNewAttTitle] = useState("");
  const [newAttUri, setNewAttUri] = useState("");
  const [newLineStart, setNewLineStart] = useState("");
  const [newLineEnd, setNewLineEnd] = useState("");
  const [mounting, setMounting] = useState(false);
  const [confirmArchive, setConfirmArchive] = useState(false);
  const [upgradingCapsule, setUpgradingCapsule] = useState(false);

  const titleInputRef = useRef<HTMLInputElement | null>(null);
  const contentInputRef = useRef<HTMLTextAreaElement | null>(null);
  const autosaveTimerRef = useRef<number | null>(null);
  const hydratedNodeIdRef = useRef<string | null>(null);

  useEffect(() => {
    if (!selectedNode) return;
    const switchedNode = hydratedNodeIdRef.current !== selectedNode.id;
    hydratedNodeIdRef.current = selectedNode.id;
    setEditKind(selectedNode.kind);
    setEditProgress(selectedNode.progress ?? "");

    const activeEl = typeof document !== "undefined" ? document.activeElement : null;
    if (switchedNode || activeEl !== titleInputRef.current) {
      setEditTitle(selectedNode.title);
    }
    if (switchedNode || activeEl !== contentInputRef.current) {
      setEditContent(selectedNode.content);
    }
    if (switchedNode) {
      setEditSourceRef(selectedNode.source_ref ?? "");
      setShowSourceField(Boolean(selectedNode.source_ref));
      setSaveState("idle");
      setCodePreviews({});
      setSymbolImpacts({});
      setConfirmArchive(false);
    }
  }, [selectedNode]);

  useEffect(() => {
    if (focusTitleToken > 0 && titleInputRef.current) {
      titleInputRef.current.focus();
      titleInputRef.current.select();
    }
  }, [focusTitleToken]);

  const persistNow = useCallback(
    async (overrides?: {
      kind?: NodeKind;
      progress?: "" | NodeProgress;
      title?: string;
      content?: string;
      sourceRef?: string;
    }) => {
      if (!selectedNode || selectedNode.kind === "capsule") return;
      const nextKind = overrides?.kind ?? editKind;
      const nextProgress = overrides?.progress ?? editProgress;
      const nextTitle = (overrides?.title ?? editTitle).trim();
      const nextContent = overrides?.content ?? editContent;
      const nextSource = (overrides?.sourceRef ?? editSourceRef).trim();
      if (!nextTitle) return;

      const changed =
        nextKind !== selectedNode.kind ||
        nextProgress !== (selectedNode.progress ?? "") ||
        nextTitle !== selectedNode.title ||
        nextContent !== selectedNode.content ||
        nextSource !== (selectedNode.source_ref ?? "");
      if (!changed) return;

      setSaveState("saving");
      const updated = await upsertNode({
        node_id: selectedNode.id,
        kind: nextKind,
        progress: nextProgress || null,
        title: nextTitle,
        content: nextContent,
        source_ref: nextSource || null,
      });
      if (updated) {
        setSaveState("saved");
        window.setTimeout(() => setSaveState((s) => (s === "saved" ? "idle" : s)), 1400);
      } else {
        setSaveState("idle");
      }
    },
    [selectedNode, editKind, editProgress, editTitle, editContent, editSourceRef, upsertNode]
  );

  // 500ms debounced autosave on text edits
  useEffect(() => {
    if (!selectedNode || hydratedNodeIdRef.current !== selectedNode.id) return;
    const isDirty =
      editTitle !== selectedNode.title ||
      editContent !== selectedNode.content ||
      editSourceRef !== (selectedNode.source_ref ?? "");
    if (!isDirty) return;

    if (autosaveTimerRef.current !== null) window.clearTimeout(autosaveTimerRef.current);
    autosaveTimerRef.current = window.setTimeout(() => {
      void persistNow();
    }, 500);
    return () => {
      if (autosaveTimerRef.current !== null) window.clearTimeout(autosaveTimerRef.current);
    };
  }, [selectedNode, editTitle, editContent, editSourceRef, persistNow]);

  if (!detail || !selectedNode) return null;

  const attachments = selectedNode.attachments ?? [];
  const staleFindings = (lintResult?.findings ?? []).filter(
    (f) =>
      f.node_id === selectedNode.id &&
      (f.code === "STALE_CODE_REF" || f.code === "MISSING_CODE_REF")
  );

  const progressOptions = [
    { value: "" as const, label: locale === "zh" ? "无进度" : "None" },
    ...(["planned", "building", "verified", "blocked"] as NodeProgress[]).map((p) => ({
      value: p,
      label: t.nodeProgress[p],
      icon: <span className={cn("h-2 w-2 rounded-full", PROGRESS_DOT[p])} aria-hidden="true" />,
    })),
  ];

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

  const handleInspectSymbols = async (att: AttachmentModel) => {
    if (!client) return;
    setLoadingSymbolId(att.id);
    try {
      const res = await client.getCodeSymbols({ file_path: att.uri });
      setSymbolImpacts((prev) => ({ ...prev, [att.id]: res }));
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    } finally {
      setLoadingSymbolId(null);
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
      setCodePreviews((prev) => ({ ...prev, [att.id]: { ...preview, drift_status: "ok" } }));
      pushToast(locale === "zh" ? "已同步源码指纹" : "Fingerprint synced", "success");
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
      pushToast(attached.title, "success");
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* Minimal Context Header: ← Agent + Autosave whisper + Ask Agent */}
      <div className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-border-subtle px-4">
        <button
          type="button"
          onClick={() => setSelectedNodeId(null)}
          className="inline-flex items-center gap-1.5 rounded-sm px-2 py-1 text-[13.5px] font-medium text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
        >
          <ArrowLeft size={15} aria-hidden="true" />
          <span>Agent</span>
        </button>

        <div className="flex items-center gap-2">
          {saveState === "saving" && (
            <span className="text-xs text-ink-faint">
              {locale === "zh" ? "保存中..." : "Saving..."}
            </span>
          )}
          {saveState === "saved" && (
            <span className="inline-flex items-center gap-1 text-xs text-artifact-ink">
              <Check size={13} aria-hidden="true" />
              {locale === "zh" ? "已保存" : "Saved"}
            </span>
          )}
          <button
            type="button"
            disabled={agentRunning}
            onClick={() => askAgentAboutNode(selectedNode.title, selectedNode.id)}
            className="inline-flex h-8 items-center gap-1.5 rounded-sm border border-border-subtle bg-surface-subtle px-2.5 text-[13px] font-medium text-ink-secondary transition-colors hover:border-border-default hover:text-ink-primary cursor-pointer disabled:opacity-45"
          >
            <Bot size={14} aria-hidden="true" />
            <span>{locale === "zh" ? "问 Agent" : "Ask Agent"}</span>
          </button>

          {confirmArchive ? (
            <button
              type="button"
              onClick={async () => {
                setConfirmArchive(false);
                await archiveNode(selectedNode.id);
              }}
              className="inline-flex h-8 items-center gap-1 rounded-sm border border-danger-border bg-danger-bg px-2 text-xs font-semibold text-danger-ink hover:opacity-90 cursor-pointer"
            >
              <Trash2 size={13} aria-hidden="true" />
              <span>{locale === "zh" ? "确认归档" : "Confirm"}</span>
            </button>
          ) : (
            <button
              type="button"
              aria-label={locale === "zh" ? "归档删除节点" : "Archive node"}
              title={locale === "zh" ? "归档删除节点" : "Archive node"}
              onClick={() => setConfirmArchive(true)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-sm border border-border-subtle bg-surface-subtle text-ink-muted transition-colors hover:border-danger-border hover:bg-danger-bg hover:text-danger-ink cursor-pointer"
            >
              <Trash2 size={14} aria-hidden="true" />
            </button>
          )}
        </div>
      </div>

      {/* Scrollable Body */}
      <div className="flex-1 overflow-y-auto divide-y divide-border-subtle">
        {/* Core Role, Progress, Title & Body */}
        <section className="space-y-3 px-4 py-3.5">
          {selectedNode.kind === "capsule" ? (
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <Badge tone="capsule">
                  {t.nodeKinds.capsule}
                  {selectedCapsule ? ` · v${selectedCapsule.source_version}` : ""}
                </Badge>
                {selectedCapsule && (
                  <div className="flex items-center gap-1.5">
                    <Button
                      variant="secondary"
                      size="sm"
                      className="h-7 min-h-7 px-2.5 text-xs"
                      onClick={() => void expandCapsule(selectedCapsule.id, compileQuery)}
                    >
                      <Maximize2 size={12} aria-hidden="true" />
                      {locale === "zh" ? "快照" : "Preview"}
                    </Button>
                    <Button
                      variant="primary"
                      size="sm"
                      className="h-7 min-h-7 px-2.5 text-xs"
                      onClick={() => void drillIntoCanvas(selectedCapsule.source_canvas_id)}
                    >
                      <ArrowUpRight size={12} aria-hidden="true" />
                      {locale === "zh" ? "钻入子画布" : "Open"}
                    </Button>
                  </div>
                )}
              </div>

              {newerCapsuleAvailable && (
                <div className="flex items-center justify-between gap-2 rounded-sm border border-warning-border bg-warning-bg px-2.5 py-2 text-xs text-warning-ink">
                  <span className="truncate">
                    {locale === "zh"
                      ? `子画布已有新版 v${newerCapsuleAvailable.source_version}`
                      : `Newer v${newerCapsuleAvailable.source_version} available`}
                  </span>
                  <button
                    type="button"
                    disabled={upgradingCapsule}
                    onClick={async () => {
                      setUpgradingCapsule(true);
                      const ok = await importCapsule(newerCapsuleAvailable.id, selectedNode.id);
                      setUpgradingCapsule(false);
                      if (ok) {
                        pushToast(
                          locale === "zh"
                            ? `已升级到 v${newerCapsuleAvailable.source_version}`
                            : `Upgraded to v${newerCapsuleAvailable.source_version}`,
                          "success"
                        );
                      }
                    }}
                    className="inline-flex shrink-0 items-center gap-1 rounded-sm bg-accent-primary px-2 py-1 text-xs font-semibold text-white hover:bg-accent-primary-hover cursor-pointer disabled:opacity-50"
                  >
                    <RefreshCw size={11} aria-hidden="true" />
                    <span>
                      {locale === "zh"
                        ? `升级到 v${newerCapsuleAvailable.source_version}`
                        : `Upgrade to v${newerCapsuleAvailable.source_version}`}
                    </span>
                  </button>
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <SelectMenu
                    ariaLabel="Node role"
                    value={editKind}
                    options={EDITABLE_KINDS.map((k) => ({ value: k, label: t.nodeKinds[k] }))}
                    onSelect={(k) => {
                      setEditKind(k);
                      void persistNow({ kind: k });
                    }}
                    size="sm"
                    variant="subtle"
                  />
                  <SelectMenu
                    ariaLabel="Progress"
                    value={editProgress}
                    options={progressOptions}
                    onSelect={(p) => {
                      setEditProgress(p);
                      void persistNow({ progress: p });
                    }}
                    size="sm"
                    variant="subtle"
                  />
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void toggleNodePinToContext(selectedNode.id)}
                    title={
                      locale === "zh"
                        ? "固定到 Agent 常驻上下文"
                        : "Pin node into permanent Agent context"
                    }
                    className={cn(
                      "inline-flex items-center gap-1 rounded-sm px-2 py-1 text-xs font-medium transition-colors cursor-pointer",
                      isPinnedToContext
                        ? "bg-evidence-bg text-accent-link"
                        : "text-ink-muted hover:bg-surface-subtle hover:text-ink-primary"
                    )}
                  >
                    <Pin size={12} aria-hidden="true" />
                    <span>{locale === "zh" ? (isPinnedToContext ? "已常驻" : "常驻") : isPinnedToContext ? "Pinned" : "Pin"}</span>
                  </button>

                  {!showSourceField && (
                    <button
                      type="button"
                      onClick={() => setShowSourceField(true)}
                      className="text-xs font-medium text-ink-muted transition-colors hover:text-ink-primary cursor-pointer"
                    >
                      + {locale === "zh" ? "出处" : "Source"}
                    </button>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* Borderless Inline Editable Title & Description */}
          <div className="space-y-1.5">
            <label htmlFor="node-insp-title" className="sr-only">
              {t.fieldTitle}
            </label>
            <input
              ref={titleInputRef}
              id="node-insp-title"
              value={editTitle}
              readOnly={selectedNode.kind === "capsule"}
              onChange={(e) => setEditTitle(e.target.value)}
              onBlur={() => void persistNow()}
              placeholder={t.nodeTitlePlaceholder}
              className="w-[calc(100%+12px)] -mx-1.5 rounded-sm border border-transparent bg-transparent px-1.5 py-1 text-base font-semibold text-ink-primary transition-colors hover:bg-surface-subtle focus:border-border-default focus:bg-surface read-only:cursor-default read-only:hover:bg-transparent"
            />

            <label htmlFor="node-insp-content" className="sr-only">
              {t.fieldContent}
            </label>
            <textarea
              ref={contentInputRef}
              id="node-insp-content"
              rows={3}
              value={editContent}
              readOnly={selectedNode.kind === "capsule"}
              onChange={(e) => setEditContent(e.target.value)}
              onBlur={() => void persistNow()}
              placeholder={locale === "zh" ? "补充说明..." : "Add notes..."}
              className="w-[calc(100%+12px)] -mx-1.5 resize-y rounded-sm border border-transparent bg-transparent px-1.5 py-1 text-sm leading-relaxed text-ink-secondary transition-colors hover:bg-surface-subtle focus:border-border-default focus:bg-surface read-only:cursor-default read-only:hover:bg-transparent"
            />
          </div>

          {selectedNode.kind !== "capsule" && showSourceField && (
            <div className="flex items-center gap-1.5">
              <Input
                value={editSourceRef}
                onChange={(e) => setEditSourceRef(e.target.value)}
                onBlur={() => void persistNow()}
                placeholder="doc#chunk / URL"
                className="h-8 flex-1 font-mono text-xs"
              />
              {editSourceRef.trim() && (
                <button
                  type="button"
                  onClick={() => void resolveSourceRef(editSourceRef.trim())}
                  className="inline-flex h-8 items-center gap-1 rounded-sm border border-border-subtle px-2.5 text-xs font-medium text-accent-link hover:bg-surface-subtle cursor-pointer"
                >
                  <ExternalLink size={12} aria-hidden="true" />
                </button>
              )}
            </div>
          )}
          {selectedNode.kind !== "capsule" && (
            <Button
              size="sm"
              disabled={agentRunning}
              onClick={() => sendNodeToCodeAgent(selectedNode.title, selectedNode.id)}
            >
              <Code2 size={14} aria-hidden="true" />
              {locale === "zh" ? "用 Code Agent 实现 / 修复" : "Implement with Code Agent"}
            </Button>
          )}
        </section>

        {/* Live Code Drift Banner (shown ONLY when drifted) */}
        {staleFindings.length > 0 && (
          <section className="space-y-1.5 bg-danger-bg px-4 py-3 text-xs">
            <div className="flex items-center justify-between gap-2 font-semibold text-danger-ink">
              <span className="inline-flex items-center gap-1.5">
                <AlertTriangle size={13} aria-hidden="true" />
                <span>{locale === "zh" ? "挂载源码已漂移" : "Mounted code drifted"}</span>
              </span>
              <button
                type="button"
                onClick={() => void runTraceImpact(selectedNode.id)}
                className="font-medium underline cursor-pointer"
              >
                {locale === "zh" ? "查波及" : "Trace"}
              </button>
            </div>
            {staleFindings.map((f, idx) => (
              <p key={idx} className="m-0 text-xs leading-snug text-danger-ink">
                {f.message}
              </p>
            ))}
          </section>
        )}

        {/* Capsule Contract Details */}
        {selectedCapsule && (
          <section className="space-y-2 bg-[#fafbff] px-4 py-3.5">
            <p className="m-0 text-xs leading-relaxed text-ink-secondary">
              {selectedCapsule.contract.purpose}
            </p>
            {selectedCapsule.lint_warnings.length > 0 && (
              <div className="space-y-1 rounded-sm border border-warning-border bg-warning-bg p-2.5">
                {selectedCapsule.lint_warnings.map((w, i) => (
                  <p key={i} className="m-0 text-xs leading-snug text-warning-ink">
                    <strong className="font-mono">{w.code}</strong>: {w.message}
                  </p>
                ))}
              </div>
            )}
          </section>
        )}

        {/* Multimodal Attachments & Live Previews */}
        <section className="space-y-2.5 px-4 py-3.5">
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
                  <div className="flex min-w-0 items-center gap-2">
                    {att.type === "image" ? (
                      <ImageIcon size={14} className="shrink-0 text-artifact-ink" aria-hidden="true" />
                    ) : att.type === "html" ? (
                      <Globe size={14} className="shrink-0 text-accent-link" aria-hidden="true" />
                    ) : att.type === "code_ref" ? (
                      <Code2 size={14} className="shrink-0 text-module-ink" aria-hidden="true" />
                    ) : (
                      <GitBranch size={14} className="shrink-0 text-ink-muted" aria-hidden="true" />
                    )}
                    <span className="truncate font-mono text-[13px] font-medium text-ink-primary">
                      {att.title}
                    </span>
                  </div>

                  <div className="flex shrink-0 items-center gap-1">
                    {(att.type === "image" || att.type === "html") && (
                      <button
                        type="button"
                        onClick={() => setLightboxAtt(att)}
                        title={locale === "zh" ? "放大" : "Expand"}
                        className="rounded-sm p-1.5 text-ink-muted hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
                      >
                        <Maximize2 size={14} aria-hidden="true" />
                      </button>
                    )}
                    <button
                      type="button"
                      aria-label="Detach attachment"
                      onClick={() => void detachNodeArtifact(selectedNode.id, att.id)}
                      className="rounded-sm p-1.5 text-ink-faint hover:bg-danger-bg hover:text-danger-ink cursor-pointer"
                    >
                      <Trash2 size={14} aria-hidden="true" />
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

                {att.type === "html" && client && (
                  <SafeHtmlFrame
                    client={client}
                    uri={att.uri}
                    title={att.title}
                    className="h-52 w-full rounded-sm border border-border-subtle bg-surface"
                  />
                )}

                {att.type === "code_ref" && (
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between gap-2 text-xs text-ink-muted">
                      <span className="truncate font-mono" title={att.uri}>
                        {att.uri}
                        {att.line_start && att.line_end
                          ? `:${att.line_start}-${att.line_end}`
                          : ""}
                      </span>
                      <div className="flex shrink-0 items-center gap-1">
                        {repoRoot && (
                          <Button
                            variant="ghost"
                            size="sm"
                            className="h-7 min-h-7 px-2 text-xs"
                            disabled={loadingSymbolId === att.id}
                            onClick={() => void handleInspectSymbols(att)}
                          >
                            {loadingSymbolId === att.id
                              ? "..."
                              : locale === "zh"
                                ? "符号"
                                : "Symbols"}
                          </Button>
                        )}
                        <Button
                          variant="secondary"
                          size="sm"
                          className="h-7 min-h-7 px-2.5 text-xs"
                          disabled={loadingCodeId === att.id}
                          onClick={() => void handlePreviewCode(att)}
                        >
                          {loadingCodeId === att.id
                            ? "..."
                            : codePrev
                              ? locale === "zh"
                                ? "刷新"
                                : "Refresh"
                              : locale === "zh"
                                ? "源码"
                                : "Code"}
                        </Button>
                      </div>
                    </div>

                    {symbolImpacts[att.id] && (
                      <div className="space-y-1.5 rounded-sm border border-border-subtle bg-surface p-2 text-xs">
                        <div className="flex flex-wrap items-center justify-between gap-1">
                          <span className="font-medium text-ink-primary">
                            {locale === "zh"
                              ? `定义符号 (${symbolImpacts[att.id].matched_symbols.length})`
                              : `Symbols (${symbolImpacts[att.id].matched_symbols.length})`}
                          </span>
                          <span className="text-[11px] text-ink-muted">
                            {locale === "zh"
                              ? `直接调用方 ${symbolImpacts[att.id].direct_importers.length} · 传递影响 ${symbolImpacts[att.id].transitive_importers.length}`
                              : `${symbolImpacts[att.id].direct_importers.length} callers · ${symbolImpacts[att.id].transitive_importers.length} transitive`}
                          </span>
                        </div>
                        {symbolImpacts[att.id].matched_symbols.length > 0 && (
                          <div className="flex flex-wrap gap-1">
                            {symbolImpacts[att.id].matched_symbols.slice(0, 12).map((sym) => (
                              <Badge key={`${sym.name}:${sym.line_start}`} className="font-mono text-[11px]">
                                {sym.name}
                                <span className="ml-1 opacity-65">L{sym.line_start}</span>
                              </Badge>
                            ))}
                          </div>
                        )}
                        {symbolImpacts[att.id].direct_importers.length > 0 && (
                          <div className="text-[11px] text-ink-secondary">
                            <span className="font-medium">
                              {locale === "zh" ? "引用方：" : "Imported by: "}
                            </span>
                            <span className="font-mono">
                              {symbolImpacts[att.id].direct_importers.slice(0, 6).join(", ")}
                            </span>
                          </div>
                        )}
                      </div>
                    )}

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
                                  ? "已漂移"
                                  : "Stale"
                                : codePrev.drift_status === "untracked"
                                  ? locale === "zh"
                                    ? "未记录指纹"
                                    : "Untracked"
                                  : locale === "zh"
                                    ? "缺失"
                                    : "Missing"}
                          </Badge>
                          {(codePrev.drift_status === "stale" ||
                            codePrev.drift_status === "untracked") &&
                            codePrev.sha256 && (
                            <button
                              type="button"
                              onClick={() => void handleRefreshCodeFingerprint(att, codePrev)}
                              className="inline-flex items-center gap-1 text-xs font-medium text-accent-link hover:underline cursor-pointer"
                            >
                              <RefreshCw size={12} aria-hidden="true" />
                              <span>{locale === "zh" ? "同步指纹" : "Sync"}</span>
                            </button>
                          )}
                        </div>
                        {codePrev.exists && (
                          <pre className="m-0 max-h-48 overflow-auto rounded-sm border border-border-subtle bg-surface p-2.5 font-mono text-xs leading-relaxed text-ink-primary">
                            {codePrev.content}
                          </pre>
                        )}
                      </div>
                    ) : (
                      att.excerpt && (
                        <pre
                          className={cn(
                            "m-0 max-h-24 overflow-hidden rounded-sm border p-2.5 font-mono text-xs leading-relaxed",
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
                  <a
                    href={att.uri.startsWith("http") ? att.uri : rawUrl}
                    target="_blank"
                    rel="noreferrer"
                    onClick={(ev) => {
                      const targetHref = att.uri.startsWith("http") ? att.uri : rawUrl;
                      if (targetHref && /^https?:\/\//i.test(targetHref) && isTauriRuntime()) {
                        ev.preventDefault();
                        void openExternalUrl(targetHref);
                      }
                    }}
                    className="inline-flex max-w-full items-center gap-1 truncate font-mono text-xs text-accent-link hover:underline"
                  >
                    <ExternalLink size={12} className="shrink-0" aria-hidden="true" />
                    <span className="truncate">{att.uri}</span>
                  </a>
                )}
              </div>
            );
          })}

          {/* Compact Collapsible Mount Control */}
          <details className="mc-disclosure rounded-sm border border-border-subtle bg-surface-subtle">
            <summary className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-medium text-ink-secondary hover:text-ink-primary">
              <ChevronRight size={14} className="mc-chevron shrink-0 text-ink-muted" aria-hidden="true" />
              <Plus size={14} className="shrink-0" aria-hidden="true" />
              <span>{locale === "zh" ? "挂载产物" : "Attach"}</span>
            </summary>

            <div className="space-y-2.5 border-t border-border-subtle bg-surface p-2.5">
              <SegmentedControl
                ariaLabel="Attachment mode"
                value={attachMode}
                onChange={setAttachMode}
                fullWidth
                size="xs"
                options={[
                  { value: "file", label: locale === "zh" ? "文件" : "File" },
                  { value: "code", label: locale === "zh" ? "源码" : "Code" },
                  { value: "repo", label: locale === "zh" ? "仓库/链接" : "Repo" },
                ]}
              />

              {attachMode === "file" ? (
                <label className="flex h-14 w-full cursor-pointer items-center justify-center gap-1.5 rounded-sm border border-dashed border-border-default bg-surface-subtle text-xs text-ink-secondary transition-colors hover:border-border-strong hover:text-ink-primary">
                  <Upload size={13} aria-hidden="true" />
                  <span>{locale === "zh" ? "上传或直接拖入画布" : "Upload file"}</span>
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
                      attachMode === "code" ? "PlaybackController.ts" : "androidx/media3"
                    }
                    className="h-7 text-xs"
                  />
                  <Input
                    value={newAttUri}
                    onChange={(e) => setNewAttUri(e.target.value)}
                    placeholder={
                      attachMode === "code"
                        ? locale === "zh"
                          ? "本地源码路径"
                          : "/path/to/file.ts"
                        : "https://github.com/owner/repo"
                    }
                    className="h-8 font-mono text-xs"
                  />
                  {attachMode === "code" && (
                    <div className="grid grid-cols-2 gap-1.5">
                      <Input
                        type="number"
                        min={1}
                        value={newLineStart}
                        onChange={(e) => setNewLineStart(e.target.value)}
                        placeholder={locale === "zh" ? "起始行" : "Start"}
                        className="h-8 font-mono text-xs"
                      />
                      <Input
                        type="number"
                        min={1}
                        value={newLineEnd}
                        onChange={(e) => setNewLineEnd(e.target.value)}
                        placeholder={locale === "zh" ? "结束行" : "End"}
                        className="h-8 font-mono text-xs"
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
                    {locale === "zh" ? "挂载" : "Mount"}
                  </Button>
                </div>
              )}
            </div>
          </details>
        </section>

        {/* Connected Relations (Human Titles — ZERO raw node IDs) */}
        <section className="space-y-2 px-4 py-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-ink-muted">
              {locale === "zh" ? "关系" : "Relations"}
            </span>
            <button
              type="button"
              onClick={() => startLinkMode(selectedNode.id)}
              className="text-xs font-medium text-accent-link hover:text-accent-link-hover cursor-pointer"
            >
              + {t.linkMode}
            </button>
          </div>

          {connectedEdges.length > 0 && (
            <ul className="m-0 flex list-none flex-col gap-1 p-0" role="list">
              {connectedEdges.map((edge) => {
                const srcId = edge.src_ref.split(":")[1];
                const dstId = edge.dst_ref.split(":")[1];
                const isOutgoing = srcId === selectedNode.id;
                const neighborId = isOutgoing ? dstId : srcId;
                const neighborTitle = nodeTitleById.get(neighborId) || neighborId;
                return (
                  <li key={edge.id}>
                    <button
                      type="button"
                      onClick={() => setSelectedNodeId(neighborId)}
                      className="flex w-full items-center justify-between gap-2 rounded-sm px-2.5 py-2 -mx-2.5 text-left transition-colors hover:bg-surface-subtle cursor-pointer"
                    >
                      <span className="truncate text-[13.5px] text-ink-primary">
                        {isOutgoing ? "→ " : "← "}
                        {neighborTitle}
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
      </div>

      {/* Full-size Image / Interactive HTML Preview Lightbox */}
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
              <SafeHtmlFrame
                client={client}
                uri={lightboxAtt.uri}
                title={lightboxAtt.title}
                className="h-[68vh] w-full rounded-sm border border-border-subtle bg-surface"
              />
            )}
          </div>
        )}
      </Dialog>
    </div>
  );
}
