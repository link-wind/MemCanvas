import type { CapsulePreviewData, EdgeModel, NodeModel, NodeZone, ViewStateModel } from "../../api/types";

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

export interface ArchitecturalZoneGuide {
  backbone: { minX: number; minY: number; maxX: number; maxY: number };
  annotations: { minX: number; minY: number; maxX: number; maxY: number };
  dividerX: number;
}

export interface BlueprintZoneFrame {
  zone: NodeZone;
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
  count: number;
}

const VALID_NODE_ZONES = new Set<NodeZone>(["entry", "core", "external", "crosscutting"]);

export function getNodeZone(node: Pick<NodeModel, "metadata">): NodeZone | null {
  const raw = node.metadata?.zone;
  return typeof raw === "string" && VALID_NODE_ZONES.has(raw as NodeZone)
    ? (raw as NodeZone)
    : null;
}

export const STRUCTURAL_NODE_KINDS = new Set<NodeModel["kind"]>([
  "module",
  "capsule",
  "artifact",
]);

export const GOVERNANCE_NODE_KINDS = new Set<NodeModel["kind"]>([
  "decision",
  "claim",
  "question",
]);

const ANNOTATION_KIND_PRIORITY: Record<NodeModel["kind"], number> = {
  decision: 0,
  claim: 1,
  question: 2,
  evidence: 3,
  reference: 4,
  module: 5,
  capsule: 5,
  artifact: 5,
};

const SUPPORT_ATTACHMENT_RELATIONS = new Set([
  "implements",
  "supports",
  "qualifies",
  "contradicts",
]);

const RIGHT_ZONE_GUTTER = 168;
const RIGHT_SUBCOLUMN_GUTTER = 96;
const ANNOTATION_VERTICAL_GAP = 36;

export function isStructuralNode(node: Pick<NodeModel, "kind">): boolean {
  return STRUCTURAL_NODE_KINDS.has(node.kind);
}

/**
 * Identify a System Overview / Architecture Root module so it always anchors
 * Layer 0 (top center) of the architectural backbone.
 */
export function isOverviewRootNode(node: NodeModel): boolean {
  if (node.kind !== "module") return false;
  if (node.metadata?.repo_init_root === true) return true;
  const text = `${node.id} ${node.title}`;
  return (
    /(^|[-_/\s])(overview|root|architecture[-_ ]root|system[-_ ]overview)($|[-_/\s])/i.test(text) ||
    /总体架构|系统架构|架构总览|项目总览|整体架构|总览|根架构/.test(node.title)
  );
}

/**
 * Architectural layer tier heuristic (smaller number = placed higher in the stack):
 *   0 = System Overview / Root
 *   1 = Entry / Presentation / UI / CLI / API / Server / Workspace
 *   2 = Core Domain / Orchestration / Agent / Workflow / Engine / Service
 *   3 = Foundation / Storage / Clients / Providers / Adapters / Infra / Shared
 *   4 = Concrete Artifacts / Prototypes / Mockups
 */
export function classifyArchTier(node: NodeModel): number {
  if (node.kind === "artifact") return 4;
  if (isOverviewRootNode(node)) return 0;

  const text = `${node.id} ${node.title} ${node.source_ref ?? ""}`.toLowerCase();

  if (
    /\b(desktop|frontend|web|ui|ux|app|apps|cli|api|server|http|rest|graphql|router|controller|entry|portal|console|dashboard|studio|editor|workbench|workspace)\b/.test(
      text
    ) ||
    /前端|桌面|工作台|界面|交互|入口|控制台|命令行|接口层|应用层/.test(node.title)
  ) {
    return 1;
  }

  const isCoreOrchestrator =
    /\b(engine|agent|agents|workflow|pipeline|orchestrat\w*|runtime|compiler|planner|scheduler|domain|core|service|services|manager|analyzer|processor|worker)\b/.test(
      text
    ) || /引擎|智能体|编排|工作流|核心|流水线|运行时|编译器|调度|领域/.test(node.title);

  const isFoundation =
    /\b(client|clients|provider|providers|adapter|adapters|driver|drivers|sdk|storage|store|stores|db|database|sqlite|postgres|redis|cache|persist\w*|repo|repository|infra|infrastructure|foundation|shared|common|util|utils|base|config|schema|schemas|types|models|gateway|bridge|transport|io|fs)\b/.test(
      text
    ) ||
    /存储|数据库|缓存|基础设施|外部客户端|客户端适配|底层|共享|工具库|适配|驱动|模型接口|持久/.test(
      node.title
    );

  if (isFoundation && !isCoreOrchestrator) return 3;
  if (isCoreOrchestrator) return 2;
  if (isFoundation) return 3;
  return 2;
}

export function estimateNodeDimensions(
  node: NodeModel,
  capsulePreview?: CapsulePreviewData,
  hasConstraints = false
): NodeDimensions {
  const hasImage = Boolean(node.attachments?.some((a) => a.type === "image"));
  const attCount = node.attachments?.length ?? 0;
  const isCapsule = node.kind === "capsule";
  const hasExt = Boolean(node.metadata?.extension_point);

  const tileRows = isCapsule ? Math.ceil(Math.min(5, capsulePreview?.nodes.length ?? 0) / 2) : 0;
  const width = tileRows ? 328 : isCapsule || hasImage ? 292 : 264;
  let height = 118;
  if (isCapsule) {
    height = 178 + (tileRows ? 18 + tileRows * 28 : 0) + (hasConstraints ? 28 : 0);
    if (hasImage) height += 200;
    else if (attCount) height += 38;
  } else if (hasImage) {
    height = 292;
  } else {
    if (attCount > 0) height += 28;
    if ((node.content?.length ?? 0) > 52) height += 14;
  }
  if (hasExt) height += 26;
  return { width, height };
}

