import {
  Background,
  BackgroundVariant,
  ConnectionMode,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  ViewportPortal,
  useReactFlow,
  useNodesInitialized,
  type Connection,
  type Edge,
  type Node,
  type NodeChange,
  applyNodeChanges,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  BookOpen,
  Bot,
  CheckCircle2,
  FolderArchive,
  Layers,
  LayoutGrid,
  Link2,
  Maximize2,
  Pin,
  SlidersHorizontal,
  Trash2,
  Upload,
  Zap,
} from "lucide-react";
import { motion } from "motion/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { EdgeRelation, NodeKind, NodeProgress, NodeZone } from "../../api/types";
import {
  FAST_TRANSITION,
  hasOpenModalOrMenu,
  isEditableTarget,
  isImeComposing,
  runCanvasViewTransition,
  SPRING_SNAPPY,
} from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { capsuleIdForNode, unfoldableCapsuleIds, useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { deriveApprovalGhostPreview } from "./approvalPreview";
import { CanvasBatchToolbar } from "./CanvasBatchToolbar";
import { CanvasBottomDock } from "./CanvasBottomDock";
import { CanvasContextMenu, type ContextMenuItem } from "./CanvasContextMenu";
import {
  CanvasNodeCard,
  type CanvasFlowNodeData,
  type NodeApprovalState,
  type NodeCompileState,
  type NodeImpactRole,
  type ReplayDiffStatus,
} from "./CanvasNodeCard";
import { CanvasTimelineBar } from "./CanvasTimelineBar";
import { EdgeRelationPopover } from "./EdgeRelationPopover";
import { ExpandCapsuleDrawer } from "./ExpandCapsuleDrawer";
import { ImpactRippleBanner } from "./ImpactRippleBanner";
import { panoramaZone, projectPanorama, rootDimensions } from "./panoramaProjection";
import { SubsystemChildNode, SubsystemGroupNode } from "./SubsystemNodes";
import { CanvasEdgeRoutingContext, SmartAvoidEdge, summarizeEdgeRationale, type NodeBox } from "./SmartAvoidEdge";
import { bundleCanvasEdges, parseIntraCanvasEdge, undirectedPairKey } from "./edgeBundling";
import {
  computeArchitecturalZones,
  computeAutoLayout,
  computeBlueprintZoneFrames,
  estimateNodeDimensions,
  getNodeZone,
  isOverviewRootNode,
  isStructuralNode,
  type NodeDimensions,
} from "./layout";

const SECONDARY_RELATIONS = new Set<EdgeRelation>(["implements", "references", "cites"]);

const EDGE_STYLE_MAP: Record<
  EdgeRelation,
  {
    stroke: string;
    labelInk: string;
    labelBg: string;
    dasharray?: string;
    marker?: MarkerType;
    animated?: boolean;
  }
> = {
  contradicts: {
    stroke: "var(--color-edge-contradicts)",
    labelInk: "var(--color-danger-ink)",
    labelBg: "var(--color-danger-bg)",
    dasharray: "5 3",
    marker: MarkerType.ArrowClosed,
    animated: true,
  },
  qualifies: {
    stroke: "var(--color-edge-qualifies)",
    labelInk: "var(--color-warning-ink)",
    labelBg: "var(--color-warning-bg)",
    dasharray: "6 3",
    marker: MarkerType.Arrow,
  },
  supports: {
    stroke: "var(--color-edge-supports)",
    labelInk: "var(--color-success-ink)",
    labelBg: "var(--color-success-bg)",
    marker: MarkerType.ArrowClosed,
  },
  supersedes: {
    stroke: "var(--color-edge-supersedes)",
    labelInk: "var(--color-warning-ink)",
    labelBg: "var(--color-warning-bg)",
    dasharray: "8 3 2 3",
    marker: MarkerType.ArrowClosed,
  },
  depends_on: {
    stroke: "var(--color-edge-depends)",
    labelInk: "var(--color-capsule-ink)",
    labelBg: "var(--color-capsule-bg)",
    marker: MarkerType.ArrowClosed,
  },
  implements: {
    stroke: "var(--color-edge-implements)",
    labelInk: "var(--color-artifact-ink)",
    labelBg: "var(--color-artifact-bg)",
    dasharray: "8 3",
    marker: MarkerType.ArrowClosed,
  },
  references: {
    stroke: "var(--color-edge-references)",
    labelInk: "var(--color-ink-secondary)",
    labelBg: "var(--color-surface-subtle)",
    dasharray: "4 3",
    marker: MarkerType.Arrow,
  },
  cites: {
    stroke: "var(--color-edge-cites)",
    labelInk: "var(--color-ink-secondary)",
    labelBg: "var(--color-surface-subtle)",
    dasharray: "2 3",
    marker: MarkerType.Arrow,
  },
};

const MINIMAP_NODE_COLOR: Record<NodeKind, string> = {
  capsule: "var(--color-capsule-accent)",
  module: "var(--color-module-accent)",
  artifact: "var(--color-artifact-accent)",
  reference: "var(--color-reference-accent)",
  evidence: "var(--color-evidence-accent)",
  claim: "var(--color-claim-accent)",
  decision: "var(--color-decision-accent)",
  question: "var(--color-question-accent)",
};

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

const BLUEPRINT_ZONE_META: Record<
  NodeZone,
  {
    zh: string;
    zhSub: string;
    en: string;
    enSub: string;
    boxClass: string;
    inkClass: string;
    dotClass: string;
    dividerClass: string;
    foundation?: boolean;
  }
> = {
  entry: {
    zh: "入口与交互",
    zhSub: "界面 · 渠道 · 交互入口",
    en: "Entry",
    enSub: "UI · Channels · Endpoints",
    boxClass: "border-zone-entry-border bg-zone-entry-bg",
    inkClass: "text-zone-entry-ink",
    dotClass: "bg-zone-entry-accent",
    dividerClass: "border-zone-entry-border/80",
  },
  core: {
    zh: "核心架构域",
    zhSub: "主链路 · 编排 · 子系统胶囊",
    en: "Core Domain",
    enSub: "Orchestration · Capsules",
    boxClass: "border-zone-core-border bg-zone-core-bg",
    inkClass: "text-zone-core-ink",
    dotClass: "bg-zone-core-accent",
    dividerClass: "border-zone-core-border/80",
  },
  external: {
    zh: "外部源与服务",
    zhSub: "业务系统 · 模型 · 外部存储",
    en: "External Systems",
    enSub: "APIs · Models · Storage",
    boxClass: "border-zone-external-border bg-zone-external-bg",
    inkClass: "text-zone-external-ink",
    dotClass: "bg-zone-external-accent",
    dividerClass: "border-zone-external-border/80",
  },
  crosscutting: {
    zh: "横向工程基座",
    zhSub: "安全审批 · 观测追踪 · 质量门禁",
    en: "Cross-Cutting Baseline",
    enSub: "Security · Observability · Quality Gates",
    boxClass: "border-zone-cross-border border-t-2 border-t-zone-cross-accent bg-zone-cross-bg",
    inkClass: "text-zone-cross-ink",
    dotClass: "bg-zone-cross-accent",
    dividerClass: "border-zone-cross-border/80",
    foundation: true,
  },
};

const nodeTypes = { memNode: CanvasNodeCard, subsystemGroup: SubsystemGroupNode, subsystemChild: SubsystemChildNode };
const edgeTypes = { smartAvoid: SmartAvoidEdge };
const MULTI_SELECT_KEYS = ["Meta", "Control", "Shift"];
const PRO_OPTIONS = { hideAttribution: true };

function CanvasBoardInner() {
  const { screenToFlowPosition, fitView, getInternalNode } = useReactFlow();

  const locale = useWorkspaceStore((s) => s.locale);
  const canvases = useWorkspaceStore((s) => s.canvases);
  const client = useWorkspaceStore((s) => s.client);
  const showMiniMap = useWorkspaceStore((s) => s.showMiniMap);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const setRightSidebarOpen = useWorkspaceStore((s) => s.setRightSidebarOpen);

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
  const layoutAnimationTimer = useRef<number | undefined>(undefined);
  const layoutScope = useRef(0);
  useEffect(() => {
    setIsLayoutAnimating(false);
    return () => {
      layoutScope.current += 1;
      window.clearTimeout(layoutAnimationTimer.current);
    };
  }, [detail?.canvas.id, workspaceDir, projecting]);
  const nodesInitialized = useNodesInitialized();
  const scopeKey = projecting ? JSON.stringify(unfoldedIds) : "";
  const fittedScope = useRef("");
  useEffect(() => {
    if (fittedScope.current === scopeKey || !nodesInitialized || !flowNodes.length) return;
    const frame = window.requestAnimationFrame(() => {
      fittedScope.current = scopeKey;
      void fitView({
        padding: { top: "108px", right: "48px", bottom: "96px", left: "48px" },
        maxZoom: 1,
        duration: prefersReducedMotion() ? 0 : 220,
      });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [scopeKey, nodesInitialized, flowNodes, fitView]);
  const lastNodeFocus = useRef<typeof nodeFocusRequest>(null);
  const hasFocusTarget = flowNodes.some((node) => node.id === nodeFocusRequest?.nodeId);
  useEffect(() => {
    if (
      !nodeFocusRequest ||
      !hasFocusTarget ||
      !nodesInitialized ||
      lastNodeFocus.current === nodeFocusRequest
    ) {
      return;
    }
    let cancelled = false;
    const frame = window.requestAnimationFrame(() => {
      if (cancelled) return;
      const internal = getInternalNode(nodeFocusRequest.nodeId);
      if (!internal?.measured?.width || !internal?.measured?.height) return;
      void fitView({
        nodes: [{ id: nodeFocusRequest.nodeId }],
        maxZoom: 1,
        duration: prefersReducedMotion() ? 0 : 220,
      }).then((fitted) => {
        if (!cancelled && fitted) {
          lastNodeFocus.current = nodeFocusRequest;
        }
      });
    });
    return () => {
      cancelled = true;
      window.cancelAnimationFrame(frame);
    };
  }, [fitView, getInternalNode, hasFocusTarget, nodesInitialized, nodeFocusRequest, flowNodes]);
  const [pendingLink, setPendingLink] = useState<{ src: string; dst: string; anchor?: { x: number; y: number } | null } | null>(null);
  const [editingEdgeId, setEditingEdgeId] = useState<string | null>(null);
  const [edgeAnchor, setEdgeAnchor] = useState<{ x: number; y: number } | null>(null);
  const [isConnecting, setIsConnecting] = useState(false);
  const [multiSelectedIds, setMultiSelectedIds] = useState<string[]>([]);
  const [contextMenu, setContextMenu] = useState<
    | { kind: "node"; nodeId: string; x: number; y: number }
    | { kind: "pane"; x: number; y: number; flowPos: { x: number; y: number } }
    | null
  >(null);
  const [canvasDragOver, setCanvasDragOver] = useState(false);
  const viewportRef = useRef<HTMLDivElement | null>(null);
  const lastPointerRef = useRef<{ x: number; y: number } | null>(null);
  const dragStartPositions = useRef(new Map<string, { x: number; y: number }>());
  const autoPosCacheRef = useRef<Map<string, { x: number; y: number }>>(new Map());
  const lastAutoLaidOutSigRef = useRef<string | null>(null);
  const lastPaneClickRef = useRef<{ time: number; x: number; y: number }>({ time: 0, x: 0, y: 0 });

  const clearMultiSelection = useCallback(() => {
    setMultiSelectedIds((prev) => (prev.length === 0 ? prev : []));
  }, []);

  const handleSelectionChange = useCallback(
    ({ nodes: selNodes }: { nodes: Node[] }) => {
      const next = selNodes.length > 1 ? selNodes.map((n) => n.id).sort() : [];
      setMultiSelectedIds((prev) =>
        prev.length === next.length && prev.every((id, idx) => id === next[idx]) ? prev : next
      );
    },
    []
  );

  const clientToViewportPoint = useCallback((clientPt?: { x: number; y: number } | null) => {
    if (!clientPt || !viewportRef.current) return null;
    const rect = viewportRef.current.getBoundingClientRect();
    return { x: clientPt.x - rect.left, y: clientPt.y - rect.top };
  }, []);

  useEffect(() => {
    setEditingEdgeId(null);
    setEdgeAnchor(null);
    setPendingLink(null);
    clearMultiSelection();
    setContextMenu(null);
    autoPosCacheRef.current.clear();
    dragStartPositions.current.clear();
    lastAutoLaidOutSigRef.current = null;
  }, [detail?.canvas.id, clearMultiSelection]);

  useEffect(() => {
    if (readOnly) {
      setPendingLink(null);
      setEditingEdgeId(null);
      setEdgeAnchor(null);
      clearMultiSelection();
      setContextMenu(null);
    }
  }, [readOnly, clearMultiSelection]);

  const topologySig = useMemo(() => {
    if (!detail) return "";
    const nodeSig = activeNodes
      .map((n) => `${n.id}:${n.kind}:${getNodeZone(n) ?? ""}:${isOverviewRootNode(n) ? 1 : 0}:${capsuleDimensions[n.id]?.height ?? ""}`)
      .sort()
      .join(",");
    const edgeSig = sourceEdges
      .filter((e) => e.status !== "archived")
      .map((e) => `${e.src_ref}->${e.dst_ref}:${e.relation}`)
      .sort()
      .join(",");
    return `${detail.canvas.id}|${replaySnapshot ? `v${replaySnapshot.version}` : "HEAD"}|${nodeSig}|${edgeSig}`;
  }, [detail, activeNodes, sourceEdges, replaySnapshot, capsuleDimensions]);

  const handleDropFileOnNode = useCallback(
    async (nodeId: string, file: File) => {
      const uploaded = await uploadWorkspaceArtifact(file);
      if (!uploaded) return;
      const attached = await attachNodeArtifact(nodeId, {
        type: uploaded.type,
        title: uploaded.title,
        uri: uploaded.uri,
        mime_type: uploaded.mime_type,
        sha256: uploaded.sha256,
      });
      if (attached) {
        setSelectedNodeId(nodeId);
        setRightPanelMode("auto");
        setRightSidebarOpen(true);
      }
    },
    [uploadWorkspaceArtifact, attachNodeArtifact, setSelectedNodeId, setRightPanelMode, setRightSidebarOpen]
  );

  useEffect(() => {
    if (!detail) {
      setBaseNodes([]);
      return;
    }
    let cancelled = false;
    const viewMap = new Map(detail.view_states.map((v) => [v.node_id, v]));
    const missingNodes = activeNodes.filter(
      (n) => !viewMap.has(n.id) && !autoPosCacheRef.current.has(n.id)
    );
    const hasUnpinned = activeNodes.some((n) => !viewMap.get(n.id)?.pinned_by_user);
    const prevSig = lastAutoLaidOutSigRef.current;
    const isInitialLoad = prevSig === null || !prevSig.startsWith(`${detail.canvas.id}|`);
    const topologyChanged = Boolean(topologySig) && prevSig !== topologySig;

    if (applyingHistory) {
      lastAutoLaidOutSigRef.current = topologySig;
    }

    const shouldAutoLayout =
      !projecting && !loadingReplay && !applyingHistory &&
      activeNodes.length > 0 &&
      (missingNodes.length > 0 || (!isReplay && topologyChanged && hasUnpinned));

    if (!shouldAutoLayout && !applyingHistory && !projecting && !loadingReplay) {
      lastAutoLaidOutSigRef.current = topologySig;
    }

    const impactHits = new Set(impactResult?.affected_node_ids ?? []);
    const impactSources = new Set(impactResult?.source_node_ids ??
      (impactResult?.source_node_id ? [impactResult.source_node_id] : []));
    const staleSet = new Set(lintResult?.stale_artifact_node_ids ?? []);
    const replayAdded = new Set(replaySnapshot?.diff.added_node_ids ?? []);
    const replayModified = new Set(replaySnapshot?.diff.modified_node_ids ?? []);

    const buildNodes = async () => {
      let autoPos: Record<string, { x: number; y: number }> = {};
      let persistedAny = false;
      if (shouldAutoLayout) {
        try {
          autoPos = await computeAutoLayout(
            detail.canvas.id,
            activeNodes,
            sourceEdges,
            detail.view_states,
            false,
            capsuleDimensions
          );
        } catch (error) {
          if (!cancelled) console.warn("Canvas auto-layout failed", error);
        }
        if (cancelled) return;
      }

      const { detail: latestDetail, isApplyingHistory } = useCanvasStore.getState();
      if (!isReplay && shouldAutoLayout && (
        latestDetail?.canvas.id !== detail.canvas.id ||
        latestDetail.canvas.working_rev !== detail.canvas.working_rev ||
        isApplyingHistory
      )) return;
      const latestViewStates =
        latestDetail?.canvas.id === detail.canvas.id ? latestDetail.view_states : detail.view_states;
      const latestViewMap = new Map(latestViewStates.map((v) => [v.node_id, v]));

      if (!isReplay && shouldAutoLayout && Object.keys(autoPos).length > 0) {
        lastAutoLaidOutSigRef.current = topologySig;
        const toPersist: Array<{
          node_id: string;
          x: number;
          y: number;
          pinned_by_user: boolean;
        }> = [];
        for (const n of activeNodes) {
          const vs = latestViewMap.get(n.id);
          if (vs?.pinned_by_user) continue;
          const pt = autoPos[n.id];
          if (!pt) continue;
          const shifted = !vs || pt.x !== vs.x || pt.y !== vs.y;
          if (shifted) {
            autoPosCacheRef.current.set(n.id, pt);
            toPersist.push({
              node_id: n.id,
              x: pt.x,
              y: pt.y,
              pinned_by_user: false,
            });
          }
        }
        if (toPersist.length > 0) {
          persistedAny = true;
          void saveViewStates(toPersist, { recordHistory: false, onlyUnpinned: true });
        }
      }
      if (cancelled) return;

      const built: Node<CanvasFlowNodeData>[] = activeNodes.map((n, idx) => {
        const vs = latestViewMap.get(n.id);
        const autoPt = !vs?.pinned_by_user ? autoPos[n.id] : undefined;
        const cached = autoPosCacheRef.current.get(n.id);
        const pos = vs
          ? isReplay
            ? { x: vs.x, y: vs.y }
            : autoPt || { x: vs.x, y: vs.y }
          : autoPt || cached || { x: 60 + (idx % 3) * 320, y: 60 + Math.floor(idx / 3) * 220 };
        const capId = capsuleIdForNode(detail, n);
        const importedCapsule = capId ? detail.imported_capsules[capId] : undefined;
        const capsuleSourceTitle = importedCapsule
          ? canvases.find((c) => c.id === importedCapsule.source_canvas_id)?.title
          : undefined;

        let impactRole: NodeImpactRole = "none";
        if (!isReplay && impactResult && impactResult.source_node_id) {
          if (impactSources.has(n.id)) impactRole = "source";
          else if (impactHits.has(n.id)) impactRole = "hit";
          else impactRole = "dimmed";
        }

        let compileState: NodeCompileState | undefined;
        if (!isReplay && activeCompileHighlight && activeCompileHighlight.canvasId === detail.canvas.id) {
          if (activeCompileHighlight.hintCapsuleNodeIds.includes(n.id)) {
            compileState = "hint";
          } else if (activeCompileHighlight.includedIds.includes(n.id)) {
            compileState = "included";
          } else if (activeCompileHighlight.omittedIds.includes(n.id)) {
            compileState = "omitted";
          }
        }

        const replayDiffStatus: ReplayDiffStatus = replayAdded.has(n.id)
          ? "added"
          : replayModified.has(n.id)
            ? "modified"
            : "existing";
        const hiddenCounts = hiddenCountsByNodeId.get(n.id);

        const isMulti = multiSelectedIds.length > 1;
        const isNodeSelected = isMulti
          ? multiSelectedIds.includes(n.id)
          : n.id === selectedNodeId;

        return {
          id: n.id,
          type: "memNode",
          position: pos,
          selected: isNodeSelected,
          data: {
            node: n,
            capsule: importedCapsule,
            capsulePreview: !isReplay && capId ? detail.imported_capsule_previews?.[capId] : undefined,
            onToggleUnfoldCapsule: availableIds.includes(n.id) ? toggleUnfold : undefined,
            onOpenCapsuleChildNode: openCapsule,
            onOpenCapsule: openCapsule,
            capsuleSourceTitle,
            isApprovalTarget: !isReplay && approvalTargetIds.has(n.id),
            impactRole,
            compileState,
            isStale: !isReplay && staleSet.has(n.id),
            isLinkSource: !isReplay && linkSourceNodeId === n.id,
            isLinkTarget: !isReplay && Boolean(linkSourceNodeId) && linkSourceNodeId !== n.id,
            isMultiSelected: isMulti,
            isPinnedToContext: Boolean(vs?.pinned_to_context),
            replayMode: isReplay,
            replayDiffStatus,
            highlightExtensionPoints: true,
            dimPlannedNodes: true,
            hiddenEvidenceCount: hiddenCounts?.evidence ?? 0,
            hiddenCaveatCount: hiddenCounts?.caveat ?? 0,
            locale,
            resolveArtifactUrl: client ? (uri) => client.artifactRawUrl(uri) : undefined,
            onExpandCapsule: projecting ? undefined : (cid) => void expandCapsule(cid),
            onOpenSourceRef: (ref) => void resolveSourceRef(ref),
            onInspectNode: (nid) => {
              setSelectedNodeId(nid);
              setRightPanelMode("auto");
              setRightSidebarOpen(true);
            },
            onStartLinkFromNode: readOnly ? undefined : (nid) => startLinkMode(nid),
            onAskAgentAboutNode: (title, nid) => {
              askAgentAboutNode(title, nid);
              setRightSidebarOpen(true);
            },
            onTraceImpactNode: readOnly ? undefined : (nid) => void runTraceImpact(nid),
            onTogglePinNode: readOnly ? undefined : (nid) => void toggleNodePinToContext(nid),
            onArchiveNode: readOnly
              ? undefined
              : (nid) => {
                  void archiveNode(nid).then((ok) => {
                    if (ok) {
                      pushToast(
                        locale === "zh" ? "已归档节点（⌘Z 可撤销）" : "Node archived (⌘Z to undo)",
                        "info"
                      );
                    }
                  });
                },
            onDropFileOnNode: readOnly ? undefined : (nid, file) => void handleDropFileOnNode(nid, file),
          },
        };
      });
      setBaseNodes(built);
      if (persistedAny && isInitialLoad) {
        window.requestAnimationFrame(() => {
          const current = useCanvasStore.getState();
          if (current.activeCanvasId !== detail.canvas.id || current.nodeFocusRequest) return;
          void fitView({
            padding: { top: "64px", right: "48px", bottom: "96px", left: "48px" },
            maxZoom: 1,
            duration: prefersReducedMotion() ? 0 : 180,
          });
        });
      }
    };
    void buildNodes();
    return () => {
      cancelled = true;
    };
  }, [
    detail,
    activeNodes,
    sourceEdges,
    replaySnapshot,
    isReplay,
    hiddenCountsByNodeId,
    capsuleDimensions,
    projecting,
    loadingReplay,
    readOnly,
    toggleUnfold,
    availableIds,
    openCapsule,
    topologySig,
    applyingHistory,
    approvalTargetIds,
    lintResult,
    client,
    canvases,
    locale,
    selectedNodeId,
    multiSelectedIds,
    impactResult,
    activeCompileHighlight,
    linkSourceNodeId,
    expandCapsule,
    resolveSourceRef,
    askAgentAboutNode,
    startLinkMode,
    runTraceImpact,
    toggleNodePinToContext,
    archiveNode,
    pushToast,
    setSelectedNodeId,
    setRightPanelMode,
    setRightSidebarOpen,
    handleDropFileOnNode,
    saveViewStates,
    fitView,
  ]);

  const blueprintZones = useMemo(() => {
    if (flowNodes.length === 0) return [];
    const boxes = flowNodes.map((fn) => {
      const node = fn.data.node;
      return {
        zone: projecting ? panoramaZone(fn) : getNodeZone(node),
        x: fn.position.x,
        y: fn.position.y,
        ...rootDimensions(fn),
      };
    });
    return computeBlueprintZoneFrames(boxes);
  }, [flowNodes, projecting]);

  const zoneGuide = useMemo(() => {
    if (blueprintZones.length > 0 || flowNodes.length < 2) return null;
    const boxes = flowNodes.map((fn) => {
      const node = fn.data.node;
      return {
        id: fn.id,
        kind: node.kind,
        x: fn.position.x,
        y: fn.position.y,
        ...rootDimensions(fn),
      };
    });
    return computeArchitecturalZones(boxes);
  }, [blueprintZones.length, flowNodes]);

  const handleSelectEdge = useCallback(
    (edgeId: string, clientPt?: { x: number; y: number }) => {
      setPendingLink(null);
      cancelLinkMode();
      setContextMenu(null);
      setEdgeAnchor(clientToViewportPoint(clientPt ?? lastPointerRef.current));
      setEditingEdgeId(edgeId);
    },
    [cancelLinkMode, clientToViewportPoint]
  );

  // Stage 1 (Topology & Styling): depends ONLY on graph semantics, never recomputed during node drag.
  const edgeTopology = useMemo(() => {
    if (!detail) return null;
    const nodeById = new Map(activeNodes.map((n) => [n.id, n]));
    const validIds = new Set(activeNodes.map((n) => n.id));
    const impactEdgeIds = new Set(impactResult?.affected_edge_ids ?? []);
    const hasImpact = !isReplay && Boolean(impactResult);
    const bundled = bundleCanvasEdges(detail.canvas.id, sourceEdges, validIds);
    const focusedNodeId = hasImpact ? null : selectedNodeId;
    const dense = bundled.length >= 12;
    const reducedMotion = prefersReducedMotion();

    const items = bundled
      .map((bundle) => {
        const srcNode = nodeById.get(bundle.source);
        const dstNode = nodeById.get(bundle.target);
        if (!srcNode || !dstNode) return null;
        const primaryRel = bundle.primary.relation;
        const cfg = EDGE_STYLE_MAP[primaryRel] || EDGE_STYLE_MAP.cites;
        const isImpactEdge =
          hasImpact && bundle.items.some((item) => impactEdgeIds.has(item.edge.id));
        const incident = bundle.source === focusedNodeId || bundle.target === focusedNodeId;
        const dimEdge = hasImpact ? !isImpactEdge : Boolean(focusedNodeId) && !incident;
        const strokeWidth = primaryRel === "contradicts" || isImpactEdge ? 1.85 : 1.35;
        let opacity = 0.9;
        if (hasImpact) {
          opacity = isImpactEdge ? 0.9 : 0.2;
        } else if (focusedNodeId) {
          opacity = incident ? 1 : 0.16;
        } else if (dense) {
          // A merged wire still carries a backbone relation even if its primary is secondary.
          opacity = bundle.items.every(({ edge }) => SECONDARY_RELATIONS.has(edge.relation)) ? 0.55 : 0.88;
        }
        const labelItems = bundle.items.map((item) => {
          const itemCfg = EDGE_STYLE_MAP[item.edge.relation] || EDGE_STYLE_MAP.cites;
          return {
            edgeId: item.edge.id,
            text: t.edgeRelations[item.edge.relation] || item.edge.relation,
            ink: itemCfg.labelInk,
            bg: itemCfg.labelBg,
            direction: item.direction,
          };
        });
        const persistentLabel =
          bundle.items.length > 1 ||
          primaryRel === "contradicts" ||
          primaryRel === "qualifies" ||
          primaryRel === "supersedes";
        const phrase = persistentLabel ? "" : summarizeEdgeRationale(bundle.primary.rationale);
        const relation = labelItems.map((item) => item.text).join(" · ");
        const markerType = cfg.marker ?? MarkerType.ArrowClosed;
        const strokeColor = isImpactEdge ? "var(--color-impact-hit-border)" : cfg.stroke;
        return {
          bundle,
          srcNode,
          dstNode,
          cfg,
          isImpactEdge,
          dimEdge,
          labelItems,
          labelText: phrase ? `${relation} · ${phrase}` : relation,
          showLabel: persistentLabel || incident,
          animated: !reducedMotion && (Boolean(cfg.animated) || isImpactEdge),
          markerStart: bundle.bidirectional
            ? { type: markerType, width: 14, height: 14, color: strokeColor }
            : undefined,
          markerEnd: { type: markerType, width: 14, height: 14, color: strokeColor },
          style: {
            stroke: strokeColor,
            strokeWidth: incident ? Math.max(strokeWidth, 2) : strokeWidth,
            strokeDasharray: cfg.dasharray,
            opacity,
          },
        };
      })
      .filter((x): x is NonNullable<typeof x> => x !== null);

    return { items };
  }, [detail, activeNodes, sourceEdges, isReplay, impactResult, selectedNodeId, t]);

  const anyDragging = useMemo(() => flowNodes.some((n) => n.dragging), [flowNodes]);
  const lastPlacedEdgesRef = useRef<{ topology: typeof edgeTopology; edges: Edge[] }>({
    topology: null,
    edges: [],
  });

  // Stage 2 (Geometric Handle Placement): frozen during active drag for 60fps large-graph dragging,
  // recalculated cleanly once on drag end or topology update.
  const flowEdges: Edge[] = useMemo(() => {
    if (!edgeTopology) return [];
    if (anyDragging && lastPlacedEdgesRef.current.topology === edgeTopology) {
      return lastPlacedEdgesRef.current.edges;
    }

    const boxById = new Map<
      string,
      { x: number; y: number; width: number; height: number; cx: number; cy: number }
    >();
    for (const fn of flowNodes) {
      const { width, height } = rootDimensions(fn);
      boxById.set(fn.id, {
        x: fn.position.x,
        y: fn.position.y,
        width,
        height,
        cx: fn.position.x + width / 2,
        cy: fn.position.y + height / 2,
      });
    }

    const placedBundles: Array<{
      item: (typeof edgeTopology.items)[number];
      sourceHandle: string;
      targetHandle: string;
      isHorizontal: boolean;
      canUseBezier: boolean;
    }> = [];

    for (const item of edgeTopology.items) {
      const { bundle, srcNode, dstNode } = item;
      const srcBox = boxById.get(bundle.source);
      const dstBox = boxById.get(bundle.target);
      let sourceHandle = "bottom-src";
      let targetHandle = "top-tgt";
      let isHorizontal = false;
      let canUseBezier = false;

      if (srcBox && dstBox) {
        const srcZone = getNodeZone(srcNode);
        const dstZone = getNodeZone(dstNode);
        const crossBlueprintCol =
          Boolean(srcZone && dstZone && srcZone !== dstZone) &&
          srcZone !== "crosscutting" &&
          dstZone !== "crosscutting";
        const crossZone = crossBlueprintCol || isStructuralNode(srcNode) !== isStructuralNode(dstNode);
        const hGap = Math.max(
          dstBox.x - (srcBox.x + srcBox.width),
          srcBox.x - (dstBox.x + dstBox.width)
        );
        const sameRow =
          hGap >= 56 &&
          Math.abs(dstBox.cy - srcBox.cy) < Math.min(srcBox.height, dstBox.height) * 0.75;
        isHorizontal = (crossZone && hGap >= 36) || sameRow;

        if (isHorizontal) {
          const goingRight = dstBox.cx >= srcBox.cx;
          sourceHandle = goingRight ? "right-src" : "left-src";
          targetHandle = goingRight ? "left-tgt" : "right-tgt";

          const skipsCore =
            (srcZone === "entry" && dstZone === "external") ||
            (srcZone === "external" && dstZone === "entry");
          // A horizontal Bézier stays inside the rectangle spanned by its two ports.
          const left = goingRight ? srcBox : dstBox;
          const right = goingRight ? dstBox : srcBox;
          const top = Math.min(left.cy, right.cy);
          const bottom = Math.max(left.cy, right.cy);
          canUseBezier = !skipsCore;
          if (canUseBezier) {
            for (const box of boxById.values()) {
              if (box === left || box === right) continue;
              if (box.x < right.x && box.x + box.width > left.x + left.width &&
                  box.y <= bottom && box.y + box.height >= top) {
                canUseBezier = false;
                break;
              }
            }
          }
        } else {
          const goingUp = srcBox.cy > dstBox.cy + 20;
          sourceHandle = goingUp ? "top-src" : "bottom-src";
          targetHandle = goingUp ? "bottom-tgt" : "top-tgt";
        }
      }

      placedBundles.push({ item, sourceHandle, targetHandle, isHorizontal, canUseBezier });
    }

    // Group outgoing & incoming bundled wires per (node, handle) so lanes stagger cleanly.
    const outgoingGroups = new Map<string, Array<{ eId: string; sortCoord: number }>>();
    const incomingGroups = new Map<string, Array<{ eId: string; sortCoord: number }>>();
    for (const placed of placedBundles) {
      const { bundle } = placed.item;
      const srcBox = boxById.get(bundle.source);
      const dstBox = boxById.get(bundle.target);
      const outKey = `${bundle.source}:${placed.sourceHandle}`;
      const outList = outgoingGroups.get(outKey) ?? [];
      outList.push({
        eId: bundle.id,
        sortCoord: placed.isHorizontal ? (dstBox?.cy ?? 0) : (dstBox?.cx ?? 0),
      });
      outgoingGroups.set(outKey, outList);

      const inKey = `${bundle.target}:${placed.targetHandle}`;
      const inList = incomingGroups.get(inKey) ?? [];
      inList.push({
        eId: bundle.id,
        sortCoord: placed.isHorizontal ? (srcBox?.cy ?? 0) : (srcBox?.cx ?? 0),
      });
      incomingGroups.set(inKey, inList);
    }

    const laneMeta = new Map<string, { laneIndex: number; laneCount: number }>();
    for (const group of outgoingGroups.values()) {
      group.sort((a, b) => a.sortCoord - b.sortCoord);
      group.forEach((entry, idx) => {
        laneMeta.set(entry.eId, { laneIndex: idx, laneCount: group.length });
      });
    }
    for (const group of incomingGroups.values()) {
      if (group.length <= 1) continue;
      group.sort((a, b) => a.sortCoord - b.sortCoord);
      group.forEach((entry, idx) => {
        const cur = laneMeta.get(entry.eId);
        if (!cur || group.length > cur.laneCount) {
          laneMeta.set(entry.eId, { laneIndex: idx, laneCount: group.length });
        }
      });
    }

    const result: Edge[] = placedBundles.map(({ item, sourceHandle, targetHandle, canUseBezier }) => {
      const lane = laneMeta.get(item.bundle.id) ?? { laneIndex: 0, laneCount: 1 };
      return {
        id: item.bundle.id,
        type: "smartAvoid",
        source: item.bundle.source,
        target: item.bundle.target,
        sourceHandle,
        targetHandle,
        animated: item.animated,
        markerStart: item.markerStart,
        markerEnd: item.markerEnd,
        style: item.style,
        data: {
          labelText: item.labelText,
          labelInk: item.cfg.labelInk,
          labelBg: item.cfg.labelBg,
          labelItems: item.labelItems,
          bidirectional: item.bundle.bidirectional,
          dimmed: item.dimEdge,
          laneIndex: lane.laneIndex,
          laneCount: lane.laneCount,
          curveMode: canUseBezier && lane.laneCount === 1 ? "bezier" : "ortho",
          showLabel: item.showLabel,
          onSelectEdge: readOnly ? undefined : handleSelectEdge,
        },
      };
    });

    lastPlacedEdgesRef.current = { topology: edgeTopology, edges: result };
    return result;
  }, [edgeTopology, anyDragging, flowNodes, readOnly, handleSelectEdge]);

  const handleNodesChange = useCallback(
    (incoming: NodeChange[]) => {
      // Projection children and group dimensions must never enter the editable node state.
      const changes = incoming.filter((change): change is NodeChange<Node<CanvasFlowNodeData>> =>
        change.type !== "add" && change.type !== "replace" && (!projecting ||
          (change.type === "dimensions" && flowNodes.some((n) => n.id === change.id && n.type === "memNode")))
      );
      if (!changes.length) return;
      if (changes.some((change) => change.type === "position" && change.dragging)) {
        window.clearTimeout(layoutAnimationTimer.current);
        setIsLayoutAnimating(false);
      }
      setBaseNodes((curr) => applyNodeChanges(changes, curr));
      const items = [];
      const baseline = [];
      for (const change of changes) {
        if (change.type !== "position" || !change.position) continue;
        const previous = flowNodes.find((node) => node.id === change.id)?.position;
        if (change.dragging) {
          if (previous && !dragStartPositions.current.has(change.id)) {
            dragStartPositions.current.set(change.id, previous);
          }
          continue;
        }
        if (change.dragging !== false) continue;
        const start = dragStartPositions.current.get(change.id) ?? previous;
        if (start) baseline.push({ node_id: change.id, ...start, pinned_by_user: false });
        dragStartPositions.current.delete(change.id);
        items.push({
          node_id: change.id,
          x: Math.round(change.position.x),
          y: Math.round(change.position.y),
          pinned_by_user: true,
        });
      }
      if (items.length) void saveViewStates(items, { baseline });
    },
    [flowNodes, saveViewStates, projecting]
  );

  const handleConnect = useCallback(
    (conn: Connection) => {
      if (conn.source && conn.target && conn.source !== conn.target) {
        setPendingLink({
          src: conn.source,
          dst: conn.target,
          anchor: clientToViewportPoint(lastPointerRef.current),
        });
      }
    },
    [clientToViewportPoint]
  );

  // Canvas-local keyboard shortcuts: N (add), L (link), F (fit view), Delete/Backspace (archive)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (
        e.defaultPrevented ||
        e.metaKey ||
        e.ctrlKey ||
        e.altKey ||
        isImeComposing(e) ||
        isEditableTarget(e.target) ||
        hasOpenModalOrMenu() ||
        document.querySelector("[data-mc-overlay='true']")
      ) {
        return;
      }
      const key = e.key.toLowerCase();
      if (key === "f") {
        e.preventDefault();
        void fitView({
          padding: { top: "64px", right: "48px", bottom: "96px", left: "48px" },
          maxZoom: 1,
          duration: prefersReducedMotion() ? 0 : 220,
        });
      } else if (key === "n" && !readOnly) {
        e.preventDefault();
        openQuickAddNodeModal();
      } else if (key === "l" && !readOnly && activeNodes.length > 0) {
        e.preventDefault();
        const src = selectedNodeId || activeNodes[0]?.id;
        if (src) startLinkMode(src);
      } else if ((e.key === "Backspace" || e.key === "Delete") && !readOnly) {
        const targets =
          multiSelectedIds.length > 0
            ? multiSelectedIds
            : selectedNodeId
              ? [selectedNodeId]
              : [];
        if (targets.length === 0) return;
        e.preventDefault();
        void (async () => {
          let archivedCount = 0;
          for (const nid of targets) {
            if (await archiveNode(nid)) archivedCount += 1;
          }
          clearMultiSelection();
          if (archivedCount > 0) {
            pushToast(
              locale === "zh"
                ? `已归档 ${archivedCount} 个节点（⌘Z 可撤销）`
                : `Archived ${archivedCount} node${archivedCount > 1 ? "s" : ""} (⌘Z to undo)`,
              "info"
            );
          }
        })();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    fitView,
    readOnly,
    openQuickAddNodeModal,
    activeNodes,
    selectedNodeId,
    multiSelectedIds,
    startLinkMode,
    archiveNode,
    clearMultiSelection,
    pushToast,
    locale,
  ]);

  const handleAutoLayout = async () => {
    if (!detail || readOnly) return;
    const measuredDims: Record<string, Partial<NodeDimensions>> = { ...capsuleDimensions };
    for (const fn of flowNodes) {
      if (fn.measured?.width || fn.measured?.height) {
        measuredDims[fn.id] = {
          width: Math.max(fn.measured.width ?? 0, capsuleDimensions[fn.id]?.width ?? 0),
          height: Math.max(fn.measured.height ?? 0, capsuleDimensions[fn.id]?.height ?? 0),
        };
      }
    }
    const scope = layoutScope.current;
    const positions = await computeAutoLayout(
      detail.canvas.id,
      activeNodes,
      detail.edges,
      detail.view_states,
      true,
      measuredDims
    );
    const current = useCanvasStore.getState();
    if (scope !== layoutScope.current || current.activeCanvasId !== detail.canvas.id || current.isApplyingHistory ||
      current.detail?.canvas.working_rev !== detail.canvas.working_rev ||
      useWorkspaceStore.getState().workspace?.workspace_dir !== workspaceDir) return;
    for (const [nodeId, pt] of Object.entries(positions)) {
      autoPosCacheRef.current.set(nodeId, pt);
    }
    if (!prefersReducedMotion()) {
      window.clearTimeout(layoutAnimationTimer.current);
      setIsLayoutAnimating(true);
      layoutAnimationTimer.current = window.setTimeout(() => setIsLayoutAnimating(false), 320);
    }
    setBaseNodes((curr) =>
      curr.map((n) => (positions[n.id] ? { ...n, position: positions[n.id] } : n))
    );
    await saveViewStates(
      Object.entries(positions).map(([node_id, pt]) => ({
        node_id,
        x: pt.x,
        y: pt.y,
        pinned_by_user: false,
      })),
      { baseline: flowNodes.map((node) => ({
        node_id: node.id, x: node.position.x, y: node.position.y, pinned_by_user: false,
      })) }
    );
    window.requestAnimationFrame(() => {
      void fitView({
        padding: { top: "64px", right: "48px", bottom: "96px", left: "48px" },
        maxZoom: 1,
        duration: prefersReducedMotion() ? 0 : 220,
      });
    });
  };

  const handleCanvasDrop = async (e: React.DragEvent<HTMLDivElement>) => {
    const file = e.dataTransfer.files?.[0];
    if (!file) return;
    e.preventDefault();
    setCanvasDragOver(false);
    const pos = screenToFlowPosition({ x: e.clientX, y: e.clientY });
    const uploaded = await uploadWorkspaceArtifact(file);
    if (!uploaded) return;
    const created = await createNodeAt(
      { x: pos.x - 130, y: pos.y - 60 },
      {
        kind: "artifact",
        title: uploaded.title,
        progress: "verified",
        attachments: [
          {
            id: `att_${Date.now().toString(36)}`,
            type: uploaded.type,
            title: uploaded.title,
            uri: uploaded.uri,
            mime_type: uploaded.mime_type,
            sha256: uploaded.sha256,
          },
        ],
      }
    );
    if (created) {
      setRightPanelMode("auto");
      setRightSidebarOpen(true);
    }
  };

  const fitViewBottomPadding = expandedResult ? "260px" : impactResult ? "120px" : "96px";

  const stableNodeBoxesRef = useRef<NodeBox[]>([]);
  const stableNodeBoxes = useMemo(() => {
    if (anyDragging && stableNodeBoxesRef.current.length > 0) {
      return stableNodeBoxesRef.current;
    }
    const nextBoxes: NodeBox[] = flowNodes.map((n) => {
      return {
        id: n.id,
        x: n.position.x,
        y: n.position.y,
        ...rootDimensions(n),
      };
    });
    stableNodeBoxesRef.current = nextBoxes;
    return nextBoxes;
  }, [anyDragging, flowNodes]);

  const edgeRoutingSnapshot = useMemo(
    () => ({ nodeBoxes: stableNodeBoxes, anyDragging }),
    [stableNodeBoxes, anyDragging]
  );

  // HITL Ghost Diff Preview overlay (proposed ghost nodes, updating sheen, removing outline, ghost edges)
  const approvalPreview = useMemo(() => {
    if (!detail || readOnly || !pendingApproval) {
      return {
        ghostNodes: [],
        ghostEdges: [],
        updatingNodeIds: new Set<string>(),
        removingNodeIds: new Set<string>(),
      };
    }
    const posMap = new Map<string, { x: number; y: number; width: number; height: number }>();
    for (const box of stableNodeBoxes) {
      posMap.set(box.id, box);
    }
    return deriveApprovalGhostPreview({
      pending: pendingApproval,
      approvalCanvasId,
      canvasId: detail.canvas.id,
      activeNodes,
      existingPositions: posMap,
      edits: approvalDraftEdits,
    });
  }, [detail, readOnly, pendingApproval, approvalCanvasId, activeNodes, stableNodeBoxes, approvalDraftEdits]);

  const renderedFlowNodes = useMemo(() => {
    const hasApprovalOverlay =
      approvalPreview.ghostNodes.length > 0 ||
      approvalPreview.updatingNodeIds.size > 0 ||
      approvalPreview.removingNodeIds.size > 0;
    if (projection) return [...flowNodes, ...projection.children];
    if (!hasApprovalOverlay) return flowNodes;

    const annotated = flowNodes.map((fn) => {
      let approvalState: NodeApprovalState | undefined;
      if (approvalPreview.removingNodeIds.has(fn.id)) approvalState = "removing";
      else if (approvalPreview.updatingNodeIds.has(fn.id)) approvalState = "updating";
      if (!approvalState) return fn;
      return {
        ...fn,
        data: { ...fn.data, approvalState },
      };
    });

    const ghosts: Node<CanvasFlowNodeData>[] = approvalPreview.ghostNodes.map((g) => ({
      id: g.id,
      type: "memNode",
      position: g.position,
      selected: false,
      selectable: false,
      draggable: false,
      connectable: false,
      data: {
        node: g.node,
        approvalState: "ghost-add",
        locale,
        dimPlannedNodes: false,
        highlightExtensionPoints: false,
      },
    }));

    return [...annotated, ...ghosts];
  }, [flowNodes, approvalPreview, locale, projection]);

  const renderedFlowEdges = useMemo(() => {
    if (projection) return [...flowEdges, ...projection.edges];
    if (approvalPreview.ghostEdges.length === 0) return flowEdges;
    const reducedMotion = prefersReducedMotion();
    const ghostEdges: Edge[] = approvalPreview.ghostEdges.map((ge) => {
      const relLabel = t.edgeRelations[ge.relation] || ge.relation;
      return {
        id: ge.id,
        type: "smartAvoid",
        source: ge.source,
        target: ge.target,
        sourceHandle: "right-src",
        targetHandle: "left-tgt",
        animated: !reducedMotion,
        selectable: false,
        focusable: false,
        markerEnd: {
          type: MarkerType.ArrowClosed,
          width: 14,
          height: 14,
          color: "var(--color-diff-added-border)",
        },
        style: {
          stroke: "var(--color-diff-added-border)",
          strokeWidth: 1.65,
          strokeDasharray: "6 4",
          opacity: 0.9,
        },
        data: {
          labelText: `+ ${relLabel}`,
          labelInk: "var(--color-diff-added-ink)",
          labelBg: "var(--color-diff-added-bg)",
          curveMode: "bezier",
          showLabel: true,
        },
      };
    });
    return [...flowEdges, ...ghostEdges];
  }, [flowEdges, approvalPreview.ghostEdges, t, projection]);

  const hasGhostSummary =
    !isReplay &&
    Boolean(pendingApproval) &&
    (approvalPreview.ghostNodes.length > 0 ||
      approvalPreview.updatingNodeIds.size > 0 ||
      approvalPreview.removingNodeIds.size > 0 ||
      approvalPreview.ghostEdges.length > 0);

  if (!detail) return null;

  const nodeTitleById = new Map(activeNodes.map((n) => [n.id, n.title]));
  const nodeById = new Map(activeNodes.map((n) => [n.id, n]));
  const multiSelectedNodes = multiSelectedIds
    .map((id) => nodeById.get(id))
    .filter((n): n is NonNullable<typeof n> => Boolean(n));
  const canCompactSelection =
    multiSelectedNodes.length >= 2 && multiSelectedNodes.every((n) => n.kind !== "capsule");

  const contextMenuItems: ContextMenuItem[] = (() => {
    if (!contextMenu) return [];
    const zh = locale === "zh";
    if (contextMenu.kind === "pane") {
      const { flowPos } = contextMenu;
      const createQuick = (kind: NodeKind, title: string) => {
        void createNodeAt(
          { x: flowPos.x - 130, y: flowPos.y - 45 },
          { kind, title, progress: "planned" }
        ).then((created) => {
          if (created) {
            setRightPanelMode("auto");
            setRightSidebarOpen(true);
          }
        });
      };
      return [
        {
          id: "new-module",
          label: zh ? "在此新建模块" : "New Module Here",
          icon: <Layers size={13} aria-hidden="true" />,
          disabled: isReplay,
          onSelect: () => createQuick("module", zh ? "未命名模块" : "Untitled Module"),
        },
        {
          id: "new-decision",
          label: zh ? "在此新建决策" : "New Decision Here",
          icon: <CheckCircle2 size={13} aria-hidden="true" />,
          disabled: isReplay,
          onSelect: () => createQuick("decision", zh ? "未命名决策" : "Untitled Decision"),
        },
        {
          id: "new-evidence",
          label: zh ? "在此新建约束/依据" : "New Evidence Here",
          icon: <BookOpen size={13} aria-hidden="true" />,
          disabled: isReplay,
          onSelect: () => createQuick("evidence", zh ? "未命名依据" : "Untitled Evidence"),
        },
        {
          id: "auto-layout",
          label: zh ? "按架构自动整理" : "Auto Layout",
          icon: <LayoutGrid size={13} aria-hidden="true" />,
          dividerBefore: true,
          disabled: isReplay || activeNodes.length === 0,
          onSelect: () => void handleAutoLayout(),
        },
        {
          id: "fit-view",
          label: zh ? "适配画布视野" : "Fit View",
          icon: <Maximize2 size={13} aria-hidden="true" />,
          shortcut: "F",
          onSelect: () =>
            void fitView({
              padding: { top: "64px", right: "48px", bottom: "96px", left: "48px" },
              maxZoom: 1,
              duration: prefersReducedMotion() ? 0 : 220,
            }),
        },
      ];
    }

    const targetNode = nodeById.get(contextMenu.nodeId);
    if (!targetNode) return [];
    const inMulti = multiSelectedIds.length >= 2 && multiSelectedIds.includes(targetNode.id);
    if (inMulti) {
      return [
        {
          id: "batch-compact",
          label: zh
            ? `折叠 ${multiSelectedIds.length} 项为子画布胶囊`
            : `Pack ${multiSelectedIds.length} Nodes into Capsule`,
          icon: <FolderArchive size={13} aria-hidden="true" />,
          disabled: isReplay || !canCompactSelection,
          onSelect: () => {
            void compactSubcanvas({
              node_ids: multiSelectedIds,
              subcanvas_title: zh ? "新建子系统胶囊" : "New Subsystem Capsule",
            }).then((ok) => {
              if (ok) {
                clearMultiSelection();
                pushToast(zh ? "已折叠为子画布胶囊" : "Packed into sub-canvas capsule", "success");
              }
            });
          },
        },
        {
          id: "batch-archive",
          label: zh ? `归档所选 ${multiSelectedIds.length} 项` : `Archive ${multiSelectedIds.length} Nodes`,
          icon: <Trash2 size={13} aria-hidden="true" />,
          tone: "danger",
          dividerBefore: true,
          disabled: isReplay,
          onSelect: () => {
            void (async () => {
              for (const nid of multiSelectedIds) await archiveNode(nid);
              clearMultiSelection();
              pushToast(zh ? "已归档所选节点（⌘Z 可撤销）" : "Archived selected nodes (⌘Z to undo)", "info");
            })();
          },
        },
      ];
    }

    return [
      {
        id: "node-inspect",
        label: zh ? "查看与编辑详情" : "Inspect & Edit",
        icon: <SlidersHorizontal size={13} aria-hidden="true" />,
        onSelect: () => {
          setSelectedNodeId(targetNode.id);
          setRightPanelMode("auto");
          setRightSidebarOpen(true);
        },
      },
      {
        id: "node-link",
        label: zh ? "从此节点连线" : "Link From Node",
        icon: <Link2 size={13} aria-hidden="true" />,
        shortcut: "L",
        disabled: isReplay,
        onSelect: () => startLinkMode(targetNode.id),
      },
      {
        id: "node-ask",
        label: zh ? "向 Agent 提问" : "Ask Agent",
        icon: <Bot size={13} aria-hidden="true" />,
        onSelect: () => {
          askAgentAboutNode(targetNode.title, targetNode.id);
          setRightSidebarOpen(true);
        },
      },
      {
        id: "node-impact",
        label: zh ? "波及影响分析" : "Trace Impact",
        icon: <Zap size={13} aria-hidden="true" />,
        onSelect: () => void runTraceImpact(targetNode.id),
      },
      {
        id: "node-pin",
        label: zh ? "切换常驻上下文" : "Toggle Pin to Context",
        icon: <Pin size={13} aria-hidden="true" />,
        disabled: isReplay,
        onSelect: () => void toggleNodePinToContext(targetNode.id),
      },
      {
        id: "node-archive",
        label: zh ? "归档删除节点" : "Archive Node",
        icon: <Trash2 size={13} aria-hidden="true" />,
        shortcut: "⌫",
        tone: "danger",
        dividerBefore: true,
        disabled: isReplay,
        onSelect: () => {
          void archiveNode(targetNode.id).then((ok) => {
            if (ok) pushToast(zh ? "已归档节点（⌘Z 可撤销）" : "Node archived (⌘Z to undo)", "info");
          });
        },
      },
    ];
  })();

  return (
    <div
      className="flex h-full w-full flex-col bg-surface-canvas"
      onDragOver={(e) => {
        if (!readOnly && e.dataTransfer.types.includes("Files")) {
          e.preventDefault();
          setCanvasDragOver(true);
        }
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as globalThis.Node | null)) {
          setCanvasDragOver(false);
        }
      }}
      onDrop={(e) => {
        if (!readOnly) void handleCanvasDrop(e);
      }}
    >
      {/* Architectural Drafting Paper Viewport (CSS Container Query root) */}
      <div
        ref={viewportRef}
        onPointerMove={(e) => {
          lastPointerRef.current = { x: e.clientX, y: e.clientY };
        }}
        className="mc-canvas-viewport @container/canvas relative min-h-0 flex-1"
        data-layout-animating={isLayoutAnimating ? "true" : undefined}
        data-connecting={isConnecting ? "true" : undefined}
        data-link-mode={linkSourceNodeId ? "true" : undefined}
      >
      {/* Floating Timeline Pill & View Scope Overlay (liberates full vertical canvas height) */}
      <CanvasTimelineBar
        locale={locale}
        canvasTitle={detail.canvas.title}
        snapshots={snapshots}
        replaySnapshot={replaySnapshot}
        loadingReplay={loadingReplay}
        cleanArchitectureMode={cleanArchitectureMode}
        canFilterArchitecture={canFilterArchitecture}
        hasNodes={allActiveNodes.length > 0}
        capsuleView={!isReplay && !loadingReplay && availableIds.length ? {
          unfolded: unfoldedIds.length,
          total: availableIds.length,
          foldAll,
          unfoldAll,
        } : undefined}
        onSelectVersion={(version) => void enterSnapshotReplay(version)}
        onCreateMilestone={(msg) => createMilestoneSnapshot(msg)}
        onToggleCleanMode={toggleCleanArchitectureMode}
      />

      {/* Subtle Empty Canvas Discoverability Guide */}
      {activeNodes.length === 0 && !isReplay && (
        <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center px-6">
          <div className="pointer-events-auto max-w-sm rounded-lg border border-border-subtle bg-surface/95 px-5 py-4 text-center shadow-xs">
            <div className="text-sm font-semibold text-ink-primary">
              {locale === "zh" ? "开始绘制架构与记忆图谱" : "Start mapping your architecture"}
            </div>
            <p className="m-0 mt-1.5 text-xs leading-relaxed text-ink-muted">
              {locale === "zh"
                ? "双击画布任意位置新建模块，或拖入图片、HTML 原型与源码文件自动生成产物卡。"
                : "Double-click anywhere to add a module, or drop images, HTML mockups, or code files onto the canvas."}
            </p>
            <div className="mt-3 flex flex-wrap items-center justify-center gap-2 text-[11px] text-ink-secondary">
              <button
                type="button"
                onClick={openQuickAddNodeModal}
                className="inline-flex items-center gap-1 rounded-sm border border-border-default bg-surface-subtle px-2 py-1 font-medium hover:border-border-strong hover:text-ink-primary cursor-pointer"
              >
                <kbd className="font-mono text-[10px]">N</kbd>
                <span>{locale === "zh" ? "新建节点" : "New node"}</span>
              </button>
              <button
                type="button"
                onClick={openShortcutsModal}
                className="inline-flex items-center gap-1 rounded-sm border border-border-default bg-surface-subtle px-2 py-1 font-medium hover:border-border-strong hover:text-ink-primary cursor-pointer"
              >
                <kbd className="font-mono text-[10px]">?</kbd>
                <span>{locale === "zh" ? "快捷键" : "Shortcuts"}</span>
              </button>
            </div>
          </div>
        </div>
      )}
      {/* File Drag-and-Drop Overlay */}
      {canvasDragOver && (
        <div className="pointer-events-none absolute inset-3 z-40 flex items-center justify-center rounded-lg border-2 border-dashed border-accent-link bg-surface-active/55">
          <div className="inline-flex items-center gap-2 rounded-full bg-surface px-4 py-2 text-xs font-semibold text-accent-link shadow-sm">
            <Upload size={14} aria-hidden="true" />
            <span>
              {locale === "zh" ? "松开以创建产物节点或挂载到卡片" : "Drop file to create or attach artifact"}
            </span>
          </div>
        </div>
      )}

      {/* Live HITL Ghost Diff Preview Pill (hidden when Link Mode or Edge Popover is active) */}
      {hasGhostSummary && !linkSourceNodeId && !pendingLink && !editingEdgeId && (
        <motion.div
          initial={{ opacity: 0, y: -6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ ...SPRING_SNAPPY, opacity: FAST_TRANSITION }}
          role="status"
          aria-live="polite"
          className="pointer-events-none absolute left-1/2 top-3.5 z-20 flex max-w-[calc(100%-24px)] -translate-x-1/2 items-center gap-2 rounded-full border border-warning-border bg-surface/95 px-3 py-1 text-xs font-medium text-ink-primary shadow-sm"
        >
          <span className="h-2 w-2 shrink-0 rounded-full bg-diff-added-border" aria-hidden="true" />
          <span className="truncate">
            {locale === "zh" ? "画布提案幽灵预览" : "Proposal Ghost Preview"}
          </span>
          {approvalPreview.ghostNodes.length > 0 && (
            <span className="rounded-full bg-diff-added-bg px-1.5 py-0.5 font-mono text-[11px] font-semibold text-diff-added-ink">
              +{approvalPreview.ghostNodes.length}
            </span>
          )}
          {approvalPreview.updatingNodeIds.size > 0 && (
            <span className="rounded-full bg-warning-bg px-1.5 py-0.5 font-mono text-[11px] font-semibold text-warning-ink">
              ~{approvalPreview.updatingNodeIds.size}
            </span>
          )}
          {approvalPreview.removingNodeIds.size > 0 && (
            <span className="rounded-full bg-diff-removed-bg px-1.5 py-0.5 font-mono text-[11px] font-semibold text-diff-removed-ink">
              -{approvalPreview.removingNodeIds.size}
            </span>
          )}
          {approvalPreview.ghostEdges.length > 0 && (
            <span className="font-mono text-[11px] text-ink-muted">
              +{approvalPreview.ghostEdges.length} {locale === "zh" ? "连线" : "edges"}
            </span>
          )}
        </motion.div>
      )}

      {/* Link Mode Banner (hidden when EdgeRelationPopover occupies top-center slot) */}
      {linkSourceNodeId && !pendingLink && !editingEdgeId && (
        <motion.div
          initial={{ opacity: 0, y: -6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ ...SPRING_SNAPPY, opacity: FAST_TRANSITION }}
          className="absolute left-1/2 top-3.5 z-30 flex max-w-[calc(100%-24px)] -translate-x-1/2 items-center gap-2.5 rounded-full bg-accent-primary px-3.5 py-1.5 text-xs text-accent-primary-ink shadow-sm">
          <span className="truncate">
            {locale === "zh"
              ? `选择目标节点，从「${nodeTitleById.get(linkSourceNodeId) || linkSourceNodeId}」建立关系`
              : `Click target node to link from "${nodeTitleById.get(linkSourceNodeId) || linkSourceNodeId}"`}
          </span>
          <button
            type="button"
            onClick={() => {
              cancelLinkMode();
              setPendingLink(null);
            }}
            className="shrink-0 font-medium text-accent-primary-ink/80 hover:text-accent-primary-ink cursor-pointer"
          >
            Esc
          </button>
        </motion.div>
      )}

      {/* Edge Relation Picker / Editor Popover (contextually anchored near clicked edge) */}
      {pendingLink && (
        <EdgeRelationPopover
          srcNodeId={nodeTitleById.get(pendingLink.src) || pendingLink.src}
          dstNodeId={nodeTitleById.get(pendingLink.dst) || pendingLink.dst}
          anchor={pendingLink.anchor}
          locale={locale}
          onCancel={() => {
            setPendingLink(null);
            cancelLinkMode();
          }}
          onSelect={async (relation, rationale) => {
            const created = await linkEdge({
              srcNodeId: pendingLink.src,
              dstNodeId: pendingLink.dst,
              relation,
              rationale,
            });
            setPendingLink(null);
            if (created) {
              pushToast(t.edgeRelations[relation], "success");
            }
          }}
        />
      )}

      {!pendingLink && editingEdgeId && (() => {
        const targetEdge = detail.edges.find(
          (e) => e.id === editingEdgeId && e.status === "active"
        );
        if (!targetEdge) return null;
        const srcId = targetEdge.src_ref.split(":")[1] || targetEdge.src_ref;
        const dstId = targetEdge.dst_ref.split(":")[1] || targetEdge.dst_ref;
        const validIds = new Set(activeNodes.map((n) => n.id));
        const targetPair = undirectedPairKey(srcId, dstId);
        const peerEdges = detail.edges
          .filter((e) => {
            const parsed = parseIntraCanvasEdge(detail.canvas.id, e, validIds);
            return parsed !== null && undirectedPairKey(parsed.srcId, parsed.dstId) === targetPair;
          })
          .map((e) => {
            const parsed = parseIntraCanvasEdge(detail.canvas.id, e, validIds);
            const reverse = parsed !== null && parsed.srcId !== srcId;
            const relLabel = t.edgeRelations[e.relation] || e.relation;
            return {
              id: e.id,
              label: reverse ? `← ${relLabel}` : relLabel,
              isCurrent: e.id === targetEdge.id,
            };
          });
        return (
          <EdgeRelationPopover
            key={targetEdge.id}
            mode="edit"
            srcNodeId={nodeTitleById.get(srcId) || srcId}
            dstNodeId={nodeTitleById.get(dstId) || dstId}
            initialRelation={targetEdge.relation}
            initialRationale={targetEdge.rationale}
            peerEdges={peerEdges}
            anchor={edgeAnchor}
            onSwitchEdge={(nextId) => setEditingEdgeId(nextId)}
            locale={locale}
            onCancel={() => {
              setEditingEdgeId(null);
              setEdgeAnchor(null);
            }}
            onSelect={async (relation, rationale) => {
              const updated = await updateEdge(targetEdge.id, { relation, rationale });
              if (updated) {
                setEditingEdgeId(null);
                setEdgeAnchor(null);
                pushToast(t.edgeRelations[relation], "success");
              }
            }}
            onDelete={async () => {
              const nextPeer = peerEdges.find((peer) => peer.id !== targetEdge.id);
              const ok = await deleteEdge(targetEdge.id);
              if (ok) {
                setEditingEdgeId(nextPeer ? nextPeer.id : null);
                if (!nextPeer) setEdgeAnchor(null);
              }
            }}
          />
        );
      })()}

      {contextMenu && contextMenuItems.length > 0 && (
        <CanvasContextMenu
          x={contextMenu.x}
          y={contextMenu.y}
          ariaLabel={locale === "zh" ? "画布右键菜单" : "Canvas context menu"}
          items={contextMenuItems}
          onClose={() => setContextMenu(null)}
        />
      )}

      <CanvasEdgeRoutingContext.Provider value={edgeRoutingSnapshot}>
      <ReactFlow
        key={detail.canvas.id}
        nodes={renderedFlowNodes}
        edges={renderedFlowEdges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        connectionMode={ConnectionMode.Loose}
        selectionKeyCode="Shift"
        multiSelectionKeyCode={MULTI_SELECT_KEYS}
        zoomOnDoubleClick={false}
        nodesDraggable={!applyingHistory && !readOnly}
        nodesConnectable={!readOnly}
        deleteKeyCode={readOnly ? null : "Backspace"}
        zIndexMode={projecting ? "manual" : "basic"}
        elevateNodesOnSelect={!projecting}
        onNodesChange={handleNodesChange}
        onConnectStart={() => setIsConnecting(true)}
        onConnectEnd={() => setIsConnecting(false)}
        onConnect={readOnly ? undefined : handleConnect}
        onSelectionChange={handleSelectionChange}
        onEdgeClick={
          readOnly
            ? undefined
            : (ev, edge) => handleSelectEdge(edge.id, { x: ev.clientX, y: ev.clientY })
        }
        onNodeContextMenu={(ev, node) => {
          ev.preventDefault();
          if (projecting) return;
          setPendingLink(null);
          setEditingEdgeId(null);
          if (!multiSelectedIds.includes(node.id)) {
            setSelectedNodeId(node.id);
            clearMultiSelection();
          }
          setContextMenu({ kind: "node", nodeId: node.id, x: ev.clientX, y: ev.clientY });
        }}
        onPaneContextMenu={(ev) => {
          ev.preventDefault();
          if (projecting) return;
          setPendingLink(null);
          setEditingEdgeId(null);
          const flowPos = screenToFlowPosition({ x: ev.clientX, y: ev.clientY });
          setContextMenu({ kind: "pane", x: ev.clientX, y: ev.clientY, flowPos });
        }}
        onNodeClick={(ev, node) => {
          if (node.parentId) return;
          setEditingEdgeId(null);
          setContextMenu(null);
          if (!isReplay && linkSourceNodeId) {
            if (linkSourceNodeId !== node.id) {
              setPendingLink({
                src: linkSourceNodeId,
                dst: node.id,
                anchor: clientToViewportPoint({ x: ev.clientX, y: ev.clientY }),
              });
            }
            return;
          }
          if (ev.shiftKey || ev.metaKey || ev.ctrlKey) return;
          clearMultiSelection();
          setSelectedNodeId(node.id);
          setRightPanelMode("auto");
        }}
        onNodeDoubleClick={(_, node) => {
          if (node.parentId) return;
          const nd = node.data as CanvasFlowNodeData;
          if (nd.approvalState === "ghost-add") return;
          const targetId = nd.capsulePreview?.source_canvas_id ?? nd.capsule?.source_canvas_id;
          if (!isReplay && nd.node.kind === "capsule" && targetId) {
            openCapsule(targetId);
          } else {
            setSelectedNodeId(node.id);
            setRightPanelMode("auto");
            setRightSidebarOpen(true);
          }
        }}
        onPaneClick={(e) => {
          const now = Date.now();
          const prev = lastPaneClickRef.current;
          const dist = Math.hypot(e.clientX - prev.x, e.clientY - prev.y);
          if (!readOnly && now - prev.time < 320 && dist < 12 && !linkSourceNodeId) {
            lastPaneClickRef.current = { time: 0, x: 0, y: 0 };
            const pos = screenToFlowPosition({ x: e.clientX, y: e.clientY });
            void createNodeAt(
              { x: pos.x - 130, y: pos.y - 45 },
              {
                kind: "module",
                title: locale === "zh" ? "未命名模块" : "Untitled Module",
                progress: "planned",
              }
            ).then((created) => {
              if (created) {
                setRightPanelMode("auto");
                setRightSidebarOpen(true);
              }
            });
            return;
          }
          lastPaneClickRef.current = { time: now, x: e.clientX, y: e.clientY };
          setSelectedNodeId(null);
          clearMultiSelection();
          setPendingLink(null);
          setEditingEdgeId(null);
          setEdgeAnchor(null);
          setContextMenu(null);
          cancelLinkMode();
        }}
        fitView={!nodeFocusRequest}
        fitViewOptions={{
          padding: { top: "64px", right: "48px", bottom: fitViewBottomPadding, left: "48px" },
          maxZoom: 1,
        }}
        minZoom={projecting ? 0.05 : 0.25}
        maxZoom={1.8}
        proOptions={PRO_OPTIONS}
      >
        <Background variant={BackgroundVariant.Dots} gap={20} size={0.95} color="var(--color-canvas-dots)" />
        {blueprintZones.length > 0 && (
          <ViewportPortal>
            <div className="pointer-events-none select-none">
              {blueprintZones.map((frame) => {
                const cfg = BLUEPRINT_ZONE_META[frame.zone];
                if (cfg.foundation) {
                  return (
                    <div
                      key={frame.zone}
                      style={{
                        position: "absolute",
                        transform: `translate(${frame.minX}px, ${frame.minY}px)`,
                        width: frame.maxX - frame.minX,
                        height: frame.maxY - frame.minY,
                      }}
                      className={`rounded-lg border ${cfg.boxClass}`}
                    >
                      <div className="flex items-baseline justify-between gap-3 px-4 pt-3">
                        <div className="flex items-center gap-2">
                          <span className={`h-2 w-2 rounded-[2px] ${cfg.dotClass}`} aria-hidden="true" />
                          <span className={`text-[12.5px] font-semibold tracking-[-0.01em] ${cfg.inkClass}`}>
                            {locale === "zh" ? cfg.zh : cfg.en}
                          </span>
                          <span className="text-[11.5px] text-ink-muted">
                            {locale === "zh" ? cfg.zhSub : cfg.enSub}
                          </span>
                        </div>
                      </div>
                    </div>
                  );
                }
                return (
                  <div
                    key={frame.zone}
                    style={{
                      position: "absolute",
                      transform: `translate(${frame.minX}px, ${frame.minY}px)`,
                      width: frame.maxX - frame.minX,
                      height: frame.maxY - frame.minY,
                    }}
                    className={`rounded-lg border ${cfg.boxClass}`}
                  >
                    <div className={`flex items-center justify-between gap-2 border-b px-3.5 py-2.5 ${cfg.dividerClass}`}>
                      <span className={`inline-flex items-center gap-2 text-[12.5px] font-semibold tracking-[-0.01em] ${cfg.inkClass}`}>
                        <span className={`h-2 w-2 rounded-[2px] ${cfg.dotClass}`} aria-hidden="true" />
                        <span>{locale === "zh" ? cfg.zh : cfg.en}</span>
                      </span>
                      <span className="truncate text-[11px] text-ink-muted">
                        {locale === "zh" ? cfg.zhSub : cfg.enSub}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          </ViewportPortal>
        )}
        {zoneGuide && (
          <ViewportPortal>
            <div className="pointer-events-none select-none">
              <div
                style={{
                  position: "absolute",
                  transform: `translate(${zoneGuide.backbone.minX}px, ${zoneGuide.backbone.minY - 34}px)`,
                }}
                className="inline-flex items-center gap-1.5 text-[11.5px] font-semibold uppercase tracking-[0.05em] text-zone-entry-ink"
              >
                <span className="h-2 w-2 rounded-[2px] bg-zone-entry-accent" aria-hidden="true" />
                {locale === "zh" ? "架构层级 · 自顶向下" : "Architecture · Top Down"}
              </div>
              <div
                style={{
                  position: "absolute",
                  transform: `translate(${zoneGuide.annotations.minX}px, ${zoneGuide.backbone.minY - 34}px)`,
                }}
                className="inline-flex items-center gap-1.5 text-[11.5px] font-semibold uppercase tracking-[0.05em] text-decision-ink"
              >
                <span className="h-2 w-2 rounded-[2px] bg-decision-accent" aria-hidden="true" />
                {locale === "zh" ? "决策与依据" : "Decisions & Evidence"}
              </div>
              <div
                style={{
                  position: "absolute",
                  transform: `translate(${zoneGuide.dividerX}px, ${zoneGuide.backbone.minY - 28}px)`,
                  height: Math.max(
                    160,
                    Math.max(zoneGuide.backbone.maxY, zoneGuide.annotations.maxY) -
                      zoneGuide.backbone.minY +
                      44
                  ),
                }}
                className="w-px border-l border-dashed border-border-default"
              />
            </div>
          </ViewportPortal>
        )}
        <Controls position="bottom-left" showInteractive={false} />
        {showMiniMap && (
          <MiniMap
            pannable
            zoomable
            position="bottom-right"
            nodeColor={(n) => {
              const k = (n.data as CanvasFlowNodeData)?.node?.kind;
              return k ? MINIMAP_NODE_COLOR[k] : "var(--color-border-interactive)";
            }}
            maskColor="color-mix(in srgb, var(--color-surface-canvas) 74%, transparent)"
          />
        )}
      </ReactFlow>
      </CanvasEdgeRoutingContext.Provider>

      {/* Bottom Dock OR Batch Toolbar OR Impact Banner OR Expand Drawer (hidden in read-only Replay mode) */}
      {readOnly ? null : expandedResult ? (
        <ExpandCapsuleDrawer
          expandedResult={expandedResult}
          sourceCanvasTitle={canvases.find((c) => c.id === expandedResult.source_canvas_id)?.title}
          locale={locale}
          onOpenSourceRef={(ref) => void resolveSourceRef(ref)}
          onClose={clearExpandedResult}
        />
      ) : impactResult ? (
        <ImpactRippleBanner
          impact={impactResult}
          sourceTitle={
            (impactResult.source_node_id &&
              activeNodes.find((n) => n.id === impactResult.source_node_id)?.title) ||
            canvases.find((c) => c.id === impactResult.source_canvas_id)?.title
          }
          locale={locale}
          onExit={clearImpact}
        />
      ) : multiSelectedIds.length >= 2 ? (
        <CanvasBatchToolbar
          locale={locale}
          selectedCount={multiSelectedIds.length}
          canCompact={canCompactSelection}
          onCompact={async (title) => {
            const ok = await compactSubcanvas({
              node_ids: multiSelectedIds,
              subcanvas_title: title,
            });
            if (ok) {
              clearMultiSelection();
              pushToast(
                locale === "zh" ? `已折叠为子画布胶囊「${title}」` : `Packed into "${title}"`,
                "success"
              );
            }
          }}
          onBatchSetZone={async (zone) => {
            for (const nid of multiSelectedIds) {
              await updateNodeMetadata(nid, { zone });
            }
            pushToast(locale === "zh" ? "已更新所选节点分区" : "Updated zone for selected nodes", "success");
          }}
          onBatchSetProgress={async (progress: NodeProgress) => {
            for (const nid of multiSelectedIds) {
              const target = nodeById.get(nid);
              if (!target || target.kind === "capsule") continue;
              await upsertNode({
                node_id: target.id,
                kind: target.kind,
                title: target.title,
                content: target.content,
                source_ref: target.source_ref,
                progress,
                attachments: target.attachments,
              });
            }
            pushToast(locale === "zh" ? "已更新所选节点进度" : "Updated progress for selected nodes", "success");
          }}
          onBatchArchive={async () => {
            for (const nid of multiSelectedIds) {
              await archiveNode(nid);
            }
            clearMultiSelection();
            pushToast(
              locale === "zh" ? "已归档所选节点（⌘Z 可撤销）" : "Archived selected nodes (⌘Z to undo)",
              "info"
            );
          }}
          onClearSelection={() => {
            clearMultiSelection();
            setSelectedNodeId(null);
          }}
        />
      ) : (
        <CanvasBottomDock
          locale={locale}
          hasNodes={activeNodes.length > 0}
          onAddNode={openQuickAddNodeModal}
          onStartLink={() => {
            const src = selectedNodeId || activeNodes[0]?.id;
            if (src) startLinkMode(src);
          }}
          onAutoLayout={() => void handleAutoLayout()}
          onOpenPack={openPackModal}
          onTraceImpact={() => void runTraceImpact(selectedNodeId ?? undefined)}
        />
      )}
      </div>
    </div>
  );
}

export function CanvasBoard() {
  return (
    <ReactFlowProvider>
      <CanvasBoardInner />
    </ReactFlowProvider>
  );
}
