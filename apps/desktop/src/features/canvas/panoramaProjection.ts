import { MarkerType, type Edge, type Node } from "@xyflow/react";

import type { CapsulePreviewNode, NodeZone } from "../../api/types";
import type { CanvasFlowNodeData } from "./CanvasNodeCard";
import { estimateNodeDimensions, getNodeZone, isStructuralNode } from "./layout";

type Root = Node<CanvasFlowNodeData>;
export type ChildData = Pick<CanvasFlowNodeData, "locale" | "onOpenCapsuleChildNode"> & {
  child: CapsulePreviewNode;
  sourceCanvasId: string;
};

const TILE_WIDTH = 208;
const TILE_HEIGHT = 72;
const GUTTER = 68;
const ROW_GAP = 28;
const PADDING = 20;
const HEADER = 68;

export function rootDimensions(root: Root, reserveFullSize = false) {
  const { node, capsulePreview, capsule } = root.data;
  const estimated = estimateNodeDimensions(node, capsulePreview, Boolean(capsule?.contract.constraints?.length));
  const width = root.width ?? root.measured?.width ?? estimated.width;
  const height = root.height ?? root.measured?.height ?? estimated.height;
  if (!reserveFullSize || root.type === "subsystemGroup") return { width, height };
  return { width: Math.max(width, estimated.width), height: Math.max(height, estimated.height) };
}

export function panoramaZone(root: Root): NodeZone {
  return getNodeZone(root.data.node) ?? (isStructuralNode(root.data.node) ? "core" : "external");
}

// Keep the original graph and its persisted positions separate from parent-relative coordinates.
export function projectPanorama(roots: Root[], unfoldedIds: readonly string[]) {
  const unfolded = new Set(unfoldedIds);
  const children: Node<ChildData>[] = [];
  const edges: Edge[] = [];
  const projected = roots.map((root): Root => {
    const { capsulePreview: preview, node, locale, onOpenCapsuleChildNode } = root.data;
    const base = { ...root, draggable: false, connectable: false, deletable: false };
    if (!unfolded.has(root.id) || node.kind !== "capsule" || node.status !== "active" || !preview?.nodes.length) {
      return base;
    }

    const rows = Math.ceil(preview.nodes.length / 2);
    const width = 2 * (TILE_WIDTH + PADDING) + GUTTER;
    const height = HEADER + rows * TILE_HEIGHT + (rows - 1) * ROW_GAP + PADDING;
    const local = new Map<string, Node<ChildData>>();
    const prefix = `preview:${encodeURIComponent(root.id)}:`;
    preview.nodes.forEach((child, i) => {
      const tile: Node<ChildData> = {
        id: prefix + encodeURIComponent(child.id),
        type: "subsystemChild",
        parentId: root.id,
        extent: "parent",
        position: {
          x: PADDING + (i % 2) * (TILE_WIDTH + GUTTER),
          y: HEADER + Math.floor(i / 2) * (TILE_HEIGHT + ROW_GAP),
        },
        width: TILE_WIDTH, height: TILE_HEIGHT, measured: { width: TILE_WIDTH, height: TILE_HEIGHT },
        draggable: false, selectable: false, connectable: false, deletable: false, focusable: false,
        zIndex: 3,
        data: { child, locale, sourceCanvasId: preview.source_canvas_id, onOpenCapsuleChildNode },
      };
      children.push(tile);
      local.set(child.id, tile);
    });

    for (const edge of preview.edges) {
      const source = local.get(edge.src_id);
      const target = local.get(edge.dst_id);
      if (!source || !target) continue;
      // Inward-facing ports keep long connections in the gutter, clear of other rows.
      const stroke = "var(--color-capsule-accent)";
      edges.push({
        id: prefix + encodeURIComponent(edge.id),
        type: "smoothstep",
        source: source.id, target: target.id,
        sourceHandle: source.position.x === PADDING ? "right-src" : "left-src",
        targetHandle: target.position.x === PADDING ? "right-tgt" : "left-tgt",
        zIndex: 2, selectable: false, deletable: false, focusable: false,
        style: { stroke, strokeWidth: 1.3, opacity: 0.62 },
        markerEnd: { type: MarkerType.ArrowClosed, width: 12, height: 12, color: stroke },
        ariaLabel: edge.rationale || edge.relation,
        data: { relation: edge.relation, rationale: edge.rationale },
      });
    }
    return {
      ...base, type: "subsystemGroup", width, height, measured: { width, height },
      data: { ...root.data, isCapsuleUnfolded: true },
    };
  });

  // Three vertical lanes over one horizontal foundation. Reserve full card dimensions
  // even at overview zoom so zooming back in cannot make adjacent cards collide.
  let x = 48;
  let bottom = 64;
  for (const zone of ["entry", "core", "external", "crosscutting"] as const) {
    const lane = projected.filter((root) => panoramaZone(root) === zone);
    if (!lane.length) continue;
    const horizontal = zone === "crosscutting";
    // Retain the reading order of the layered view within each zone.
    lane.sort((a, b) => horizontal
      ? a.position.x - b.position.x
      : a.position.y - b.position.y || a.position.x - b.position.x);
    if (horizontal) x = 48;
    let y = horizontal ? bottom + 120 : 64;
    let laneWidth = 0;
    for (const root of lane) {
      const { width, height } = rootDimensions(root, true);
      root.position = { x, y };
      laneWidth = Math.max(laneWidth, width);
      bottom = Math.max(bottom, y + height);
      if (horizontal) x += width + 108;
      else y += height + 84;
    }
    x += laneWidth + 140;
  }
  return { roots: projected, children, edges };
}