interface ParsedCanvasEdge {
  id: string;
  srcId: string;
  dstId: string;
  relation: EdgeModel["relation"];
}

function parseCanvasEdges(
  canvasId: string,
  edges: EdgeModel[],
  validIds: Set<string>
): ParsedCanvasEdge[] {
  const parsed: ParsedCanvasEdge[] = [];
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
      validIds.has(srcId) &&
      validIds.has(dstId)
    ) {
      parsed.push({ id: e.id, srcId, dstId, relation: e.relation });
    }
  }
  return parsed;
}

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

function resolveDims(
  node: NodeModel,
  measuredDims: Record<string, Partial<NodeDimensions>>
): NodeDimensions {
  const est = estimateNodeDimensions(node);
  const measured = measuredDims[node.id];
  return {
    width: Math.max(est.width, Math.ceil(measured?.width ?? 0)),
    height: Math.max(est.height, Math.ceil(measured?.height ?? 0)),
  };
}

function getUndirectedComponents(
  nodeIds: string[],
  edges: Array<{ u: string; v: string }>
): string[][] {
  const adj = new Map<string, Set<string>>();
  for (const id of nodeIds) adj.set(id, new Set());
  for (const e of edges) {
    adj.get(e.u)?.add(e.v);
    adj.get(e.v)?.add(e.u);
  }
  const visited = new Set<string>();
  const comps: string[][] = [];
  for (const id of nodeIds) {
    if (visited.has(id)) continue;
    const comp: string[] = [];
    const queue = [id];
    visited.add(id);
    while (queue.length > 0) {
      const cur = queue.shift()!;
      comp.push(cur);
      for (const nxt of adj.get(cur) ?? []) {
        if (!visited.has(nxt)) {
          visited.add(nxt);
          queue.push(nxt);
        }
      }
    }
    comps.push(comp);
  }
  return comps;
}

async function runElkLayered(
  graphId: string,
  nodes: NodeModel[],
  elkEdges: Array<{ id: string; sources: string[]; targets: string[] }>,
  dimsById: Map<string, NodeDimensions>,
  firstLayerNodeIds: Set<string>
): Promise<Map<string, PositionedPoint>> {
  const graph = {
    id: graphId,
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
      const dim = dimsById.get(n.id) ?? estimateNodeDimensions(n);
      const child: Record<string, unknown> = {
        id: n.id,
        width: dim.width,
        height: dim.height,
      };
      if (firstLayerNodeIds.has(n.id)) {
        child.layoutOptions = {
          "elk.layered.layering.layerConstraint": "FIRST",
        };
      }
      return child;
    }),
    edges: elkEdges,
  };

  const elk = await getElkInstance();
  const laidOut = await elk.layout(graph);
  const out = new Map<string, PositionedPoint>();
  for (const child of laidOut.children || []) {
    out.set(child.id, {
      x: Math.round(child.x ?? 40),
      y: Math.round(child.y ?? 40),
    });
  }
  return out;
}

function packAnnotationColumn(params: {
  nodes: NodeModel[];
  columnX: number;
  minTopY: number;
  dimsById: Map<string, NodeDimensions>;
  anchorYById: Map<string, number>;
  sameColParents: Map<string, Set<string>>;
}): Map<string, PositionedPoint> {
  const { nodes, columnX, minTopY, dimsById, anchorYById, sameColParents } = params;
  // Initial sort by anchorY, then governance-before-evidence kind priority, then title
  const remaining = [...nodes].sort((a, b) => {
    const ay = anchorYById.get(a.id) ?? minTopY;
    const by = anchorYById.get(b.id) ?? minTopY;
    const bandDiff = Math.floor((ay - minTopY) / 12) - Math.floor((by - minTopY) / 12);
    if (bandDiff !== 0) return bandDiff;
    const kp = ANNOTATION_KIND_PRIORITY[a.kind] - ANNOTATION_KIND_PRIORITY[b.kind];
    if (kp !== 0) return kp;
    const cmp = a.title.localeCompare(b.title);
    return cmp !== 0 ? cmp : a.id.localeCompare(b.id);
  });

  const out = new Map<string, PositionedPoint>();
  let cursorY = minTopY;
  const remainingIds = new Set(remaining.map((node) => node.id));
  while (remaining.length > 0) {
    const next = remaining.findIndex((node) =>
      [...(sameColParents.get(node.id) ?? [])].every((parentId) => !remainingIds.has(parentId))
    );
    // If the remaining relations contain a cycle, break it using anchor order.
    const [node] = remaining.splice(Math.max(0, next), 1);
    remainingIds.delete(node.id);
    const dim = dimsById.get(node.id) ?? estimateNodeDimensions(node);
    const anchorY = anchorYById.get(node.id) ?? cursorY + dim.height / 2;
    const desiredTopY = Math.round(anchorY - dim.height / 2);
    const y = Math.max(cursorY, desiredTopY);
    out.set(node.id, { x: Math.round(columnX), y });
    cursorY = y + dim.height + ANNOTATION_VERTICAL_GAP;
  }

  return out;
}

