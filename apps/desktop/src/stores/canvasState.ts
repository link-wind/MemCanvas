import { type StoreApi } from "zustand";
import type {
  AttachmentModel, CanvasDetailResponse, CanvasLintResponse, CanvasModel, CanvasSnapshotDetail,
  CanvasSnapshotSummary, CapsuleContract, DriftImpactSummary, EdgeModel, EdgeRelation, ExpandResult,
  HierarchyEdgeItem, NodeKind, NodeModel, NodeProgress, ServerEvent, TraceImpactResult,
  ViewStateModel,
} from "../api/types";

export const HISTORY_LIMIT = 30;
export type LayoutItem = Pick<ViewStateModel, "node_id" | "x" | "y" | "pinned_by_user" | "pinned_to_context">;
export type NodeFields = Pick<NodeModel, "kind" | "title" | "content" | "source_ref" | "status" | "progress" | "attachments" | "metadata">;
export type NodeDraftFields = Pick<NodeModel, "kind" | "title" | "content" | "source_ref" | "progress">;
export interface NodeEditTarget {
  workspaceDir: string | null;
  canvasId: string;
  nodeId: string;
}
export interface CompileHighlightState {
  canvasId: string;
  includedIds: string[];
  omittedIds: string[];
  hintCapsuleNodeIds: string[];
}

export interface NodeEditVersion {
  node: NodeModel;
  revision: number;
}
export type EdgeFields = Pick<EdgeModel, "relation" | "rationale" | "status">;

export function isCanvasReplayReadOnly(state: Pick<CanvasState, "replaySnapshot" | "loadingReplay">): boolean {
  return state.replaySnapshot !== null || state.loadingReplay;
}

export function isCanvasReadOnly(state: CanvasState): boolean {
  return isCanvasReplayReadOnly(state) || state.unfoldedCapsuleNodeIds.length > 0;
}

export function capsuleIdForNode(detail: CanvasDetailResponse, node: NodeModel) {
  if (node.kind !== "capsule") return undefined;
  return typeof node.metadata.capsule_id === "string"
    ? node.metadata.capsule_id
    : detail.imports.find((entry) => entry.target_node_id === node.id)?.capsule_id;
}

export function unfoldableCapsuleIds(detail: CanvasDetailResponse | null): string[] {
  if (!detail?.imported_capsule_previews) return [];
  return detail.nodes.filter((node) => {
    const id = capsuleIdForNode(detail, node);
    return node.status === "active" && id && detail.imported_capsule_previews?.[id]?.nodes.length;
  }).map((node) => node.id);
}

export function canvasBreadcrumbs(
  canvasId: string,
  canvases: CanvasModel[],
  edges: HierarchyEdgeItem[] = [],
  preferredParent?: string
): Array<{ id: string; title: string }> {
  const byId = new Map(canvases.map((canvas) => [canvas.id, canvas]));
  const visited = new Set([canvasId]);
  const crumbs: Array<{ id: string; title: string }> = [];
  let child = canvasId;
  while (true) {
    const parents = edges
      .filter((edge) => edge.source_canvas_id === child && !visited.has(edge.container_canvas_id))
      .map((edge) => byId.get(edge.container_canvas_id))
      .filter((canvas) => canvas !== undefined);
    const parent = parents.find((canvas) => canvas.id === preferredParent) ?? parents[0];
    if (!parent) break;
    visited.add(parent.id);
    crumbs.unshift({ id: parent.id, title: parent.title });
    child = parent.id;
  }
  return crumbs;
}
export type HistoryEntry =
  | { type: "node_create"; id: string }
  | { type: "node_update"; id: string; before: NodeFields; after: NodeFields }
  | { type: "edge_create" | "edge_delete"; edge: EdgeModel }
  | { type: "edge_update"; id: string; before: EdgeFields; after: EdgeFields }
  | { type: "layout_move"; before: LayoutItem[]; after: LayoutItem[] };

export function nodeFields(node: NodeModel): NodeFields {
  const { kind, title, content, source_ref, status, progress, attachments, metadata } = node;
  return { kind, title, content, source_ref, status, progress, attachments, metadata };
}

export function sameValue(left: unknown, right: unknown): boolean {
  return JSON.stringify(left) === JSON.stringify(right);
}

