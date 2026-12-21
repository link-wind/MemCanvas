import { useEffect, useMemo, useRef, useState } from "react";
import type {
  AttachmentModel, CodePreviewResponse, CodeSymbolsImpactResponse, NodeProgress, NodeZone,
} from "../../api/types";
import { cn } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useNodeDraft } from "./useNodeDraft";
import { isCanvasReadOnly, useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { PROGRESS_DOT } from "./nodeTones";

export function useNodeInspector({ embedded = false }: { embedded?: boolean }) {
  const locale = useWorkspaceStore((s) => s.locale);
  const client = useWorkspaceStore((s) => s.client);
  const gitBound = useWorkspaceStore((s) => Boolean(s.repoStatus?.bound && s.repoStatus.is_git_repo !== false));
  const workspaceDir = useWorkspaceStore((s) => s.workspace?.workspace_dir ?? "");
  const capsules = useWorkspaceStore((s) => s.capsules);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const detail = useCanvasStore((s) => s.detail);
  const replaySnapshot = useCanvasStore((s) => s.replaySnapshot);
  const lintResult = useCanvasStore((s) => s.lintResult);
  const selectedNodeId = useCanvasStore((s) => s.selectedNodeId);
  const focusTitleToken = useCanvasStore((s) => s.focusTitleToken);
  const setSelectedNodeId = useCanvasStore((s) => s.setSelectedNodeId);
  const setHoveredNodeId = useCanvasStore((s) => s.setHoveredNodeId);
  const archiveNode = useCanvasStore((s) => s.archiveNode);
  const importCapsule = useCanvasStore((s) => s.importCapsule);
  const attachNodeArtifact = useCanvasStore((s) => s.attachNodeArtifact);
  const detachNodeArtifact = useCanvasStore((s) => s.detachNodeArtifact);
  const drillIntoCanvas = useCanvasStore((s) => s.drillIntoCanvas);
  const expandCapsule = useCanvasStore((s) => s.expandCapsule);
  const toggleNodePinToContext = useCanvasStore((s) => s.toggleNodePinToContext);
  const updateNodeMetadata = useCanvasStore((s) => s.updateNodeMetadata);
  const enterSnapshotReplay = useCanvasStore((s) => s.enterSnapshotReplay);

  const resolveSourceRef = useInspectorStore((s) => s.resolveSourceRef);
  const askAgentAboutNode = useInspectorStore((s) => s.askAgentAboutNode);
  const sendNodeToCodeAgent = useInspectorStore((s) => s.sendNodeToCodeAgent);
  const agentRunning = useInspectorStore((s) => s.agentRunning);
  const uploadWorkspaceArtifact = useInspectorStore((s) => s.uploadWorkspaceArtifact);

  const t = TRANSLATIONS[locale];

  const isReplay = useCanvasStore(isCanvasReadOnly);
  const activeNodes = useMemo(
    () =>
      replaySnapshot
        ? replaySnapshot.nodes.filter((n) => n.status !== "archived")
        : detail
          ? detail.nodes.filter((n) => n.status !== "archived")
          : [],
    [replaySnapshot, detail]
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
    const edgeSource = replaySnapshot ? replaySnapshot.edges : detail?.edges;
    if (!edgeSource || !selectedNode) return [];
    const activeIds = new Set(activeNodes.map((n) => n.id));
    const seen = new Set<string>();
    return edgeSource.filter((e) => {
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
  }, [replaySnapshot, detail, activeNodes, selectedNode]);

  const { fields, state: saveState, edit, flush, retry, reload } = useNodeDraft(
    workspaceDir || null, detail?.canvas.id, detail?.canvas.working_rev ?? 0, selectedNode, isReplay
  );
  const [sourceEditing, setShowSourceField] = useState(false);
  const showSourceField = isReplay ? Boolean(selectedNode?.source_ref) : (sourceEditing || Boolean(fields?.source_ref));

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
  useEffect(() => {
    setShowSourceField(false);
    setCodePreviews({});
    setSymbolImpacts({});
    setConfirmArchive(false);
  }, [selectedNodeId]);

  useEffect(() => {
    if (focusTitleToken > 0 && titleInputRef.current) {
      titleInputRef.current.focus();
      titleInputRef.current.select();
    }
  }, [focusTitleToken]);

  if (!detail || !selectedNode || !fields) return null;
  const { kind: editKind, progress, title: editTitle, content: editContent } = fields;
  const editProgress = (progress ?? "") as NodeProgress | "";
  const editSourceRef = fields.source_ref ?? "";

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

  const zoneOptions: Array<{ value: "" | NodeZone; label: string }> = [
    { value: "", label: locale === "zh" ? "无分区" : "No Zone" },
    { value: "entry", label: locale === "zh" ? "入口 · Entry" : "Entry" },
    { value: "core", label: locale === "zh" ? "核心 · Core" : "Core" },
    { value: "external", label: locale === "zh" ? "外部 · External" : "External" },
    { value: "crosscutting", label: locale === "zh" ? "横切 · Crosscut" : "Crosscutting" },
  ];
  const currentZone: "" | NodeZone =
    typeof selectedNode.metadata.zone === "string" &&
    ["entry", "core", "external", "crosscutting"].includes(selectedNode.metadata.zone)
      ? (selectedNode.metadata.zone as NodeZone)
      : "";
  const currentExtRaw = selectedNode.metadata.extension_point;
  const hasExtensionPoint = Boolean(currentExtRaw);
  const currentExtLabel = typeof currentExtRaw === "string" ? currentExtRaw : "";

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

  return {
    embedded, locale, client, gitBound, workspaceDir, pushToast, replaySnapshot, setSelectedNodeId,
    setHoveredNodeId, archiveNode, importCapsule, attachNodeArtifact, detachNodeArtifact,
    drillIntoCanvas, expandCapsule, toggleNodePinToContext, updateNodeMetadata, enterSnapshotReplay,
    resolveSourceRef, askAgentAboutNode, sendNodeToCodeAgent, agentRunning, uploadWorkspaceArtifact, t,
    isReplay, selectedNode, isPinnedToContext, nodeTitleById, selectedCapsule, newerCapsuleAvailable,
    connectedEdges, saveState, edit, flush, retry, reload, setShowSourceField, showSourceField,
    codePreviews, loadingCodeId, symbolImpacts, loadingSymbolId, lightboxAtt, setLightboxAtt,
    attachMode, setAttachMode, newAttTitle, setNewAttTitle, newAttUri, setNewAttUri, newLineStart,
    setNewLineStart, newLineEnd, setNewLineEnd, mounting, confirmArchive, setConfirmArchive,
    upgradingCapsule, setUpgradingCapsule, titleInputRef, editKind, progress, editTitle, editContent,
    editProgress, editSourceRef, attachments, staleFindings, progressOptions, zoneOptions, currentZone,
    hasExtensionPoint, currentExtLabel, handlePreviewCode, handleInspectSymbols,
    handleRefreshCodeFingerprint, handleMountManualAttachment,
  };
}
