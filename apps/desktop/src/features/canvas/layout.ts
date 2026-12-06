import type { EdgeModel, NodeModel, ViewStateModel } from "../../api/types";

type ElkInstance = {
  layout: (graph: Record<string, unknown>) => Promise<{
    children?: Array<{ id: string; x?: number; y?: number }>;
  }>;
};

let elkInstancePromise: Promise<ElkInstance> | null = null;

async function getElkInstance(): Promise<ElkInstance> {
  if (!elkInstancePromise) {
    elkInstancePromise = import("elkjs/lib/elk.bundled.js").then(
      (mod) => new mod.default() as unknown as ElkInstance
    );
  }
  return elkInstancePromise;
}

export interface PositionedPoint {
  x: number;
  y: number;
}

export interface NodeDimensions {
  width: number;
  height: number;
}

export function estimateNodeDimensions(node: NodeModel): NodeDimensions {
  const hasImage = Boolean(node.attachments?.some((a) => a.type === "image"));
  const attCount = node.attachments?.length ?? 0;
  const isCapsule = node.kind === "capsule";
  const hasSourceRef = Boolean(node.source_ref);

  const width = isCapsule || hasImage ? 316 : 288;
  let height = 162;
  if (hasImage) {
    height = 356;
  } else if (isCapsule) {
    height = 258;
  } else {
    if (attCount > 0) height += 36 + Math.min(attCount - 1, 2) * 14;
    if (hasSourceRef) height += 24;
    if ((node.content?.length ?? 0) > 65) height += 18;
  }
  return { width, height };
}

const SUPPORT_ATTACHMENT_RELATIONS = new Set([
  "implements",
  "supports",
  "qualifies",
  "contradicts",
]);

function hasLayoutPath(adj: Map<string, Set<string>>, from: string, target: string): boolean {
  if (from === target) return true;
  const visited = new Set<string>([from]);
  const queue = [from];
  while (queue.length > 0) {
    const cur = queue.shift()!;
    const nexts = adj.get(cur);
    if (!nexts) continue;
    for (const nxt of nexts) {
      if (nxt === target) return true;
      if (!visited.has(nxt)) {
        visited.add(nxt);
        queue.push(nxt);
      }
    }
  }
  return false;
}

/**
 * Compute incremental layered architectural tree layout using ELK.js while strictly
 * preserving coordinates of `pinned_by_user = true` nodes.
 * Semantic modifier relations (implements/supports/qualifies/contradicts) are oriented
 * downward beneath the core module/decision they support so the visual hierarchy stays
 * top-down (without mutating actual semantic edge directions).
 */
export async function computeAutoLayout(
  canvasId: string,
  nodes: NodeModel[],
  edges: EdgeModel[],
  viewStates: ViewStateModel[],
  forceAll = false,
  measuredDims: Record<string, Partial<NodeDimensions>> = {}
): Promise<Record<string, PositionedPoint>> {
  const existingMap = new Map(viewStates.map((v) => [v.node_id, v]));
  const nodeIds = new Set(nodes.map((n) => n.id));

  const candidatePairs: Array<{
    id: string;
    u: string;
    v: string;
    priority: number;
  }> = [];

  for (const e of edges) {
    if (e.status === "archived") continue;
    const srcParts = e.src_ref.split(":");
    const dstParts = e.dst_ref.split(":");
    const srcCanvas = srcParts[0]?.split("@")[0];
    const dstCanvas = dstParts[0]?.split("@")[0];
    const srcId = srcParts[1];
    const dstId = dstParts[1];
    if (
      srcCanvas === canvasId &&
      dstCanvas === canvasId &&
      srcId !== dstId &&
      nodeIds.has(srcId) &&
      nodeIds.has(dstId)
    ) {
      const flipForTree = SUPPORT_ATTACHMENT_RELATIONS.has(e.relation);
      const u = flipForTree ? dstId : srcId;
      const v = flipForTree ? srcId : dstId;
      const priority =
        e.relation === "depends_on" || e.relation === "supersedes"
          ? 0
          : e.relation === "references" || e.relation === "cites"
            ? 1
            : 2;
      candidatePairs.push({ id: e.id, u, v, priority });
    }
  }

  candidatePairs.sort((a, b) => a.priority - b.priority);

  const elkEdges: Array<{ id: string; sources: string[]; targets: string[] }> = [];
  const seenEdgeKeys = new Set<string>();
  const layoutAdj = new Map<string, Set<string>>();

  for (const cand of candidatePairs) {
    const key = `${cand.u}->${cand.v}`;
    if (seenEdgeKeys.has(key)) continue;
    // Skip layout orientation if it would close a cycle against higher-priority tree links
    if (hasLayoutPath(layoutAdj, cand.v, cand.u)) continue;
    seenEdgeKeys.add(key);
    elkEdges.push({ id: cand.id, sources: [cand.u], targets: [cand.v] });
    const set = layoutAdj.get(cand.u) ?? new Set<string>();
    set.add(cand.v);
    layoutAdj.set(cand.u, set);
  }

  const graph = {
    id: canvasId,
    layoutOptions: {
      "elk.algorithm": "layered",
      "elk.direction": "DOWN",
      "elk.edgeRouting": "ORTHOGONAL",
      "elk.layered.layering.strategy": "NETWORK_SIMPLEX",
      "elk.layered.nodePlacement.strategy": "BRANDES_KOEPF",
      "elk.layered.nodePlacement.bk.fixedAlignment": "BALANCED",
      "elk.layered.crossingMinimization.strategy": "LAYER_SWEEP",
      "elk.layered.thoroughness": "16",
      "elk.spacing.nodeNode": "96",
      "elk.layered.spacing.nodeNodeBetweenLayers": "124",
      "elk.spacing.edgeNode": "44",
      "elk.layered.spacing.edgeNodeBetweenLayers": "44",
      "elk.spacing.edgeEdge": "26",
      "elk.layered.spacing.edgeEdgeBetweenLayers": "26",
      "elk.layered.mergeEdges": "false",
    },
    children: nodes.map((n) => {
      const est = estimateNodeDimensions(n);
      const measured = measuredDims[n.id];
      return {
        id: n.id,
        width: Math.max(est.width, Math.ceil(measured?.width ?? 0)),
        height: Math.max(est.height, Math.ceil(measured?.height ?? 0)),
      };
    }),
    edges: elkEdges,
  };

  const elk = await getElkInstance();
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