/**
 * Compute Two-Zone Software Architecture Layered Layout:
 *  - Left / Main Zone (Structural Backbone: module, capsule, artifact):
 *    Top-Down ELK layered hierarchy ordered by System Overview/Root -> Entry/UI/API ->
 *    Domain/Orchestration/Engine/Agent -> Foundation/Clients/Storage -> Artifacts,
 *    strictly honoring real `depends_on` direction (`caller` above `dependency`).
 *  - Right Zone (Governance & Context: decision, claim, question, evidence, reference):
 *    Separated by a clean horizontal gutter and vertically aligned to the structural
 *    layer(s) they govern or support, preventing annotations from hijacking module layers.
 *  - Pure-annotation fallback: if a canvas has no structural nodes, runs top-down ELK
 *    across all nodes with decisions/claims above supporting evidence.
 *  - Strictly preserves coordinates of `pinned_by_user = true` nodes unless `forceAll = true`.
 */
export async function computeAutoLayout(
  canvasId: string,
  nodes: NodeModel[],
  edges: EdgeModel[],
  viewStates: ViewStateModel[],
  forceAll = false,
  measuredDims: Record<string, Partial<NodeDimensions>> = {}
): Promise<Record<string, PositionedPoint>> {
  if (nodes.length === 0) return {};

  const existingMap = new Map(viewStates.map((v) => [v.node_id, v]));
  const nodeById = new Map(nodes.map((n) => [n.id, n]));
  const allNodeIds = new Set(nodes.map((n) => n.id));
  const dimsById = new Map(nodes.map((n) => [n.id, resolveDims(n, measuredDims)]));
  const parsedEdges = parseCanvasEdges(canvasId, edges, allNodeIds);

  if (nodes.some((n) => getNodeZone(n) !== null)) {
    return computeZoneAwareLayout(
      canvasId,
      nodes,
      parsedEdges,
      dimsById,
      existingMap,
      forceAll
    );
  }

  const structuralNodes = nodes.filter((n) => isStructuralNode(n));
  const annotationNodes = nodes.filter((n) => !isStructuralNode(n));

  let computedPositions: Map<string, PositionedPoint>;

  if (structuralNodes.length === 0) {
    // Fallback for pure research / decision canvases (0 modules/capsules/artifacts)
    const candidatePairs: Array<{ id: string; u: string; v: string; priority: number }> = [];
    for (const e of parsedEdges) {
      const flip = SUPPORT_ATTACHMENT_RELATIONS.has(e.relation);
      const u = flip ? e.dstId : e.srcId;
      const v = flip ? e.srcId : e.dstId;
      const priority =
        e.relation === "depends_on" || e.relation === "supersedes"
          ? 0
          : e.relation === "references" || e.relation === "cites"
            ? 1
            : 2;
      candidatePairs.push({ id: e.id, u, v, priority });
    }
    candidatePairs.sort((a, b) => a.priority - b.priority);

    const elkEdges: Array<{ id: string; sources: string[]; targets: string[] }> = [];
    const seenKeys = new Set<string>();
    const layoutAdj = new Map<string, Set<string>>();
    for (const cand of candidatePairs) {
      const key = `${cand.u}->${cand.v}`;
      if (seenKeys.has(key)) continue;
      if (hasLayoutPath(layoutAdj, cand.v, cand.u)) continue;
      seenKeys.add(key);
      elkEdges.push({ id: cand.id, sources: [cand.u], targets: [cand.v] });
      const set = layoutAdj.get(cand.u) ?? new Set<string>();
      set.add(cand.v);
      layoutAdj.set(cand.u, set);
    }

    const sortedAll = [...nodes].sort((a, b) => {
      const kp = ANNOTATION_KIND_PRIORITY[a.kind] - ANNOTATION_KIND_PRIORITY[b.kind];
      if (kp !== 0) return kp;
      return a.title.localeCompare(b.title) || a.id.localeCompare(b.id);
    });
    computedPositions = await runElkLayered(canvasId, sortedAll, elkEdges, dimsById, new Set());
  } else {
    // Zone 1: Architectural Backbone (module, capsule, artifact)
    const structuralIds = new Set(structuralNodes.map((n) => n.id));
    const overviewIds = new Set(
      structuralNodes.filter((n) => isOverviewRootNode(n)).map((n) => n.id)
    );
    const tierById = new Map(structuralNodes.map((n) => [n.id, classifyArchTier(n)]));

    const candidatePairs: Array<{ id: string; u: string; v: string; priority: number }> = [];
    for (const e of parsedEdges) {
      if (!structuralIds.has(e.srcId) || !structuralIds.has(e.dstId)) continue;
      const src = nodeById.get(e.srcId)!;
      const dst = nodeById.get(e.dstId)!;
      const srcOverview = overviewIds.has(e.srcId);
      const dstOverview = overviewIds.has(e.dstId);

      let u = e.srcId;
      let v = e.dstId;
      let priority = 1;

      if (srcOverview && !dstOverview) {
        // System Overview always sits above every subsystem regardless of relation
        u = e.srcId;
        v = e.dstId;
        priority =
          e.relation === "depends_on" ||
          e.relation === "implements" ||
          e.relation === "supersedes"
            ? 0
            : 1;
      } else if (dstOverview && !srcOverview) {
        u = e.dstId;
        v = e.srcId;
        priority = 1;
      } else if (e.relation === "depends_on" || e.relation === "supersedes") {
        // Explicit architectural dependency: caller sits strictly above dependency
        u = e.srcId;
        v = e.dstId;
        priority = 0;
      } else if (e.relation === "implements") {
        if (src.kind === "artifact" && dst.kind !== "artifact") {
          // Concrete prototype/artifact hangs beneath the module it implements
          u = e.dstId;
          v = e.srcId;
        } else if (dst.kind === "artifact" && src.kind !== "artifact") {
          u = e.srcId;
          v = e.dstId;
        } else if ((tierById.get(e.dstId) ?? 2) < (tierById.get(e.srcId) ?? 2)) {
          u = e.dstId;
          v = e.srcId;
        } else {
          u = e.srcId;
          v = e.dstId;
        }
        priority = 1;
      } else if (SUPPORT_ATTACHMENT_RELATIONS.has(e.relation)) {
        if (src.kind === "artifact" && dst.kind !== "artifact") {
          u = e.dstId;
          v = e.srcId;
        } else if ((tierById.get(e.dstId) ?? 2) < (tierById.get(e.srcId) ?? 2)) {
          u = e.dstId;
          v = e.srcId;
        } else {
          u = e.srcId;
          v = e.dstId;
        }
        priority = 2;
      } else {
        // references / cites between structural modules: never invert higher tier below lower tier
        if ((tierById.get(e.dstId) ?? 2) < (tierById.get(e.srcId) ?? 2)) {
          u = e.dstId;
          v = e.srcId;
        } else {
          u = e.srcId;
          v = e.dstId;
        }
        priority = 2;
      }

      candidatePairs.push({ id: e.id, u, v, priority });
    }

    candidatePairs.sort((a, b) => a.priority - b.priority);

    const elkEdges: Array<{ id: string; sources: string[]; targets: string[] }> = [];
    const seenEdgeKeys = new Set<string>();
    const layoutAdj = new Map<string, Set<string>>();
    const inDegree = new Map<string, number>(structuralNodes.map((n) => [n.id, 0]));
    const outDegree = new Map<string, number>(structuralNodes.map((n) => [n.id, 0]));
    const acceptedPairs: Array<{ u: string; v: string }> = [];

    const addLayoutEdge = (id: string, u: string, v: string) => {
      const key = `${u}->${v}`;
      if (seenEdgeKeys.has(key)) return false;
      if (hasLayoutPath(layoutAdj, v, u)) return false;
      seenEdgeKeys.add(key);
      elkEdges.push({ id, sources: [u], targets: [v] });
      const set = layoutAdj.get(u) ?? new Set<string>();
      set.add(v);
      layoutAdj.set(u, set);
      inDegree.set(v, (inDegree.get(v) ?? 0) + 1);
      outDegree.set(u, (outDegree.get(u) ?? 0) + 1);
      acceptedPairs.push({ u, v });
      return true;
    };

    for (const cand of candidatePairs) {
      addLayoutEdge(cand.id, cand.u, cand.v);
    }

    // Handle disconnected structural components cleanly so architectural tiers stack top-to-bottom
    const sortedStructural = [...structuralNodes].sort((a, b) => {
      const td = (tierById.get(a.id) ?? 2) - (tierById.get(b.id) ?? 2);
      if (td !== 0) return td;
      const cmp = a.title.localeCompare(b.title);
      return cmp !== 0 ? cmp : a.id.localeCompare(b.id);
    });

    const components = getUndirectedComponents(
      sortedStructural.map((n) => n.id),
      acceptedPairs
    );

    if (components.length > 1) {
      let virtualIdx = 0;
      const primaryOverview = sortedStructural.find(
        (n) => overviewIds.has(n.id) && (inDegree.get(n.id) ?? 0) === 0
      );

      if (primaryOverview) {
        const overviewComp = components.find((c) => c.includes(primaryOverview.id));
        const overviewSet = new Set(overviewComp ?? [primaryOverview.id]);
        for (const comp of components) {
          if (comp.some((id) => overviewSet.has(id))) continue;
          const compRoots = comp.filter((id) => (inDegree.get(id) ?? 0) === 0);
          const targets = compRoots.length > 0 ? compRoots : [comp[0]];
          for (const targetId of targets) {
            addLayoutEdge(`__virtual_root_${virtualIdx++}`, primaryOverview.id, targetId);
          }
        }
      } else {
        // Group disconnected components by their highest architectural tier and stack distinct tiers
        const tierBuckets = new Map<number, string[][]>();
        for (const comp of components) {
          const minTier = Math.min(...comp.map((id) => tierById.get(id) ?? 2));
          const list = tierBuckets.get(minTier) ?? [];
          list.push(comp);
          tierBuckets.set(minTier, list);
        }
        const sortedTiers = [...tierBuckets.keys()].sort((a, b) => a - b);
        for (let i = 0; i < sortedTiers.length - 1; i += 1) {
          const upperComps = tierBuckets.get(sortedTiers[i]) ?? [];
          const lowerComps = tierBuckets.get(sortedTiers[i + 1]) ?? [];
          const upperAnchorComp = upperComps[0];
          const upperLeaf =
            upperAnchorComp.find((id) => (outDegree.get(id) ?? 0) === 0) ??
            upperAnchorComp[upperAnchorComp.length - 1];
          for (const lowerComp of lowerComps) {
            const lowerRoot =
              lowerComp.find((id) => (inDegree.get(id) ?? 0) === 0) ?? lowerComp[0];
            addLayoutEdge(`__virtual_tier_${virtualIdx++}`, upperLeaf, lowerRoot);
          }
        }
      }
    }

    const firstLayerNodeIds = new Set<string>();
    for (const id of overviewIds) {
      if ((inDegree.get(id) ?? 0) === 0) {
        firstLayerNodeIds.add(id);
      }
    }

    computedPositions = await runElkLayered(
      `${canvasId}:backbone`,
      sortedStructural,
      elkEdges,
      dimsById,
      firstLayerNodeIds
    );

    // Zone 2: Right-Hand Governance & Evidence Column
    if (annotationNodes.length > 0) {
      let backboneMinY = Infinity;
      let backboneMaxX = -Infinity;
      let backboneMaxY = -Infinity;
      for (const n of structuralNodes) {
        const pt = computedPositions.get(n.id);
        if (!pt) continue;
        const dim = dimsById.get(n.id) ?? estimateNodeDimensions(n);
        backboneMinY = Math.min(backboneMinY, pt.y);
        backboneMaxX = Math.max(backboneMaxX, pt.x + dim.width);
        backboneMaxY = Math.max(backboneMaxY, pt.y + dim.height);
      }
      if (!Number.isFinite(backboneMinY)) backboneMinY = 40;
      if (!Number.isFinite(backboneMaxX)) backboneMaxX = 340;
      if (!Number.isFinite(backboneMaxY)) backboneMaxY = 260;

      // Build undirected adjacency across the whole canvas for vertical anchor alignment
      const undirectedAdj = new Map<string, Set<string>>();
      const sameColParents = new Map<string, Set<string>>();
      for (const e of parsedEdges) {
        const sSet = undirectedAdj.get(e.srcId) ?? new Set<string>();
        sSet.add(e.dstId);
        undirectedAdj.set(e.srcId, sSet);
        const dSet = undirectedAdj.get(e.dstId) ?? new Set<string>();
        dSet.add(e.srcId);
        undirectedAdj.set(e.dstId, dSet);

        // If annotation src supports/qualifies/contradicts/implements annotation dst, dst stays above src
        if (
          !structuralIds.has(e.srcId) &&
          !structuralIds.has(e.dstId) &&
          SUPPORT_ATTACHMENT_RELATIONS.has(e.relation)
        ) {
          const parents = sameColParents.get(e.srcId) ?? new Set<string>();
          parents.add(e.dstId);
          sameColParents.set(e.srcId, parents);
        }
      }

      const centerYOf = (id: string): number | null => {
        const pt = computedPositions.get(id);
        if (!pt) return null;
        const dim = dimsById.get(id);
        return pt.y + (dim?.height ?? 162) / 2;
      };

      const anchorYById = new Map<string, number>();
      for (const ann of annotationNodes) {
        const directNeighbors = [...(undirectedAdj.get(ann.id) ?? [])];
        const directStructuralYs = directNeighbors
          .filter((id) => structuralIds.has(id))
          .map(centerYOf)
          .filter((v): v is number => v !== null);

        if (directStructuralYs.length > 0) {
          const avg = directStructuralYs.reduce((sum, v) => sum + v, 0) / directStructuralYs.length;
          anchorYById.set(ann.id, avg);
          continue;
        }

        // 2-hop lookup through connected annotations (e.g., evidence -> decision -> module)
        const secondHopYs: number[] = [];
        for (const mid of directNeighbors) {
          for (const far of undirectedAdj.get(mid) ?? []) {
            if (structuralIds.has(far)) {
              const cy = centerYOf(far);
              if (cy !== null) secondHopYs.push(cy);
            }
          }
        }
        if (secondHopYs.length > 0) {
          const avg = secondHopYs.reduce((sum, v) => sum + v, 0) / secondHopYs.length;
          anchorYById.set(ann.id, avg + 48);
        } else {
          anchorYById.set(ann.id, backboneMaxY + 40);
        }
      }

      const governanceAnnotations = annotationNodes.filter((n) => GOVERNANCE_NODE_KINDS.has(n.kind));
      const evidenceAnnotations = annotationNodes.filter((n) => !GOVERNANCE_NODE_KINDS.has(n.kind));
      const useTwoSubColumns =
        annotationNodes.length >= 5 &&
        governanceAnnotations.length > 0 &&
        evidenceAnnotations.length > 0;

      const col1X = Math.round(backboneMaxX + RIGHT_ZONE_GUTTER);

      if (useTwoSubColumns) {
        const col1Positions = packAnnotationColumn({
          nodes: governanceAnnotations,
          columnX: col1X,
          minTopY: backboneMinY,
          dimsById,
          anchorYById,
          sameColParents,
        });
        let col1MaxX = col1X + 288;
        for (const n of governanceAnnotations) {
          const pt = col1Positions.get(n.id);
          if (!pt) continue;
          computedPositions.set(n.id, pt);
          const dim = dimsById.get(n.id) ?? estimateNodeDimensions(n);
          col1MaxX = Math.max(col1MaxX, pt.x + dim.width);
        }

        // Refine evidence anchorY using placed governance annotations when directly linked
        const evidenceAnchorY = new Map(anchorYById);
        for (const ev of evidenceAnnotations) {
          const linkedGovYs = [...(undirectedAdj.get(ev.id) ?? [])]
            .filter((id) => col1Positions.has(id))
            .map(centerYOf)
            .filter((v): v is number => v !== null);
          if (linkedGovYs.length > 0) {
            const avg = linkedGovYs.reduce((sum, v) => sum + v, 0) / linkedGovYs.length;
            evidenceAnchorY.set(ev.id, avg);
          }
        }

        const col2Positions = packAnnotationColumn({
          nodes: evidenceAnnotations,
          columnX: Math.round(col1MaxX + RIGHT_SUBCOLUMN_GUTTER),
          minTopY: backboneMinY,
          dimsById,
          anchorYById: evidenceAnchorY,
          sameColParents,
        });
        for (const [id, pt] of col2Positions) {
          computedPositions.set(id, pt);
        }
      } else {
        const singleCol = packAnnotationColumn({
          nodes: annotationNodes,
          columnX: col1X,
          minTopY: backboneMinY,
          dimsById,
          anchorYById,
          sameColParents,
        });
        for (const [id, pt] of singleCol) {
          computedPositions.set(id, pt);
        }
      }
    }
  }

  const result: Record<string, PositionedPoint> = {};
  for (const node of nodes) {
    const prev = existingMap.get(node.id);
    if (!forceAll && prev && prev.pinned_by_user) {
      result[node.id] = { x: prev.x, y: prev.y };
    } else {
      const pt = computedPositions.get(node.id);
      result[node.id] = pt ? { x: pt.x, y: pt.y } : { x: 40, y: 40 };
    }
  }
  return result;
}