export function edgeFields(edge: EdgeFields): EdgeFields {
  const { relation, rationale, status } = edge;
  return { relation, rationale, status };
}

export function replaceById<T extends { id: string }>(items: T[], item: T): T[] {
  return items.some((current) => current.id === item.id)
    ? items.map((current) => current.id === item.id ? item : current)
    : [...items, item];
}

export function layoutPayload(detail: CanvasDetailResponse, items: LayoutItem[]) {
  const views = new Map(detail.view_states.map((view) => [view.node_id, view]));
  return items.map((item) => {
    const view = views.get(item.node_id);
    if (!view) return item;
    const { width, height, color, collapsed } = view;
    return { ...item, width, height, color, collapsed };
  });
}

export function applyLayout(detail: CanvasDetailResponse, items: LayoutItem[]): CanvasDetailResponse {
  const views = new Map(detail.view_states.map((view) => [view.node_id, view]));
  for (const item of items) {
    const previous = views.get(item.node_id);
    views.set(item.node_id, {
      canvas_id: detail.canvas.id,
      width: previous?.width ?? null,
      height: previous?.height ?? null,
      collapsed: previous?.collapsed ?? false,
      color: previous?.color ?? null,
      ...item,
      pinned_to_context: item.pinned_to_context ?? previous?.pinned_to_context ?? false,
    });
  }
  return { ...detail, view_states: [...views.values()] };
}

/** Local BFS fallback if backend /trace-impact is unavailable. */
export function computeLocalImpact(
  detail: CanvasDetailResponse,
  sourceNodeId: string
): TraceImpactResult {
  const affectedNodes = new Set<string>();
  const affectedEdges = new Set<string>();
  const queue: string[] = [sourceNodeId];
  const activeNodes = detail.nodes.filter((n) => n.status !== "archived");
  const validNodeIds = new Set(activeNodes.map((n) => n.id));

  while (queue.length > 0) {
    const current = queue.shift()!;
    for (const edge of detail.edges) {
      if (edge.status !== "active") continue;
      const srcParts = edge.src_ref.split(":");
      const dstParts = edge.dst_ref.split(":");
      const srcCanvas = srcParts[0]?.split("@")[0];
      const dstCanvas = dstParts[0]?.split("@")[0];
      const srcId = srcParts[1];
      const dstId = dstParts[1];
      if (srcCanvas !== detail.canvas.id || dstCanvas !== detail.canvas.id) continue;
      if (srcId === current && validNodeIds.has(dstId)) {
        affectedEdges.add(edge.id);
        if (!affectedNodes.has(dstId) && dstId !== sourceNodeId) {
          affectedNodes.add(dstId);
          queue.push(dstId);
        }
      }
    }
  }

  const total = activeNodes.length;
  const untouched = Math.max(0, total - 1 - affectedNodes.size);
  return {
    source_canvas_id: detail.canvas.id,
    source_node_id: sourceNodeId,
    affected_node_ids: Array.from(affectedNodes),
    affected_edge_ids: Array.from(affectedEdges),
    affected_canvas_ids: [],
    total_nodes: total,
    dormant_ratio: total > 0 ? Number((untouched / total).toFixed(4)) : 0,
  };
}

export interface CanvasState {
  activeCanvasId: string | null;
  breadcrumbs: Array<{ id: string; title: string }>;
  detail: CanvasDetailResponse | null;
  loadingCanvas: boolean;
  selectedNodeId: string | null;
  hoveredNodeId: string | null;
  nodeFocusRequest: { nodeId: string } | null;
  focusTitleToken: number;
  expandedResult: ExpandResult | null;
  impactResult: TraceImpactResult | null;
  activeCompileHighlight: CompileHighlightState | null;
  lintResult: CanvasLintResponse | null;
  snapshots: CanvasSnapshotSummary[];
  replaySnapshot: CanvasSnapshotDetail | null;
  loadingReplay: boolean;
  cleanArchitectureMode: boolean;
  highlightExtensionPoints: boolean;
  dimPlannedNodes: boolean;
  linkSourceNodeId: string | null;
  lastEventSeq: number;
  canUndo: boolean;
  canRedo: boolean;
  isApplyingHistory: boolean;
  undo: () => Promise<void>;
  redo: () => Promise<void>;
  reset: () => Promise<void>;

