import {
  Background,
  BackgroundVariant,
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
import { Upload } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { EdgeRelation, NodeKind, NodeZone } from "../../api/types";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { CanvasBottomDock } from "./CanvasBottomDock";
import {
  CanvasNodeCard,
  type CanvasFlowNodeData,
  type NodeImpactRole,
  type ReplayDiffStatus,
} from "./CanvasNodeCard";
import { CanvasTimelineBar } from "./CanvasTimelineBar";
import { EdgeRelationPopover } from "./EdgeRelationPopover";
import { ExpandCapsuleDrawer } from "./ExpandCapsuleDrawer";
import { ImpactRippleBanner } from "./ImpactRippleBanner";
import { CanvasEdgeRoutingContext, SmartAvoidEdge } from "./SmartAvoidEdge";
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

const nodeTypes = { memNode: CanvasNodeCard };
const edgeTypes = { smartAvoid: SmartAvoidEdge };

function CanvasBoardInner() {
  const { screenToFlowPosition, fitView, getInternalNode } = useReactFlow();

  const locale = useWorkspaceStore((s) => s.locale);
  const canvases = useWorkspaceStore((s) => s.canvases);
  const client = useWorkspaceStore((s) => s.client);
  const showMiniMap = useWorkspaceStore((s) => s.showMiniMap);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const setRightSidebarOpen = useWorkspaceStore((s) => s.setRightSidebarOpen);

  const detail = useCanvasStore((s) => s.detail);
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

  const resolveSourceRef = useInspectorStore((s) => s.resolveSourceRef);
  const setRightPanelMode = useInspectorStore((s) => s.setRightPanelMode);
  const uploadWorkspaceArtifact = useInspectorStore((s) => s.uploadWorkspaceArtifact);
  const pendingApproval = useInspectorStore((s) => s.pendingApproval);
  const approvalCanvasId = useInspectorStore((s) => s.runScope?.canvasId);

  const openQuickAddNodeModal = useModalStore((s) => s.openQuickAddNodeModal);
  const openPackModal = useModalStore((s) => s.openPackModal);

  const isReplay = replaySnapshot !== null;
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
  const [flowNodes, setFlowNodes] = useState<Node<CanvasFlowNodeData>[]>([]);
  const nodesInitialized = useNodesInitialized();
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
  const [pendingLink, setPendingLink] = useState<{ src: string; dst: string } | null>(null);
  const [editingEdgeId, setEditingEdgeId] = useState<string | null>(null);
  const [canvasDragOver, setCanvasDragOver] = useState(false);
  const dragStartPositions = useRef(new Map<string, { x: number; y: number }>());
  const autoPosCacheRef = useRef<Map<string, { x: number; y: number }>>(new Map());
  const lastAutoLaidOutSigRef = useRef<string | null>(null);
  const lastPaneClickRef = useRef<{ time: number; x: number; y: number }>({ time: 0, x: 0, y: 0 });

  useEffect(() => {
    setEditingEdgeId(null);
    setPendingLink(null);
    autoPosCacheRef.current.clear();
    dragStartPositions.current.clear();
    lastAutoLaidOutSigRef.current = null;
  }, [detail?.canvas.id]);

  useEffect(() => {
    if (isReplay) {
      setPendingLink(null);
      setEditingEdgeId(null);
    }
  }, [isReplay]);

  const topologySig = useMemo(() => {
    if (!detail) return "";
    const nodeSig = activeNodes
      .map((n) => `${n.id}:${n.kind}:${getNodeZone(n) ?? ""}:${isOverviewRootNode(n) ? 1 : 0}`)
      .sort()
      .join(",");
    const edgeSig = sourceEdges
      .filter((e) => e.status !== "archived")
      .map((e) => `${e.src_ref}->${e.dst_ref}:${e.relation}`)
      .sort()
      .join(",");
    return `${detail.canvas.id}|${replaySnapshot ? `v${replaySnapshot.version}` : "HEAD"}|${nodeSig}|${edgeSig}`;
  }, [detail, activeNodes, sourceEdges, replaySnapshot]);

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
      setFlowNodes([]);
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
      !applyingHistory &&
      activeNodes.length > 0 &&
      (missingNodes.length > 0 || (!isReplay && topologyChanged && hasUnpinned));

    if (!shouldAutoLayout && !applyingHistory) {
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
            false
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
        const capId =
          typeof n.metadata.capsule_id === "string" ? n.metadata.capsule_id : undefined;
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

        const replayDiffStatus: ReplayDiffStatus = replayAdded.has(n.id)
          ? "added"
          : replayModified.has(n.id)
            ? "modified"
            : "existing";
        const hiddenCounts = hiddenCountsByNodeId.get(n.id);

        return {
          id: n.id,
          type: "memNode",
          position: pos,
          selected: n.id === selectedNodeId,
          data: {
            node: n,
            capsule: importedCapsule,
            capsuleSourceTitle,
            isApprovalTarget: !isReplay && approvalTargetIds.has(n.id),
            impactRole,
            isStale: !isReplay && staleSet.has(n.id),
            isLinkSource: !isReplay && linkSourceNodeId === n.id,
            isLinkTarget: !isReplay && Boolean(linkSourceNodeId) && linkSourceNodeId !== n.id,
            replayMode: isReplay,
            replayDiffStatus,
            highlightExtensionPoints: true,
            dimPlannedNodes: true,
            hiddenEvidenceCount: hiddenCounts?.evidence ?? 0,
            hiddenCaveatCount: hiddenCounts?.caveat ?? 0,
            locale,
            resolveArtifactUrl: client ? (uri) => client.artifactRawUrl(uri) : undefined,
            onExpandCapsule: (cid) => void expandCapsule(cid),
            onOpenSourceRef: (ref) => void resolveSourceRef(ref),
            onInspectNode: (nid) => {
              setSelectedNodeId(nid);
              setRightPanelMode("auto");
              setRightSidebarOpen(true);
            },
            onDropFileOnNode: isReplay ? undefined : (nid, file) => void handleDropFileOnNode(nid, file),
          },
        };
      });
      setFlowNodes(built);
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
    topologySig,
    applyingHistory,
    approvalTargetIds,
    lintResult,
    client,
    canvases,
    locale,
    selectedNodeId,
    impactResult,
    linkSourceNodeId,
    expandCapsule,
    resolveSourceRef,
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
      const est = estimateNodeDimensions(node);
      return {
        zone: getNodeZone(node),
        x: fn.position.x,
        y: fn.position.y,
        width: fn.measured?.width ?? est.width,
        height: fn.measured?.height ?? est.height,
      };
    });
    return computeBlueprintZoneFrames(boxes);
  }, [flowNodes]);

  const zoneGuide = useMemo(() => {
    if (blueprintZones.length > 0 || flowNodes.length < 2) return null;
    const boxes = flowNodes.map((fn) => {
      const node = fn.data.node;
      const est = estimateNodeDimensions(node);
      return {
        id: fn.id,
        kind: node.kind,
        x: fn.position.x,
        y: fn.position.y,
        width: fn.measured?.width ?? est.width,
        height: fn.measured?.height ?? est.height,
      };
    });
    return computeArchitecturalZones(boxes);
  }, [blueprintZones.length, flowNodes]);

  const handleSelectEdge = useCallback(
    (edgeId: string) => {
      setPendingLink(null);
      cancelLinkMode();
      setEditingEdgeId(edgeId);
    },
    [cancelLinkMode]
  );

  const flowEdges: Edge[] = useMemo(() => {
    if (!detail) return [];
    const nodeById = new Map(activeNodes.map((n) => [n.id, n]));
    const validIds = new Set(activeNodes.map((n) => n.id));
    const boxById = new Map<
      string,
      { x: number; y: number; width: number; height: number; cx: number; cy: number }
    >();
    for (const fn of flowNodes) {
      const est = estimateNodeDimensions(fn.data.node);
      const width = fn.measured?.width ?? est.width;
      const height = fn.measured?.height ?? est.height;
      boxById.set(fn.id, {
        x: fn.position.x,
        y: fn.position.y,
        width,
        height,
        cx: fn.position.x + width / 2,
        cy: fn.position.y + height / 2,
      });
    }
    const impactEdgeIds = new Set(impactResult?.affected_edge_ids ?? []);
    const hasImpact = !isReplay && Boolean(impactResult);
    const bundled = bundleCanvasEdges(detail.canvas.id, sourceEdges, validIds);
    const placedBundles: Array<{
      bundle: (typeof bundled)[number];
      sourceHandle: string;
      targetHandle: string;
      isHorizontal: boolean;
    }> = [];

    for (const bundle of bundled) {
      const srcNode = nodeById.get(bundle.source);
      const dstNode = nodeById.get(bundle.target);
      if (!srcNode || !dstNode) continue;

      const srcBox = boxById.get(bundle.source);
      const dstBox = boxById.get(bundle.target);
      let sourceHandle = "bottom-src";
      let targetHandle = "top-tgt";
      let isHorizontal = false;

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
        } else {
          const goingUp = srcBox.cy > dstBox.cy + 20;
          sourceHandle = goingUp ? "top-src" : "bottom-src";
          targetHandle = goingUp ? "bottom-tgt" : "top-tgt";
        }
      }

      placedBundles.push({ bundle, sourceHandle, targetHandle, isHorizontal });
    }

    // Group outgoing & incoming bundled wires per (node, handle) so lanes stagger cleanly.
    const outgoingGroups = new Map<string, Array<{ eId: string; sortCoord: number }>>();
    const incomingGroups = new Map<string, Array<{ eId: string; sortCoord: number }>>();
    for (const item of placedBundles) {
      const srcBox = boxById.get(item.bundle.source);
      const dstBox = boxById.get(item.bundle.target);
      const outKey = `${item.bundle.source}:${item.sourceHandle}`;
      const outList = outgoingGroups.get(outKey) ?? [];
      outList.push({
        eId: item.bundle.id,
        sortCoord: item.isHorizontal ? (dstBox?.cy ?? 0) : (dstBox?.cx ?? 0),
      });
      outgoingGroups.set(outKey, outList);

      const inKey = `${item.bundle.target}:${item.targetHandle}`;
      const inList = incomingGroups.get(inKey) ?? [];
      inList.push({
        eId: item.bundle.id,
        sortCoord: item.isHorizontal ? (srcBox?.cy ?? 0) : (srcBox?.cx ?? 0),
      });
      incomingGroups.set(inKey, inList);
    }
    const laneMeta = new Map<string, { laneIndex: number; laneCount: number }>();
    for (const group of outgoingGroups.values()) {
      group.sort((a, b) => a.sortCoord - b.sortCoord);
      group.forEach((item, idx) => {
        laneMeta.set(item.eId, { laneIndex: idx, laneCount: group.length });
      });
    }
    for (const group of incomingGroups.values()) {
      if (group.length <= 1) continue;
      group.sort((a, b) => a.sortCoord - b.sortCoord);
      group.forEach((item, idx) => {
        const cur = laneMeta.get(item.eId);
        if (!cur || group.length > cur.laneCount) {
          laneMeta.set(item.eId, { laneIndex: idx, laneCount: group.length });
        }
      });
    }

    const result: Edge[] = [];
    for (const { bundle, sourceHandle, targetHandle, isHorizontal } of placedBundles) {
      const primaryRel = bundle.primary.relation;
      const cfg = EDGE_STYLE_MAP[primaryRel] || EDGE_STYLE_MAP.cites;
      const isImpactEdge =
        hasImpact && bundle.items.some((item) => impactEdgeIds.has(item.edge.id));
      const dimEdge = hasImpact && !isImpactEdge;
      const lane = laneMeta.get(bundle.id) ?? { laneIndex: 0, laneCount: 1 };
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
      const showLabel =
        bundle.items.length > 1 ||
        primaryRel === "contradicts" ||
        primaryRel === "qualifies" ||
        primaryRel === "supersedes";

      const reducedMotion = prefersReducedMotion();
      const markerType = cfg.marker ?? MarkerType.ArrowClosed;
      const strokeColor = isImpactEdge ? "var(--color-impact-hit-border)" : cfg.stroke;

      result.push({
        id: bundle.id,
        type: "smartAvoid",
        source: bundle.source,
        target: bundle.target,
        sourceHandle,
        targetHandle,
        animated: !reducedMotion && (Boolean(cfg.animated) || isImpactEdge),
        markerStart: bundle.bidirectional
          ? { type: markerType, width: 14, height: 14, color: strokeColor }
          : undefined,
        markerEnd: { type: markerType, width: 14, height: 14, color: strokeColor },
        style: {
          stroke: strokeColor,
          strokeWidth: primaryRel === "contradicts" || isImpactEdge ? 1.85 : 1.35,
          strokeDasharray: cfg.dasharray,
          opacity: dimEdge ? 0.2 : 0.9,
        },
        data: {
          labelText: labelItems.map((item) => item.text).join(" · "),
          labelInk: cfg.labelInk,
          labelBg: cfg.labelBg,
          labelItems,
          bidirectional: bundle.bidirectional,
          dimmed: dimEdge,
          laneIndex: lane.laneIndex,
          laneCount: lane.laneCount,
          curveMode: isHorizontal ? "bezier" : "ortho",
          showLabel,
          onSelectEdge: isReplay ? undefined : handleSelectEdge,
        },
      });
    }
    return result;
  }, [detail, activeNodes, sourceEdges, isReplay, flowNodes, impactResult, t, handleSelectEdge]);

  const handleNodesChange = useCallback(
    (changes: NodeChange<Node<CanvasFlowNodeData>>[]) => {
      setFlowNodes((curr) => applyNodeChanges(changes, curr));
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
    [flowNodes, saveViewStates]
  );

  const handleConnect = useCallback((conn: Connection) => {
    if (conn.source && conn.target && conn.source !== conn.target) {
      setPendingLink({ src: conn.source, dst: conn.target });
    }
  }, []);

  const handleAutoLayout = async () => {
    if (!detail) return;
    const measuredDims: Record<string, Partial<NodeDimensions>> = {};
    for (const fn of flowNodes) {
      if (fn.measured?.width || fn.measured?.height) {
        measuredDims[fn.id] = {
          width: fn.measured.width,
          height: fn.measured.height,
        };
      }
    }
    const workspaceDir = useWorkspaceStore.getState().workspace?.workspace_dir;
    const positions = await computeAutoLayout(
      detail.canvas.id,
      activeNodes,
      detail.edges,
      detail.view_states,
      true,
      measuredDims
    );
    const current = useCanvasStore.getState();
    if (current.activeCanvasId !== detail.canvas.id || current.isApplyingHistory ||
      current.detail?.canvas.working_rev !== detail.canvas.working_rev ||
      useWorkspaceStore.getState().workspace?.workspace_dir !== workspaceDir) return;
    for (const [nodeId, pt] of Object.entries(positions)) {
      autoPosCacheRef.current.set(nodeId, pt);
    }
    setFlowNodes((curr) =>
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

  const edgeRoutingSnapshot = useMemo(() => {
    let anyDragging = false;
    const nodeBoxes = flowNodes.map((n) => {
      if (n.dragging) anyDragging = true;
      const isCapsule = n.data?.node?.kind === "capsule";
      return {
        id: n.id,
        x: n.position.x,
        y: n.position.y,
        width: n.measured?.width ?? (isCapsule ? 316 : 288),
        height: n.measured?.height ?? 180,
      };
    });
    return { nodeBoxes, anyDragging };
  }, [flowNodes]);

  if (!detail) return null;

  const nodeTitleById = new Map(activeNodes.map((n) => [n.id, n.title]));
  return (
    <div
      className="flex h-full w-full flex-col bg-surface-canvas"
      onDragOver={(e) => {
        if (!isReplay && e.dataTransfer.types.includes("Files")) {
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
        if (!isReplay) void handleCanvasDrop(e);
      }}
    >
      {/* Integrated Editorial Timeline & View Overlay Header (never overlaps nodes) */}
      <CanvasTimelineBar
        locale={locale}
        canvasTitle={detail.canvas.title}
        snapshots={snapshots}
        replaySnapshot={replaySnapshot}
        loadingReplay={loadingReplay}
        cleanArchitectureMode={cleanArchitectureMode}
        canFilterArchitecture={canFilterArchitecture}
        hasNodes={allActiveNodes.length > 0}
        onSelectVersion={(version) => void enterSnapshotReplay(version)}
        onCreateMilestone={(msg) => createMilestoneSnapshot(msg)}
        onToggleCleanMode={toggleCleanArchitectureMode}
      />

      {/* Architectural Drafting Paper Viewport (CSS Container Query root) */}
      <div className="mc-canvas-viewport @container/canvas relative min-h-0 flex-1">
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

      {/* Link Mode Banner (hidden when EdgeRelationPopover occupies top-center slot) */}
      {linkSourceNodeId && !pendingLink && !editingEdgeId && (
        <div className="absolute left-1/2 top-3.5 z-30 flex max-w-[calc(100%-24px)] -translate-x-1/2 items-center gap-2.5 rounded-full bg-accent-primary px-3.5 py-1.5 text-xs text-white shadow-sm">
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
            className="shrink-0 font-medium text-white/80 hover:text-white cursor-pointer"
          >
            Esc
          </button>
        </div>
      )}

      {/* Edge Relation Picker / Editor Popover */}
      {pendingLink && (
        <EdgeRelationPopover
          srcNodeId={nodeTitleById.get(pendingLink.src) || pendingLink.src}
          dstNodeId={nodeTitleById.get(pendingLink.dst) || pendingLink.dst}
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
            onSwitchEdge={(nextId) => setEditingEdgeId(nextId)}
            locale={locale}
            onCancel={() => setEditingEdgeId(null)}
            onSelect={async (relation, rationale) => {
              const updated = await updateEdge(targetEdge.id, { relation, rationale });
              if (updated) {
                setEditingEdgeId(null);
                pushToast(t.edgeRelations[relation], "success");
              }
            }}
            onDelete={async () => {
              const nextPeer = peerEdges.find((peer) => peer.id !== targetEdge.id);
              const ok = await deleteEdge(targetEdge.id);
              if (ok) {
                setEditingEdgeId(nextPeer ? nextPeer.id : null);
              }
            }}
          />
        );
      })()}

      <CanvasEdgeRoutingContext.Provider value={edgeRoutingSnapshot}>
      <ReactFlow
        key={detail.canvas.id}
        nodes={flowNodes}
        edges={flowEdges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        zoomOnDoubleClick={false}
        nodesDraggable={!applyingHistory && !isReplay}
        nodesConnectable={!isReplay}
        onNodesChange={handleNodesChange}
        onConnect={isReplay ? undefined : handleConnect}
        onEdgeClick={isReplay ? undefined : (_, edge) => handleSelectEdge(edge.id)}
        onNodeClick={(_, node) => {
          setEditingEdgeId(null);
          if (!isReplay && linkSourceNodeId) {
            if (linkSourceNodeId !== node.id) {
              setPendingLink({ src: linkSourceNodeId, dst: node.id });
            }
            return;
          }
          setSelectedNodeId(node.id);
          setRightPanelMode("auto");
        }}
        onNodeDoubleClick={(_, node) => {
          const nd = node.data as CanvasFlowNodeData;
          if (!isReplay && nd.node.kind === "capsule" && nd.capsule?.source_canvas_id) {
            void drillIntoCanvas(nd.capsule.source_canvas_id);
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
          if (!isReplay && now - prev.time < 320 && dist < 12 && !linkSourceNodeId) {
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
          setPendingLink(null);
          setEditingEdgeId(null);
          cancelLinkMode();
        }}
        fitView={!nodeFocusRequest}
        fitViewOptions={{
          padding: { top: "64px", right: "48px", bottom: fitViewBottomPadding, left: "48px" },
          maxZoom: 1,
        }}
        minZoom={0.25}
        maxZoom={1.8}
        proOptions={{ hideAttribution: true }}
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

      {/* Bottom Dock OR Impact Banner OR Expand Drawer (hidden in read-only Replay mode) */}
      {isReplay ? null : expandedResult ? (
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