/**
 * Inspect actual rendered node coordinates and return subtle two-zone guide bounds
 * whenever structural backbone nodes and right-hand governance/evidence nodes are
 * cleanly separated horizontally.
 */
export function computeArchitecturalZones(
  nodes: Array<{
    id: string;
    kind: NodeModel["kind"];
    x: number;
    y: number;
    width: number;
    height: number;
  }>
): ArchitecturalZoneGuide | null {
  const backbone = nodes.filter((n) => isStructuralNode(n));
  const annotations = nodes.filter((n) => !isStructuralNode(n));
  if (backbone.length === 0 || annotations.length === 0) return null;

  const bBounds = {
    minX: Math.min(...backbone.map((n) => n.x)),
    minY: Math.min(...backbone.map((n) => n.y)),
    maxX: Math.max(...backbone.map((n) => n.x + n.width)),
    maxY: Math.max(...backbone.map((n) => n.y + n.height)),
  };
  const aBounds = {
    minX: Math.min(...annotations.map((n) => n.x)),
    minY: Math.min(...annotations.map((n) => n.y)),
    maxX: Math.max(...annotations.map((n) => n.x + n.width)),
    maxY: Math.max(...annotations.map((n) => n.y + n.height)),
  };

  if (aBounds.minX < bBounds.maxX + 48) {
    return null;
  }

  return {
    backbone: bBounds,
    annotations: aBounds,
    dividerX: Math.round((bBounds.maxX + aBounds.minX) / 2),
  };
}

