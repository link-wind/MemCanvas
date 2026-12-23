import { useEffect, useMemo, useState } from "react";
import type { NodeModel, PendingApprovalItem } from "../../api/types";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import {
  countApprovalEdits, formatApprovalEditsReason, type ApprovalNodeDraftOverride,
  type ApprovalDraftEdits,
} from "../canvas/approvalPreview";

interface ApprovalReviewCardProps {
  page?: "canvas" | "agents";
  pending: PendingApprovalItem;
  nodes: NodeModel[];
  locale: Locale;
  onRespond: (approved: boolean, reason?: string, approveAllInRun?: boolean) => Promise<void>;
}

export function useApprovalReview({
  pending,
  nodes,
  locale,
  onRespond,
  page = "canvas",
}: ApprovalReviewCardProps) {
  const t = TRANSLATIONS[locale];
  const canvases = useWorkspaceStore((s) => s.canvases);
  const setHoveredNodeId = useCanvasStore((s) => s.setHoveredNodeId);
  const canvasEdits = useInspectorStore((s) => s.approvalDraftEdits);
  const setCanvasEdits = useInspectorStore((s) => s.setApprovalDraftEdits);
  const [edits, setEdits] = useState<ApprovalDraftEdits | null>(null);
  const approvalDraftEdits = page === "canvas" ? canvasEdits : edits;
  const setApprovalDraftEdits = page === "canvas" ? setCanvasEdits : setEdits;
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
  const codex = pending.name === "codex.command" || pending.name === "codex.fileChange";

  const driverApproval = codex || pending.decline_feedback !== undefined;
  const localNote = driverApproval && !pending.decline_feedback;
  const noteLabel = localNote
    ? (locale === "zh" ? "可选备注，仅保存在本地记录" : "Optional note, saved locally only")
    : (locale === "zh" ? "可选纠正说明，将随拒绝发给 Agent" : "Optional feedback sent to Agent on rejection");

  // Keyboard shortcut: Cmd/Ctrl + Enter approves immediately when reject box is closed
  useEffect(() => {
    if (driverApproval) return;
    const onKey = (e: KeyboardEvent) => {
      if (useWorkspaceStore.getState().activePage !== page) return;
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && !rejectOpen && !submitting) {
        const tag = (e.target as HTMLElement | null)?.tagName;
        if (e.defaultPrevented || (e.target as HTMLElement)?.closest?.("[contenteditable=true]") || tag === "TEXTAREA" || tag === "INPUT") return;
        e.preventDefault();
        setSubmitting(true);
        void onRespond(true, "", false).finally(() => setSubmitting(false));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [driverApproval, onRespond, page, rejectOpen, submitting]);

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
    if (codex) {
      const file = pending.name === "codex.fileChange";
      return {
        title: locale === "zh"
          ? (file ? "允许 Codex 修改文件？" : "允许 Codex 执行命令？")
          : (file ? "Allow Codex to edit files?" : "Allow Codex to run this command?"),
        subtitle: "",
      };
    }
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
  }, [codex, pending.name, args, nodeTitleById, canvases, locale]);
  return {
    driverApproval, localNote, noteLabel, pending, nodes, locale, t, canvases, setHoveredNodeId, edits, showJson, setShowJson,
    expandedReview, setExpandedReview, artifactTab, setArtifactTab, lightboxOpen, setLightboxOpen,
    expandedRow, setExpandedRow, editingRow, setEditingRow, rejectOpen, setRejectOpen, rejectReason,
    setRejectReason, submitting, activeNodeOverrides, editedCount, updateNodeOverride, resetAllEdits,
    handleReviseWithEdits, nodeTitleById, args, codex, handleAction, headerInfo,
  };
}
