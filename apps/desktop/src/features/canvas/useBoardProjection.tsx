import { useReactFlow, type Node } from "@xyflow/react";
import { useCallback, useMemo, useState } from "react";
import { runCanvasViewTransition } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { capsuleIdForNode, unfoldableCapsuleIds, useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { type CanvasFlowNodeData } from "./CanvasNodeCard";
import { projectPanorama } from "./panoramaProjection";
import { parseIntraCanvasEdge } from "./edgeBundling";
import { estimateNodeDimensions, type NodeDimensions } from "./layout";

export function useBoardProjection() {
  const { screenToFlowPosition, fitView, getInternalNode } = useReactFlow();

  const locale = useWorkspaceStore((s) => s.locale);
  const canvases = useWorkspaceStore((s) => s.canvases);
  const client = useWorkspaceStore((s) => s.client);
  const showMiniMap = useWorkspaceStore((s) => s.showMiniMap);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const setRightSidebarOpen = useWorkspaceStore((s) => s.setRightSidebarOpen);
  const startDraftFromNodes = useWorkspaceStore((s) => s.startDraftFromNodes);
  const openCoordinationTask = useWorkspaceStore((s) => s.openCoordinationTask);
  const memoryPanelOpen = useWorkspaceStore(s => s.memoryPanelOpen);
  const setMemoryPanelOpen = useWorkspaceStore(s => s.setMemoryPanelOpen);
  const linked = useWorkspaceStore(s => s.deskTool === "canvas");

  const detail = useCanvasStore((s) => s.detail);
  const workspaceDir = useWorkspaceStore((s) => s.workspace?.workspace_dir);
  const applyingHistory = useCanvasStore((s) => s.isApplyingHistory);
  const lintResult = useCanvasStore((s) => s.lintResult);
  const snapshots = useCanvasStore((s) => s.snapshots);
  const replaySnapshot = useCanvasStore((s) => s.replaySnapshot);
  const loadingReplay = useCanvasStore((s) => s.loadingReplay);
  const cleanArchitectureMode = useCanvasStore((s) => s.cleanArchitectureMode);
  const selectedNodeId = useCanvasStore((s) => s.selectedNodeId);
  const nodeFocusRequest = useCanvasStore((s) => s.nodeFocusRequest);
  const expandedResult = useCanvasStore((s) => s.expandedResult);
  const impactResult = useCanvasStore((s) => s.impactResult);
  const linkSourceNodeId = useCanvasStore((s) => s.linkSourceNodeId);

  const setSelectedNodeId = useCanvasStore((s) => s.setSelectedNodeId);
  const saveViewStates = useCanvasStore((s) => s.saveViewStates);
  const createNodeAt = useCanvasStore((s) => s.createNodeAt);
  const upsertNode = useCanvasStore((s) => s.upsertNode);
  const archiveNode = useCanvasStore((s) => s.archiveNode);
  const updateNodeMetadata = useCanvasStore((s) => s.updateNodeMetadata);
  const toggleNodePinToContext = useCanvasStore((s) => s.toggleNodePinToContext);
  const compactSubcanvas = useCanvasStore((s) => s.compactSubcanvas);
  const attachNodeArtifact = useCanvasStore((s) => s.attachNodeArtifact);
  const drillIntoCanvas = useCanvasStore((s) => s.drillIntoCanvas);
  const expandCapsule = useCanvasStore((s) => s.expandCapsule);
  const clearExpandedResult = useCanvasStore((s) => s.clearExpandedResult);
  const runTraceImpact = useCanvasStore((s) => s.runTraceImpact);
  const clearImpact = useCanvasStore((s) => s.clearImpact);
  const startLinkMode = useCanvasStore((s) => s.startLinkMode);
  const cancelLinkMode = useCanvasStore((s) => s.cancelLinkMode);
  const linkEdge = useCanvasStore((s) => s.linkEdge);
  const updateEdge = useCanvasStore((s) => s.updateEdge);
  const deleteEdge = useCanvasStore((s) => s.deleteEdge);
  const enterSnapshotReplay = useCanvasStore((s) => s.enterSnapshotReplay);
  const createMilestoneSnapshot = useCanvasStore((s) => s.createMilestoneSnapshot);
  const toggleCleanArchitectureMode = useCanvasStore((s) => s.toggleCleanArchitectureMode);
  const activeCompileHighlight = useCanvasStore((s) => s.activeCompileHighlight);

  const resolveSourceRef = useInspectorStore((s) => s.resolveSourceRef);
  const askAgentAboutNode = useInspectorStore((s) => s.askAgentAboutNode);
  const setRightPanelMode = useInspectorStore((s) => s.setRightPanelMode);
  const uploadWorkspaceArtifact = useInspectorStore((s) => s.uploadWorkspaceArtifact);
  const pendingApproval = useInspectorStore((s) => s.pendingApproval);
  const approvalDraftEdits = useInspectorStore((s) => s.approvalDraftEdits);
  const approvalCanvasId = useInspectorStore((s) => s.runScope?.canvasId);

  const openQuickAddNodeModal = useModalStore((s) => s.openQuickAddNodeModal);
  const openPackModal = useModalStore((s) => s.openPackModal);
  const openShortcutsModal = useModalStore((s) => s.openShortcutsModal);

  const unfoldedIds = useCanvasStore((s) => s.unfoldedCapsuleNodeIds);
  const toggleUnfold = useCanvasStore((s) => s.toggleUnfoldCapsuleNode);
  const unfoldAll = useCanvasStore((s) => s.unfoldAllCapsules);
  const foldAll = useCanvasStore((s) => s.foldAllCapsules);
  const availableIds = useMemo(() => unfoldableCapsuleIds(detail), [detail]);
  const isReplay = replaySnapshot !== null;
  const projecting = !isReplay && unfoldedIds.length > 0;
  const readOnly = projecting || isReplay || loadingReplay;
  const openCapsule = useCallback((canvasId: string, childId?: string) => {
    void runCanvasViewTransition("in", () => drillIntoCanvas(canvasId, childId));
  }, [drillIntoCanvas]);
  const sourceEdges = useMemo(
    () => (replaySnapshot ? replaySnapshot.edges : detail ? detail.edges : []),
    [replaySnapshot, detail]
  );
  const allActiveNodes = useMemo(
    () =>
      replaySnapshot
        ? replaySnapshot.nodes.filter((n) => n.status !== "archived")
        : detail
          ? detail.nodes.filter((n) => n.status !== "archived")
          : [],
    [replaySnapshot, detail]
  );

  const canFilterArchitecture = useMemo(() => {
    let hasAuxiliary = false;
    let hasPrimary = false;
    for (const n of allActiveNodes) {
      if (n.kind === "evidence" || n.kind === "reference") hasAuxiliary = true;
      else hasPrimary = true;
      if (hasAuxiliary && hasPrimary) return true;
    }
    return false;
  }, [allActiveNodes]);

  const { activeNodes, hiddenCountsByNodeId } = useMemo(() => {
    const counts = new Map<string, { evidence: number; caveat: number }>();
    if (!cleanArchitectureMode) {
      return { activeNodes: allActiveNodes, hiddenCountsByNodeId: counts };
    }
    const nonAuxiliary = allActiveNodes.filter(
      (n) => n.kind !== "evidence" && n.kind !== "reference"
    );
    // Safety: never blank out pure research canvases composed solely of evidence/reference nodes
    if (nonAuxiliary.length === 0) {
      return { activeNodes: allActiveNodes, hiddenCountsByNodeId: counts };
    }
    const hiddenIds = new Set(
      allActiveNodes
        .filter((n) => n.kind === "evidence" || n.kind === "reference")
        .map((n) => n.id)
    );
    const visibleIds = new Set(nonAuxiliary.map((n) => n.id));
    if (detail) {
      for (const edge of sourceEdges) {
        if (edge.status !== "active") continue;
        const parsed = parseIntraCanvasEdge(detail.canvas.id, edge, new Set(allActiveNodes.map((n) => n.id)));
        if (!parsed) continue;
        let visibleId: string | null = null;
        if (hiddenIds.has(parsed.srcId) && visibleIds.has(parsed.dstId)) {
          visibleId = parsed.dstId;
        } else if (hiddenIds.has(parsed.dstId) && visibleIds.has(parsed.srcId)) {
          visibleId = parsed.srcId;
        }
        if (!visibleId) continue;
        const cur = counts.get(visibleId) ?? { evidence: 0, caveat: 0 };
        if (edge.relation === "contradicts" || edge.relation === "qualifies") {
          cur.caveat += 1;
        } else {
          cur.evidence += 1;
        }
        counts.set(visibleId, cur);
      }
    }
    return { activeNodes: nonAuxiliary, hiddenCountsByNodeId: counts };
  }, [allActiveNodes, cleanArchitectureMode, detail, sourceEdges]);

  const approvalTargetIds = useMemo(() => {
    const ids = new Set<string>();
    if (!pendingApproval || !detail || approvalCanvasId !== detail.canvas.id) return ids;
    const args = pendingApproval.args || {};
    const addMaybeId = (raw: unknown) => {
      if (typeof raw !== "string" || !raw.trim()) return;
      const trimmed = raw.trim();
      const id = trimmed.includes(":") ? trimmed.split(":")[1] : trimmed;
      if (id && !id.startsWith("$")) ids.add(id);
    };
    addMaybeId(args.node_id);
    if (Array.isArray(args.upsert_nodes)) {
      for (const item of args.upsert_nodes) {
        if (item && typeof item === "object") {
          addMaybeId((item as Record<string, unknown>).node_id);
        }
      }
    }
    if (Array.isArray(args.archive_node_ids)) {
      for (const aid of args.archive_node_ids) addMaybeId(aid);
    }
    if (Array.isArray(args.link_edges)) {
      for (const e of args.link_edges) {
        if (e && typeof e === "object") {
          addMaybeId((e as Record<string, unknown>).src);
          addMaybeId((e as Record<string, unknown>).dst);
        }
      }
    }
    if (Array.isArray(args.edges)) {
      for (const e of args.edges) {
        if (e && typeof e === "object") {
          addMaybeId((e as Record<string, unknown>).src_ref);
          addMaybeId((e as Record<string, unknown>).dst_ref);
        }
      }
    }
    return ids;
  }, [pendingApproval, approvalCanvasId, detail]);

  const t = TRANSLATIONS[locale];
  const [baseNodes, setBaseNodes] = useState<Node<CanvasFlowNodeData>[]>([]);
  const projection = useMemo(
    () => projecting ? projectPanorama(baseNodes, unfoldedIds) : null,
    [projecting, baseNodes, unfoldedIds]
  );
  // Only root boxes participate in global routing, zone guides and layout.
  const flowNodes = projection?.roots ?? baseNodes;
  const capsuleDimensions = useMemo(() => {
    const dims: Record<string, NodeDimensions> = {};
    if (!detail || isReplay) return dims;
    for (const node of activeNodes) {
      const id = capsuleIdForNode(detail, node);
      if (!id) continue;
      dims[node.id] = estimateNodeDimensions(node, detail.imported_capsule_previews?.[id],
        Boolean(detail.imported_capsules[id]?.contract.constraints?.length));
    }
    return dims;
  }, [activeNodes, detail, isReplay]);
  const [isLayoutAnimating, setIsLayoutAnimating] = useState(false);
  return {
    screenToFlowPosition, fitView, getInternalNode, locale, canvases, client, showMiniMap, pushToast,
    setRightSidebarOpen, startDraftFromNodes, openCoordinationTask, memoryPanelOpen,
    setMemoryPanelOpen, linked, detail, workspaceDir, applyingHistory, lintResult, snapshots,
    replaySnapshot, loadingReplay, cleanArchitectureMode, selectedNodeId, nodeFocusRequest,
    expandedResult, impactResult, linkSourceNodeId, setSelectedNodeId, saveViewStates, createNodeAt,
    upsertNode, archiveNode, updateNodeMetadata, toggleNodePinToContext, compactSubcanvas,
    attachNodeArtifact, expandCapsule, clearExpandedResult, runTraceImpact, clearImpact, startLinkMode,
    cancelLinkMode, linkEdge, updateEdge, deleteEdge, enterSnapshotReplay, createMilestoneSnapshot,
    toggleCleanArchitectureMode, activeCompileHighlight, resolveSourceRef, askAgentAboutNode,
    setRightPanelMode, uploadWorkspaceArtifact, pendingApproval, approvalDraftEdits, approvalCanvasId,
    openQuickAddNodeModal, openPackModal, openShortcutsModal, unfoldedIds, toggleUnfold, unfoldAll,
    foldAll, availableIds, isReplay, projecting, readOnly, openCapsule, sourceEdges, allActiveNodes,
    canFilterArchitecture, activeNodes, hiddenCountsByNodeId, approvalTargetIds, t, setBaseNodes,
    projection, flowNodes, capsuleDimensions, isLayoutAnimating, setIsLayoutAnimating,
  };
}
