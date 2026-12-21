import { useNodesInitialized, useStore, type Node } from "@xyflow/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useMemorySelection } from "../memory/MemoryActions";
import { getNodeZone, isOverviewRootNode } from "./layout";
import { prefersReducedMotion } from "./boardStyles";
import { type useBoardProjection } from "./useBoardProjection";

export function useBoardViewport(model: NonNullable<ReturnType<typeof useBoardProjection>>) {
  const {
    fitView, getInternalNode, setRightSidebarOpen, linked, detail, workspaceDir, replaySnapshot,
    nodeFocusRequest, expandedResult, impactResult, setSelectedNodeId, attachNodeArtifact,
    setRightPanelMode, uploadWorkspaceArtifact, unfoldedIds, projecting, readOnly, sourceEdges,
    activeNodes, flowNodes, capsuleDimensions, setIsLayoutAnimating,
  } = model;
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
  // The same board moves between a portal in the desk and the editor. React
  // Flow can measure cards while its viewport is still detached and 0 × 0.
  const slot = useWorkspaceStore(s => s.activePage === "canvas" ? "editor" :
    s.activePage === "bots" && s.deskTool === "canvas" ? "desk" : null);
  const sized = useStore(s => s.width > 0 && s.height > 0 && !!s.panZoom);
  const scopeKey = JSON.stringify([workspaceDir, detail?.canvas.id, projecting ? unfoldedIds : null]);
  const fittedScope = useRef<string | null>(null);
  const hasFocusTarget = flowNodes.some((node) => node.id === nodeFocusRequest?.nodeId);
  const fitViewBottomPadding = expandedResult ? "260px" : impactResult ? "120px" : "96px";
  useEffect(() => {
    if (!slot || !sized || fittedScope.current === scopeKey || !nodesInitialized || !flowNodes.length) return;
    if (hasFocusTarget) {
      fittedScope.current = scopeKey;
      return;
    }
    const frame = window.requestAnimationFrame(() => {
      const initial = fittedScope.current === null;
      fittedScope.current = scopeKey;
      void fitView({
        padding: { top: projecting ? "108px" : "64px", right: "48px", bottom: fitViewBottomPadding, left: "48px" },
        maxZoom: 1,
        duration: initial || prefersReducedMotion() ? 0 : 220,
      });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [slot, sized, scopeKey, nodesInitialized, flowNodes, fitView, hasFocusTarget, projecting, fitViewBottomPadding]);
  const lastNodeFocus = useRef<typeof nodeFocusRequest>(null);
  useEffect(() => {
    if (
      !slot || !sized ||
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
  }, [slot, sized, fitView, getInternalNode, hasFocusTarget, nodesInitialized, nodeFocusRequest, flowNodes]);
  const [pendingLink, setPendingLink] = useState<{ src: string; dst: string; anchor?: { x: number; y: number } | null } | null>(null);
  const [editingEdgeId, setEditingEdgeId] = useState<string | null>(null);
  const [edgeAnchor, setEdgeAnchor] = useState<{ x: number; y: number } | null>(null);
  const [isConnecting, setIsConnecting] = useState(false);
  const [multiSelectedIds, setMultiSelectedIds] = useState<string[]>([]);
  const [memorySelection, setMemorySelection] = useMemorySelection();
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

  useEffect(() => {
    if (nodeFocusRequest) clearMultiSelection();
  }, [nodeFocusRequest, clearMultiSelection]);

  // An explicit clear in the reference bar also releases the graph selection.
  // Never turn checkbox selections into canvas edit or delete targets.
  useEffect(() => {
    if (linked && multiSelectedIds.length > 1 && !memorySelection.length) clearMultiSelection();
  }, [linked, memorySelection, multiSelectedIds, clearMultiSelection]);

  const handleSelectionChange = useCallback(
    ({ nodes: selNodes }: { nodes: Node[] }) => {
      const next = selNodes.length > 1 ? selNodes.map((n) => n.id).sort() : [];
      if (linked && !readOnly && next.length > 1) setMemorySelection(next);
      setMultiSelectedIds((prev) =>
        prev.length === next.length && prev.every((id, idx) => id === next[idx]) ? prev : next
      );
    },
    [linked, readOnly, setMemorySelection]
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

  return {
    ...model, layoutAnimationTimer, layoutScope, slot, pendingLink, setPendingLink, editingEdgeId,
    setEditingEdgeId, edgeAnchor, setEdgeAnchor, isConnecting, setIsConnecting, multiSelectedIds,
    contextMenu, setContextMenu, canvasDragOver, setCanvasDragOver, viewportRef, lastPointerRef,
    dragStartPositions, autoPosCacheRef, lastAutoLaidOutSigRef, lastPaneClickRef, clearMultiSelection,
    handleSelectionChange, clientToViewportPoint, topologySig, handleDropFileOnNode,
  };
}
