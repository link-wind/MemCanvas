import type { EdgeModel, EdgeRelation } from "../../api/types";

export const EDGE_RELATION_PRIORITY: Record<EdgeRelation, number> = {
  contradicts: 0,
  qualifies: 1,
  depends_on: 2,
  implements: 3,
  supports: 4,
  supersedes: 5,
  references: 6,
  cites: 7,
};

export interface BundledEdgeItem {
  edge: EdgeModel;
  srcId: string;
  dstId: string;
  direction: "forward" | "reverse";
}

export interface BundledCanvasEdge {
  id: string;
  pairKey: string;
  source: string;
  target: string;
  primary: EdgeModel;
  bidirectional: boolean;
  items: BundledEdgeItem[];
}

export function parseIntraCanvasEdge(
  canvasId: string,
  edge: EdgeModel,
  validNodeIds: Set<string>
): { srcId: string; dstId: string } | null {
  if (edge.status === "archived") return null;
  const srcParts = edge.src_ref.split(":");
  const dstParts = edge.dst_ref.split(":");
  const srcCanvas = srcParts[0]?.split("@")[0];
  const dstCanvas = dstParts[0]?.split("@")[0];
  const srcId = srcParts[1];
  const dstId = dstParts[1];
  if (
    srcCanvas !== canvasId ||
    dstCanvas !== canvasId ||
    !srcId ||
    !dstId ||
    srcId === dstId ||
    !validNodeIds.has(srcId) ||
    !validNodeIds.has(dstId)
  ) {
    return null;
  }
  return { srcId, dstId };
}

export function undirectedPairKey(a: string, b: string): string {
  return a < b ? `${a}::${b}` : `${b}::${a}`;
}

/**
 * Visually merge multiple active edges connecting the same pair of nodes into a
 * single wire while preserving every underlying semantic edge for inspection,
 * editing, impact highlighting, and contract linting.
 */
export function bundleCanvasEdges(
  canvasId: string,
  edges: EdgeModel[],
  validNodeIds: Set<string>
): BundledCanvasEdge[] {
  const seenDirectedRel = new Set<string>();
  const groups = new Map<string, Array<{ edge: EdgeModel; srcId: string; dstId: string }>>();

  for (const edge of edges) {
    const parsed = parseIntraCanvasEdge(canvasId, edge, validNodeIds);
    if (!parsed) continue;
    const dedupeKey = `${parsed.srcId}->${parsed.dstId}:${edge.relation}`;
    if (seenDirectedRel.has(dedupeKey)) continue;
    seenDirectedRel.add(dedupeKey);

    const key = undirectedPairKey(parsed.srcId, parsed.dstId);
    const list = groups.get(key) ?? [];
    list.push({ edge, srcId: parsed.srcId, dstId: parsed.dstId });
    groups.set(key, list);
  }

  const bundles: BundledCanvasEdge[] = [];
  for (const [pairKey, rawItems] of groups.entries()) {
    rawItems.sort((a, b) => {
      const pa = EDGE_RELATION_PRIORITY[a.edge.relation] ?? 99;
      const pb = EDGE_RELATION_PRIORITY[b.edge.relation] ?? 99;
      if (pa !== pb) return pa - pb;
      if (a.srcId !== b.srcId) return a.srcId.localeCompare(b.srcId);
      return a.edge.id.localeCompare(b.edge.id);
    });

    const primaryEntry = rawItems[0];
    const source = primaryEntry.srcId;
    const target = primaryEntry.dstId;
    const items: BundledEdgeItem[] = rawItems.map((entry) => ({
      edge: entry.edge,
      srcId: entry.srcId,
      dstId: entry.dstId,
      direction: entry.srcId === source && entry.dstId === target ? "forward" : "reverse",
    }));
    const bidirectional = items.some((item) => item.direction === "reverse");

    bundles.push({
      id: primaryEntry.edge.id,
      pairKey,
      source,
      target,
      primary: primaryEntry.edge,
      bidirectional,
      items,
    });
  }

  return bundles;
}