const ZONE_COLUMN_GAP = 108;
const ZONE_NODE_VGAP = 28;
const ZONE_NODE_HGAP = 28;
const ZONE_BOTTOM_GAP = 92;

interface ZoneOrderContext {
  parsedEdges: ParsedCanvasEdge[];
  positioned: Map<string, PositionedPoint>;
  dimsById: Map<string, NodeDimensions>;
}

function sortZoneNodes(
  nodes: NodeModel[],
  { parsedEdges, positioned, dimsById }: ZoneOrderContext,
  axis: "x" | "y" = "y"
) {
  const ids = new Set(nodes.map((node) => node.id));
  const parents = new Map<string, Set<string>>();
  const neighbors = new Map<string, Set<string>>();
  for (const { srcId, dstId, relation } of parsedEdges) {
    if (ids.has(srcId) && ids.has(dstId)) {
      if (axis === "y" && relation === "depends_on") {
        const incoming = parents.get(dstId) ?? new Set<string>();
        incoming.add(srcId);
        parents.set(dstId, incoming);
      }
      continue;
    }
    // Count each placed neighbor once, regardless of edge direction or bundle size.
    const [id, other] = ids.has(srcId) ? [srcId, dstId] : [dstId, srcId];
    if (!ids.has(id) || !positioned.has(other)) continue;
    const linked = neighbors.get(id) ?? new Set<string>();
    linked.add(other);
    neighbors.set(id, linked);
  }

  const anchors = new Map<string, number>();
  for (const [id, linked] of neighbors) {
    let sum = 0;
    for (const other of linked) {
      const dim = dimsById.get(other)!;
      sum += positioned.get(other)![axis] + (axis === "y" ? dim.height : dim.width) / 2;
    }
    anchors.set(id, sum / linked.size);
  }

  const kindRank: Record<NodeModel["kind"], number> = {
    module: 0,
    capsule: 1,
    decision: 2,
    artifact: 3,
    claim: 4,
    question: 5,
    evidence: 6,
    reference: 7,
  };
  const remaining = [...nodes].sort((a, b) => {
    const kind = kindRank[a.kind] - kindRank[b.kind];
    const aCenter = anchors.get(a.id) ?? Infinity;
    const bCenter = anchors.get(b.id) ?? Infinity;
    const anchor = aCenter === bCenter ? 0 : aCenter - bCenter;
    const priority = axis === "x" ? anchor || kind : kind || anchor;
    return priority || a.title.localeCompare(b.title) || a.id.localeCompare(b.id);
  });
  if (parents.size === 0) return { ordered: remaining, anchors };

  // Kahn's algorithm, taking the first ready node in the stable tie-break order.
  const ordered: NodeModel[] = [];
  while (remaining.length > 0) {
    let next = remaining.findIndex(({ id }) => !parents.get(id)?.size);
    if (next < 0) {
      // Release a cycle member rather than an unrelated downstream node.
      next = remaining.findIndex(({ id }) =>
        [...(parents.get(id) ?? [])].some((parent) => hasLayoutPath(parents, parent, id))
      );
    }
    const [node] = remaining.splice(next, 1);
    parents.delete(node.id);
    for (const incoming of parents.values()) incoming.delete(node.id);
    ordered.push(node);
  }
  return { ordered, anchors };
}

