import type { CanvasModel, CapsuleModel, HierarchyEdgeItem } from "../api/types";

export interface CanvasTreeRow {
  key: string;
  canvas: CanvasModel;
  depth: number;
  parentId: string | null;
  importedVersion: number | null;
  childCount: number;
}

export interface GroupedCapsuleEntry {
  sourceCanvasId: string;
  latest: CapsuleModel;
  versions: CapsuleModel[];
}

/**
 * Build a cycle-safe tree of canvases from workspace capsule import links.
 * Multi-parent sub-canvases appear cleanly under each importing parent.
 */
export function buildCanvasHierarchyTree(
  canvases: CanvasModel[],
  hierarchyEdges: HierarchyEdgeItem[] = []
): CanvasTreeRow[] {
  if (canvases.length === 0) return [];

  const byId = new Map(canvases.map((c) => [c.id, c]));
  const childrenMap = new Map<string, Array<{ childId: string; version: number }>>();
  const hasParent = new Set<string>();

  for (const edge of hierarchyEdges) {
    if (edge.container_canvas_id === edge.source_canvas_id) continue;
    if (!byId.has(edge.container_canvas_id) || !byId.has(edge.source_canvas_id)) continue;

    hasParent.add(edge.source_canvas_id);
    const list = childrenMap.get(edge.container_canvas_id) ?? [];
    const existing = list.find((item) => item.childId === edge.source_canvas_id);
    if (existing) {
      existing.version = Math.max(existing.version, edge.source_version);
    } else {
      list.push({ childId: edge.source_canvas_id, version: edge.source_version });
    }
    childrenMap.set(edge.container_canvas_id, list);
  }

  let roots = canvases.filter((c) => !hasParent.has(c.id));
  if (roots.length === 0) {
    roots = [...canvases];
  }

  const rows: CanvasTreeRow[] = [];

  const visit = (
    canvas: CanvasModel,
    depth: number,
    parentId: string | null,
    importedVersion: number | null,
    ancestors: Set<string>
  ) => {
    const kids = (childrenMap.get(canvas.id) ?? []).filter((k) => !ancestors.has(k.childId));
    rows.push({
      key: parentId ? `${parentId}:${canvas.id}` : canvas.id,
      canvas,
      depth,
      parentId,
      importedVersion,
      childCount: kids.length,
    });
    if (depth >= 5) return;
    const nextAncestors = new Set(ancestors);
    nextAncestors.add(canvas.id);
    for (const kid of kids) {
      const childCanvas = byId.get(kid.childId);
      if (childCanvas) {
        visit(childCanvas, depth + 1, canvas.id, kid.version, nextAncestors);
      }
    }
  };

  for (const root of roots) {
    visit(root, 0, null, null, new Set());
  }
  return rows;
}

/** Group capsules by source canvas, sorting each source's versions newest-first. */
export function groupCapsulesBySource(capsules: CapsuleModel[]): GroupedCapsuleEntry[] {
  const grouped = new Map<string, CapsuleModel[]>();
  for (const cap of capsules) {
    const list = grouped.get(cap.source_canvas_id) ?? [];
    list.push(cap);
    grouped.set(cap.source_canvas_id, list);
  }

  const out: GroupedCapsuleEntry[] = [];
  for (const [sourceCanvasId, versions] of grouped.entries()) {
    const sorted = [...versions].sort((a, b) => b.source_version - a.source_version);
    out.push({
      sourceCanvasId,
      latest: sorted[0],
      versions: sorted,
    });
  }
  return out;
}
