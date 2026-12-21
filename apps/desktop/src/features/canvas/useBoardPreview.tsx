import { MarkerType, type Edge, type Node } from "@xyflow/react";
import { useMemo, useRef } from "react";
import { deriveApprovalGhostPreview } from "./approvalPreview";
import { type CanvasFlowNodeData, type NodeApprovalState } from "./CanvasNodeCard";
import { rootDimensions } from "./panoramaProjection";
import { type NodeBox } from "./SmartAvoidEdge";
import { prefersReducedMotion } from "./boardStyles";
import { type useBoardInteractions } from "./useBoardInteractions";

export function useBoardPreview(model: NonNullable<ReturnType<typeof useBoardInteractions>>) {
  const {
    locale, detail, pendingApproval, approvalDraftEdits, approvalCanvasId, isReplay, readOnly,
    activeNodes, t, projection, flowNodes, anyDragging, flowEdges,
  } = model;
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

  return { ...model, edgeRoutingSnapshot, approvalPreview, renderedFlowNodes, renderedFlowEdges, hasGhostSummary };
}