function stackZoneColumn(
  nodes: NodeModel[],
  startX: number,
  startY: number,
  context: ZoneOrderContext
): { positions: Map<string, PositionedPoint>; maxX: number; maxY: number } {
  const positions = new Map<string, PositionedPoint>();
  let cursorY = startY;
  let maxX = startX;
  for (const node of sortZoneNodes(nodes, context).ordered) {
    const dim = context.dimsById.get(node.id) ?? estimateNodeDimensions(node);
    positions.set(node.id, { x: Math.round(startX), y: Math.round(cursorY) });
    maxX = Math.max(maxX, startX + dim.width);
    cursorY += dim.height + ZONE_NODE_VGAP;
  }
  const maxY = nodes.length > 0 ? cursorY - ZONE_NODE_VGAP : startY;
  return { positions, maxX, maxY };
}

/**
 * Zone-Aware Progressive Blueprint Layout:
 * Arranges nodes carrying `metadata.zone` into 4 calm spatial regions:
 *   - Left:   `entry` (Entry / UI / API)
 *   - Center: `core` (Core Domain / Capsules / Unzoned Structural)
 *   - Right:  `external` (External Services / Storage / Unzoned Annotations)
 *   - Bottom: `crosscutting` (Observability / Specs / Governance Baseline)
 * Keeps all nodes top-level in global coordinates (no React Flow parentId locking).
 */
