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

import type { EdgeRelation } from "../../api/types";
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
} from "./CanvasNodeCard";
import { EdgeRelationPopover } from "./EdgeRelationPopover";
import { ExpandCapsuleDrawer } from "./ExpandCapsuleDrawer";
import { ImpactRippleBanner } from "./ImpactRippleBanner";
import { SmartAvoidEdge } from "./SmartAvoidEdge";
import { bundleCanvasEdges, parseIntraCanvasEdge, undirectedPairKey } from "./edgeBundling";
import {
  computeArchitecturalZones,
  computeAutoLayout,
  estimateNodeDimensions,
  isOverviewRootNode,
  isStructuralNode,
  type NodeDimensions,
} from "./layout";

const EDGE_STYLE_MAP: Record<
  EdgeRelation,
  { stroke: string; labelInk: string; labelBg: string; dashed?: boolean; animated?: boolean }
> = {
  contradicts: {
    stroke: "#ef4444",
    labelInk: "#dc2626",
    labelBg: "#fef2f2",
    dashed: true,
    animated: true,
  },
  qualifies: {
    stroke: "#d97706",
    labelInk: "#b45309",
    labelBg: "#fffbeb",
    dashed: true,
  },
  supports: {
    stroke: "#10b981",
    labelInk: "#047857",
    labelBg: "#ecfdf5",
  },
  supersedes: {
    stroke: "#f59e0b",
    labelInk: "#b45309",
    labelBg: "#fffbeb",
    dashed: true,
  },
  depends_on: {
    stroke: "#6366f1",
    labelInk: "#4338ca",
    labelBg: "#eef2ff",
  },
  implements: {
    stroke: "#10b981",
    labelInk: "#047857",
    labelBg: "#ecfdf5",
  },
  references: {
    stroke: "#94a3b8",
    labelInk: "#475569",
    labelBg: "#f8fafc",
  },
  cites: {
    stroke: "#94a3b8",
    labelInk: "#4b5563",
    labelBg: "#ffffff",
  },
};

const nodeTypes = { memNode: CanvasNodeCard };
const edgeTypes = { smartAvoid: SmartAvoidEdge };

