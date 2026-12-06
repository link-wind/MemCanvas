import ELK from "elkjs/lib/elk.bundled.js";

import type { EdgeModel, NodeModel, ViewStateModel } from "../../api/types";

const elk = new ELK();

export interface PositionedPoint {
  x: number;
  y: number;
}

/**
 * Compute incremental layered layout using ELK.js while strictly preserving
 * coordinates of any node marked `pinned_by_user = true`.
 */
export async function computeAutoLayout(
  canvasId: string,
  nodes: NodeModel[],
  edges: EdgeModel[],
  viewStates: ViewStateModel[],
  forceAll = false
): Promise<Record<string, PositionedPoint>> {
  const existingMap = new Map(viewStates.map((v) => [v.node_id, v]));
  const nodeIds = new Set(nodes.map((n) => n.id));

  const elkEdges: Array<{ id: string; sources: string[]; targets: string[] }> = [];
  for (const e of edges) {
    const srcParts = e.src_ref.split(":");
    const dstParts = e.dst_ref.split(":");
    const srcCanvas = srcParts[0]?.split("@")[0];
    const dstCanvas = dstParts[0]?.split("@")[0];
    const srcId = srcParts[1];
    const dstId = dstParts[1];
    if (srcCanvas === canvasId && dstCanvas === canvasId && nodeIds.has(srcId) && nodeIds.has(dstId)) {
      elkEdges.push({ id: e.id, sources: [srcId], targets: [dstId] });
    }
  }

  const graph = {
    id: canvasId,
    layoutOptions: {
      "elk.algorithm": "layered",
      "elk.direction": "DOWN",
      "elk.spacing.nodeNode": "64",
      "elk.layered.spacing.nodeNodeBetweenLayers": "88",
    },
    children: nodes.map((n) => {
      const hasImage = Boolean(n.attachments?.some((a) => a.type === "image"));
      const hasOtherAtt = Boolean(n.attachments && n.attachments.length > 0);
      return {
        id: n.id,
        width: n.kind === "capsule" || hasImage ? 310 : 276,
        height: hasImage ? 340 : n.kind === "capsule" ? 184 : hasOtherAtt ? 176 : 136,
      };
    }),
    edges: elkEdges,
  };

  const laidOut = await elk.layout(graph);
  const result: Record<string, PositionedPoint> = {};
  for (const child of laidOut.children || []) {
    const prev = existingMap.get(child.id);
    if (!forceAll && prev && prev.pinned_by_user) {
      result[child.id] = { x: prev.x, y: prev.y };
    } else {
      result[child.id] = { x: Math.round(child.x ?? 40), y: Math.round(child.y ?? 40) };
    }
  }
  return result;
}