async function computeZoneAwareLayout(
  canvasId: string,
  nodes: NodeModel[],
  parsedEdges: ParsedCanvasEdge[],
  dimsById: Map<string, NodeDimensions>,
  existingMap: Map<string, ViewStateModel>,
  forceAll: boolean
): Promise<Record<string, PositionedPoint>> {
  const entryNodes: NodeModel[] = [];
  const coreNodes: NodeModel[] = [];
  const externalNodes: NodeModel[] = [];
  const crosscuttingNodes: NodeModel[] = [];

  for (const node of nodes) {
    const zone = getNodeZone(node);
    if (zone === "entry") entryNodes.push(node);
    else if (zone === "core") coreNodes.push(node);
    else if (zone === "external") externalNodes.push(node);
    else if (zone === "crosscutting") crosscuttingNodes.push(node);
    else if (isStructuralNode(node)) coreNodes.push(node);
    else externalNodes.push(node);
  }

  const computed = new Map<string, PositionedPoint>();
  const order: ZoneOrderContext = { parsedEdges, positioned: computed, dimsById };
  const topY = 64;
  let cursorX = 48;
  let upperMaxY = topY + 180;

  if (entryNodes.length > 0) {
    const col = stackZoneColumn(entryNodes, cursorX, topY, order);
    for (const [id, pt] of col.positions) computed.set(id, pt);
    upperMaxY = Math.max(upperMaxY, col.maxY);
    cursorX = col.maxX + ZONE_COLUMN_GAP;
  }

  if (coreNodes.length > 0) {
    if (coreNodes.length <= 2) {
      const col = stackZoneColumn(coreNodes, cursorX, topY, order);
      for (const [id, pt] of col.positions) computed.set(id, pt);
      upperMaxY = Math.max(upperMaxY, col.maxY);
      cursorX = col.maxX + ZONE_COLUMN_GAP;
    } else {
      const coreIds = new Set(coreNodes.map((n) => n.id));
      const elkEdges: Array<{ id: string; sources: string[]; targets: string[] }> = [];
      const seen = new Set<string>();
      const adj = new Map<string, Set<string>>();
      for (const e of parsedEdges) {
        if (!coreIds.has(e.srcId) || !coreIds.has(e.dstId)) continue;
        const flip = SUPPORT_ATTACHMENT_RELATIONS.has(e.relation);
        const u = flip ? e.dstId : e.srcId;
        const v = flip ? e.srcId : e.dstId;
        const key = `${u}->${v}`;
        if (seen.has(key) || hasLayoutPath(adj, v, u)) continue;
        seen.add(key);
        elkEdges.push({ id: e.id, sources: [u], targets: [v] });
        const s = adj.get(u) ?? new Set<string>();
        s.add(v);
        adj.set(u, s);
      }
      const coreRaw = await runElkLayered(
        `${canvasId}:zone-core`,
        sortZoneNodes(coreNodes, order).ordered,
        elkEdges,
        dimsById,
        new Set()
      );
      const minRawX = Math.min(...[...coreRaw.values()].map((p) => p.x));
      const minRawY = Math.min(...[...coreRaw.values()].map((p) => p.y));
      let coreMaxX = cursorX;
      for (const n of coreNodes) {
        const raw = coreRaw.get(n.id) ?? { x: minRawX, y: minRawY };
        const pt = {
          x: Math.round(cursorX + (raw.x - minRawX)),
          y: Math.round(topY + (raw.y - minRawY)),
        };
        const dim = dimsById.get(n.id) ?? estimateNodeDimensions(n);
        computed.set(n.id, pt);
        coreMaxX = Math.max(coreMaxX, pt.x + dim.width);
        upperMaxY = Math.max(upperMaxY, pt.y + dim.height);
      }
      cursorX = coreMaxX + ZONE_COLUMN_GAP;
    }
  }

  if (externalNodes.length > 0) {
    const col = stackZoneColumn(externalNodes, cursorX, topY, order);
    for (const [id, pt] of col.positions) computed.set(id, pt);
    upperMaxY = Math.max(upperMaxY, col.maxY);
  }

  if (crosscuttingNodes.length > 0) {
    let stripX = 48;
    const stripY = Math.round(upperMaxY + ZONE_BOTTOM_GAP);
    const { ordered, anchors } = sortZoneNodes(crosscuttingNodes, order, "x");
    for (const n of ordered) {
      const dim = dimsById.get(n.id) ?? estimateNodeDimensions(n);
      const anchor = anchors.get(n.id);
      if (anchor !== undefined) stripX = Math.max(stripX, Math.round(anchor - dim.width / 2));
      computed.set(n.id, { x: stripX, y: stripY });
      stripX += dim.width + ZONE_NODE_HGAP;
    }
  }

  const result: Record<string, PositionedPoint> = {};
  for (const node of nodes) {
    const prev = existingMap.get(node.id);
    if (!forceAll && prev && prev.pinned_by_user) {
      result[node.id] = { x: prev.x, y: prev.y };
    } else {
      result[node.id] = computed.get(node.id) ?? { x: 48, y: 64 };
    }
  }
  return result;
}