function CanvasBoardInner() {
  const { screenToFlowPosition, fitView, getInternalNode } = useReactFlow();

  const locale = useWorkspaceStore((s) => s.locale);
  const client = useWorkspaceStore((s) => s.client);
  const showMiniMap = useWorkspaceStore((s) => s.showMiniMap);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const setRightSidebarOpen = useWorkspaceStore((s) => s.setRightSidebarOpen);

  const detail = useCanvasStore((s) => s.detail);
  const applyingHistory = useCanvasStore((s) => s.isApplyingHistory);
  const lintResult = useCanvasStore((s) => s.lintResult);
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

  const resolveSourceRef = useInspectorStore((s) => s.resolveSourceRef);
  const setRightPanelMode = useInspectorStore((s) => s.setRightPanelMode);
  const uploadWorkspaceArtifact = useInspectorStore((s) => s.uploadWorkspaceArtifact);
  const pendingApproval = useInspectorStore((s) => s.pendingApproval);
  const approvalCanvasId = useInspectorStore((s) => s.runScope?.canvasId);

  const openQuickAddNodeModal = useModalStore((s) => s.openQuickAddNodeModal);
  const openPackModal = useModalStore((s) => s.openPackModal);

  const activeNodes = useMemo(
    () => (detail ? detail.nodes.filter((n) => n.status !== "archived") : []),
    [detail]
  );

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
        duration: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 220,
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
    autoPosCacheRef.current.clear();
    dragStartPositions.current.clear();
    lastAutoLaidOutSigRef.current = null;
  }, [detail?.canvas.id]);

  const topologySig = useMemo(() => {
    if (!detail) return "";
    const nodeSig = activeNodes
      .map((n) => `${n.id}:${n.kind}:${isOverviewRootNode(n) ? 1 : 0}`)
      .sort()
      .join(",");
    const edgeSig = detail.edges
      .filter((e) => e.status !== "archived")
      .map((e) => `${e.src_ref}->${e.dst_ref}:${e.relation}`)
      .sort()
      .join(",");
    return `${detail.canvas.id}|${nodeSig}|${edgeSig}`;
  }, [detail, activeNodes]);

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
      (missingNodes.length > 0 || (topologyChanged && hasUnpinned));

    if (!shouldAutoLayout && !applyingHistory) {
      lastAutoLaidOutSigRef.current = topologySig;
    }

    const impactHits = new Set(impactResult?.affected_node_ids ?? []);
    const impactSources = new Set(impactResult?.source_node_ids ??
      (impactResult?.source_node_id ? [impactResult.source_node_id] : []));
    const staleSet = new Set(lintResult?.stale_artifact_node_ids ?? []);

    const buildNodes = async () => {
      let autoPos: Record<string, { x: number; y: number }> = {};
      let persistedAny = false;
      if (shouldAutoLayout) {
        try {
          autoPos = await computeAutoLayout(
            detail.canvas.id,
            activeNodes,
            detail.edges,
            detail.view_states,
            false
          );
        } catch (error) {
          if (!cancelled) console.warn("Canvas auto-layout failed", error);
        }
        if (cancelled) return;
      }

      const { detail: latestDetail, isApplyingHistory } = useCanvasStore.getState();
      if (shouldAutoLayout && (
        latestDetail?.canvas.id !== detail.canvas.id ||
        latestDetail.canvas.working_rev !== detail.canvas.working_rev ||
        isApplyingHistory
      )) return;
      const latestViewStates =
        latestDetail?.canvas.id === detail.canvas.id ? latestDetail.view_states : detail.view_states;
      const latestViewMap = new Map(latestViewStates.map((v) => [v.node_id, v]));

      if (shouldAutoLayout && Object.keys(autoPos).length > 0) {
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
        const pos = autoPt
          ? autoPt
          : vs
            ? { x: vs.x, y: vs.y }
            : cached || { x: 60 + (idx % 3) * 320, y: 60 + Math.floor(idx / 3) * 220 };
        const capId =
          typeof n.metadata.capsule_id === "string" ? n.metadata.capsule_id : undefined;

        let impactRole: NodeImpactRole = "none";
        if (impactResult && impactResult.source_node_id) {
          if (impactSources.has(n.id)) impactRole = "source";
          else if (impactHits.has(n.id)) impactRole = "hit";
          else impactRole = "dimmed";
        }

        return {
          id: n.id,
          type: "memNode",
          position: pos,
          selected: n.id === selectedNodeId,
          data: {
            node: n,
            capsule: capId ? detail.imported_capsules[capId] : undefined,
            isApprovalTarget: approvalTargetIds.has(n.id),
            impactRole,
            isStale: staleSet.has(n.id),
            isLinkSource: linkSourceNodeId === n.id,
            isLinkTarget: Boolean(linkSourceNodeId) && linkSourceNodeId !== n.id,
            locale,
            resolveArtifactUrl: client ? (uri) => client.artifactRawUrl(uri) : undefined,
            onExpandCapsule: (cid) => void expandCapsule(cid),
            onOpenSourceRef: (ref) => void resolveSourceRef(ref),
            onInspectNode: (nid) => {
              setSelectedNodeId(nid);
              setRightPanelMode("auto");
              setRightSidebarOpen(true);
            },
            onDropFileOnNode: (nid, file) => void handleDropFileOnNode(nid, file),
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
            duration: 180,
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
    topologySig,
    applyingHistory,
    approvalTargetIds,
    lintResult,
    client,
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

  const zoneGuide = useMemo(() => {
    if (flowNodes.length < 2) return null;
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
  }, [flowNodes]);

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
    const hasImpact = Boolean(impactResult);
    const bundled = bundleCanvasEdges(detail.canvas.id, detail.edges, validIds);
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
        const crossZone = isStructuralNode(srcNode) !== isStructuralNode(dstNode);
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
    for (const { bundle, sourceHandle, targetHandle } of placedBundles) {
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

      result.push({
        id: bundle.id,
        type: "smartAvoid",
        source: bundle.source,
        target: bundle.target,
        sourceHandle,
        targetHandle,
        animated: Boolean(cfg.animated) || isImpactEdge,
        markerStart: bundle.bidirectional
          ? { type: MarkerType.ArrowClosed, color: cfg.stroke }
          : undefined,
        markerEnd: { type: MarkerType.ArrowClosed, color: cfg.stroke },
        style: {
          stroke: cfg.stroke,
          strokeWidth: primaryRel === "contradicts" || isImpactEdge ? 2 : 1.5,
          strokeDasharray: cfg.dashed ? "5 4" : undefined,
          opacity: dimEdge ? 0.14 : 0.9,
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
          onSelectEdge: handleSelectEdge,
        },
      });
    }
    return result;
  }, [detail, activeNodes, flowNodes, impactResult, t, handleSelectEdge]);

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
        duration: 220,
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

  if (!detail) return null;

  const nodeTitleById = new Map(activeNodes.map((n) => [n.id, n.title]));
  return (
    <div
      className="relative h-full w-full bg-surface-subtle"
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("Files")) {
          e.preventDefault();
          setCanvasDragOver(true);
        }
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as globalThis.Node | null)) {
          setCanvasDragOver(false);
        }
      }}
      onDrop={(e) => void handleCanvasDrop(e)}
    >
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

      {/* Link Mode Banner (shown ONLY while actively linking) */}
      {linkSourceNodeId && (
        <div className="absolute left-1/2 top-3.5 z-30 flex -translate-x-1/2 items-center gap-2.5 rounded-full bg-accent-primary px-3.5 py-1.5 text-xs text-white shadow-sm">
          <span>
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
            className="font-medium text-ink-faint hover:text-white cursor-pointer"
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

      <ReactFlow
        key={detail.canvas.id}
        nodes={flowNodes}
        edges={flowEdges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        zoomOnDoubleClick={false}
        nodesDraggable={!applyingHistory}
        onNodesChange={handleNodesChange}
        onConnect={handleConnect}
        onEdgeClick={(_, edge) => handleSelectEdge(edge.id)}
        onNodeClick={(_, node) => {
          setEditingEdgeId(null);
          if (linkSourceNodeId) {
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
          if (nd.node.kind === "capsule" && nd.capsule?.source_canvas_id) {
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
          if (now - prev.time < 320 && dist < 12 && !linkSourceNodeId) {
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
          padding: { top: "64px", right: "48px", bottom: "96px", left: "48px" },
          maxZoom: 1,
        }}
        minZoom={0.25}
        maxZoom={1.8}
        proOptions={{ hideAttribution: true }}
      >
        <Background variant={BackgroundVariant.Dots} gap={22} size={1} color="#dce1e8" />
        {zoneGuide && (
          <ViewportPortal>
            <div className="pointer-events-none select-none">
              <div
                style={{
                  position: "absolute",
                  transform: `translate(${zoneGuide.backbone.minX}px, ${zoneGuide.backbone.minY - 34}px)`,
                }}
                className="text-[11px] font-semibold uppercase tracking-[0.06em] text-ink-faint"
              >
                {locale === "zh" ? "架构层级 · 自顶向下" : "Architecture · Top Down"}
              </div>
              <div
                style={{
                  position: "absolute",
                  transform: `translate(${zoneGuide.annotations.minX}px, ${zoneGuide.backbone.minY - 34}px)`,
                }}
                className="text-[11px] font-semibold uppercase tracking-[0.06em] text-ink-faint"
              >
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
                className="w-px border-l border-dashed border-border-default/80"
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
              if (k === "capsule") return "#818cf8";
              if (k === "module") return "#3b82f6";
              if (k === "artifact") return "#10b981";
              if (k === "reference") return "#64748b";
              if (k === "evidence") return "#38bdf8";
              if (k === "decision") return "#a78bfa";
              return "#94a3b8";
            }}
            maskColor="rgba(248, 249, 251, 0.72)"
          />
        )}
      </ReactFlow>

      {/* Bottom Dock OR Impact Banner OR Expand Drawer */}
      {expandedResult ? (
        <ExpandCapsuleDrawer
          expandedResult={expandedResult}
          locale={locale}
          onOpenSourceRef={(ref) => void resolveSourceRef(ref)}
          onClose={clearExpandedResult}
        />
      ) : impactResult ? (
        <ImpactRippleBanner impact={impactResult} locale={locale} onExit={clearImpact} />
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
  );
}

export function CanvasBoard() {
  return (
    <ReactFlowProvider>
      <CanvasBoardInner />
    </ReactFlowProvider>
  );
}