  selectCanvas: (canvasId: string | null, opts?: { parentCanvasId?: string }) => Promise<void>;
  unfoldedCapsuleNodeIds: string[];
  toggleUnfoldCapsuleNode: (nodeId: string) => void;
  unfoldAllCapsules: () => void;
  foldAllCapsules: () => void;
  drillIntoCanvas: (targetCanvasId: string, focusNodeId?: string) => Promise<void>;
  navigateBreadcrumb: (canvasId: string) => Promise<void>;
  refreshActiveCanvas: () => Promise<void>;
  refreshLint: () => Promise<void>;
  loadSnapshots: (canvasId?: string) => Promise<void>;
  enterSnapshotReplay: (version: number | null) => Promise<void>;
  createMilestoneSnapshot: (commitMsg: string) => Promise<boolean>;
  toggleCleanArchitectureMode: () => void;
  toggleHighlightExtensionPoints: () => void;
  toggleDimPlannedNodes: () => void;
  updateNodeMetadata: (
    nodeId: string,
    patch: Record<string, unknown | null>
  ) => Promise<NodeModel | null>;
  setSelectedNodeId: (nodeId: string | null) => void;
  setHoveredNodeId: (nodeId: string | null) => void;
  focusCanvasNode: (nodeId: string, canvasId?: string) => void;
  clearExpandedResult: () => void;
  clearImpact: () => void;
  setActiveCompileHighlight: (highlight: CompileHighlightState | null) => void;
  clearActiveCompileHighlight: () => void;
  startLinkMode: (sourceNodeId: string) => void;
  cancelLinkMode: () => void;

  createNodeAt: (
    pos: { x: number; y: number },
    payload: {
      kind: NodeKind;
      title: string;
      content?: string;
      progress?: NodeProgress | null;
      attachments?: AttachmentModel[];
    }
  ) => Promise<NodeModel | null>;

  upsertNode: (payload: {
    node_id?: string;
    kind: NodeKind;
    title: string;
    content: string;
    source_ref?: string | null;
    status?: "active" | "proposed" | "archived";
    progress?: NodeProgress | null;
    attachments?: AttachmentModel[];
  }) => Promise<NodeModel | null>;
  loadNodeForEdit: (target: NodeEditTarget) => Promise<NodeEditVersion>;
  saveNodeFields: (target: NodeEditTarget, base: NodeEditVersion, dirty: Partial<NodeDraftFields>) => Promise<NodeEditVersion>;
  archiveNode: (nodeId: string) => Promise<boolean>;
  attachNodeArtifact: (
    nodeId: string,
    attachment: Omit<AttachmentModel, "id"> & { id?: string }
  ) => Promise<AttachmentModel | null>;
  detachNodeArtifact: (nodeId: string, attachmentId: string) => Promise<boolean>;
  linkEdge: (payload: {
    srcNodeId: string;
    dstNodeId: string;
    relation: EdgeRelation;
    rationale?: string;
  }) => Promise<EdgeModel[] | null>;
  updateEdge: (
    edgeId: string,
    payload: Partial<EdgeFields>
  ) => Promise<EdgeModel | null>;
  deleteEdge: (edgeId: string) => Promise<boolean>;
  saveViewStates: (
    items: LayoutItem[],
    opts?: { recordHistory?: boolean; baseline?: LayoutItem[]; onlyMissing?: boolean; onlyUnpinned?: boolean }
  ) => Promise<void>;
  toggleNodePinToContext: (nodeId: string) => Promise<void>;
  packActiveCanvas: (contract: CapsuleContract) => Promise<boolean>;
  compactSubcanvas: (payload: {
    node_ids: string[];
    subcanvas_title?: string;
    purpose?: string;
  }) => Promise<boolean>;
  deleteCanvas: (canvasId: string) => Promise<boolean>;
  importCapsule: (capsuleId: string, targetNodeId?: string) => Promise<boolean>;
  expandCapsule: (capsuleId: string, query?: string) => Promise<void>;
  runTraceImpact: (source?: string | DriftImpactSummary) => Promise<void>;
  resetEventSeq: () => void;

  handleServerEvent: (ev: ServerEvent) => void;
  resyncMissedEvents: () => Promise<void>;
}

export type CanvasStoreApi = StoreApi<CanvasState>;

export const requests = { selectCanvasRequestSeq: 0, refreshCanvasRequestSeq: 0, refreshLintRequestSeq: 0 };