/**
 * Compute aligned editorial swimlane frames for populated `metadata.zone` regions:
 *  - Upper columns (`entry`, `core`, `external`) share equal top/bottom bounds for crisp grid symmetry.
 *  - Bottom `crosscutting` spans the full combined horizontal width of the upper columns.
 * Rendered inside React Flow `<ViewportPortal>` so nodes stay freely draggable.
 */
export function computeBlueprintZoneFrames(
  nodes: Array<{
    zone: NodeZone | null;
    x: number;
    y: number;
    width: number;
    height: number;
  }>
): BlueprintZoneFrame[] {
  const byZone = new Map<NodeZone, Array<{ x: number; y: number; width: number; height: number }>>();
  for (const item of nodes) {
    if (!item.zone) continue;
    const list = byZone.get(item.zone) ?? [];
    list.push(item);
    byZone.set(item.zone, list);
  }

  const upperZones: NodeZone[] = ["entry", "core", "external"];
  const padX = 22;
  const padTop = 52;
  const padBottom = 22;

  const rawUpper: BlueprintZoneFrame[] = [];
  for (const zone of upperZones) {
    const items = byZone.get(zone);
    if (!items || items.length === 0) continue;
    rawUpper.push({
      zone,
      minX: Math.round(Math.min(...items.map((n) => n.x)) - padX),
      minY: Math.round(Math.min(...items.map((n) => n.y)) - padTop),
      maxX: Math.round(Math.max(...items.map((n) => n.x + n.width)) + padX),
      maxY: Math.round(Math.max(...items.map((n) => n.y + n.height)) + padBottom),
      count: items.length,
    });
  }

  // Equalize top and bottom of all upper columns for publication-grade swimlane alignment
  const alignedMinY = rawUpper.length > 0 ? Math.min(...rawUpper.map((f) => f.minY)) : 0;
  const alignedMaxY = rawUpper.length > 0 ? Math.max(...rawUpper.map((f) => f.maxY)) : 0;
  const frames: BlueprintZoneFrame[] = rawUpper.map((f) => ({
    ...f,
    minY: alignedMinY,
    maxY: alignedMaxY,
  }));

  const crossItems = byZone.get("crosscutting");
  if (crossItems && crossItems.length > 0) {
    const crossMinX = Math.round(Math.min(...crossItems.map((n) => n.x)) - padX);
    const crossMaxX = Math.round(Math.max(...crossItems.map((n) => n.x + n.width)) + padX);
    const spanMinX =
      frames.length > 0 ? Math.min(crossMinX, ...frames.map((f) => f.minX)) : crossMinX;
    const spanMaxX =
      frames.length > 0 ? Math.max(crossMaxX, ...frames.map((f) => f.maxX)) : crossMaxX;
    frames.push({
      zone: "crosscutting",
      minX: spanMinX,
      minY: Math.round(Math.min(...crossItems.map((n) => n.y)) - 46),
      maxX: spanMaxX,
      maxY: Math.round(Math.max(...crossItems.map((n) => n.y + n.height)) + padBottom),
      count: crossItems.length,
    });
  }

  return frames;
}
