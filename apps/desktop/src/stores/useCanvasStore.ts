import { create, type StoreApi } from "zustand";

import type {
  AttachmentModel,
  CanvasDetailResponse,
  CanvasLintResponse,
  CanvasModel,
  CanvasSnapshotDetail,
  CanvasSnapshotSummary,
  CapsuleContract,
  DriftImpactSummary,
  EdgeModel,
  EdgeRelation,
  ExpandResult,
  HierarchyEdgeItem,
  NodeKind,
  NodeModel,
  NodeProgress,
  ServerEvent,
  TraceImpactResult,
  ViewStateModel,
} from "../api/types";
import { rootCanvasId, useWorkspaceStore } from "./useWorkspaceStore";

let selectCanvasRequestSeq = 0;
let refreshCanvasRequestSeq = 0;
let refreshLintRequestSeq = 0;
let wsRefreshDebounceTimer: number | null = null;
const HISTORY_LIMIT = 30;
type LayoutItem = Pick<ViewStateModel, "node_id" | "x" | "y" | "pinned_by_user" | "pinned_to_context">;
type NodeFields = Pick<NodeModel, "kind" | "title" | "content" | "source_ref" | "status" | "progress" | "attachments" | "metadata">;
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
type EdgeFields = Pick<EdgeModel, "relation" | "rationale" | "status">;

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
type HistoryEntry =
  | { type: "node_create"; id: string }
  | { type: "node_update"; id: string; before: NodeFields; after: NodeFields }
  | { type: "edge_create" | "edge_delete"; edge: EdgeModel }
  | { type: "edge_update"; id: string; before: EdgeFields; after: EdgeFields }
  | { type: "layout_move"; before: LayoutItem[]; after: LayoutItem[] };

function nodeFields(node: NodeModel): NodeFields {
  const { kind, title, content, source_ref, status, progress, attachments, metadata } = node;
  return { kind, title, content, source_ref, status, progress, attachments, metadata };
}

function sameValue(left: unknown, right: unknown): boolean {
  return JSON.stringify(left) === JSON.stringify(right);
}

function edgeFields(edge: EdgeFields): EdgeFields {
  const { relation, rationale, status } = edge;
  return { relation, rationale, status };
}

function replaceById<T extends { id: string }>(items: T[], item: T): T[] {
  return items.some((current) => current.id === item.id)
    ? items.map((current) => current.id === item.id ? item : current)
    : [...items, item];
}

function layoutPayload(detail: CanvasDetailResponse, items: LayoutItem[]) {
  const views = new Map(detail.view_states.map((view) => [view.node_id, view]));
  return items.map((item) => {
    const view = views.get(item.node_id);
    if (!view) return item;
    const { width, height, color, collapsed } = view;
    return { ...item, width, height, color, collapsed };
  });
}

function applyLayout(detail: CanvasDetailResponse, items: LayoutItem[]): CanvasDetailResponse {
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

interface CanvasState {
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
  focusCanvasNode: (nodeId: string) => void;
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

type CanvasStoreApi = StoreApi<CanvasState>;

function createCanvasHistory(set: CanvasStoreApi["setState"], get: CanvasStoreApi["getState"]) {
  let undoStack: HistoryEntry[] = [];
  let redoStack: HistoryEntry[] = [];
  let pendingWrites = 0;
  let pendingLayout = Promise.resolve();

  const clearHistory = () => {
    undoStack = [];
    redoStack = [];
    pendingWrites = 0;
    pendingLayout = Promise.resolve();
    set({ canUndo: false, canRedo: false, isApplyingHistory: false });
  };

  const record = (entry: HistoryEntry) => {
    if (get().isApplyingHistory) return;
    undoStack = [...undoStack.slice(1 - HISTORY_LIMIT), entry];
    redoStack = [];
    set({ canUndo: true, canRedo: false });
  };

  const write = async <T,>(operation: () => Promise<T>): Promise<T> => {
    const scope = selectCanvasRequestSeq;
    pendingWrites += 1;
    try {
      return await operation();
    } finally {
      if (scope === selectCanvasRequestSeq) pendingWrites -= 1;
    }
  };

  const currentDetail = () => {
    const state = get();
    return state.detail?.canvas.id === state.activeCanvasId ? state.detail : null;
  };

  const applyChange = (scope: number, rev: number, update: (detail: CanvasDetailResponse) => CanvasDetailResponse) => {
    const detail = currentDetail();
    if (scope !== selectCanvasRequestSeq || !detail) return false;
    if (rev >= detail.canvas.working_rev) {
      refreshCanvasRequestSeq += 1;
      set({ detail: update({ ...detail, canvas: { ...detail.canvas, working_rev: rev } }) });
    }
    return true;
  };

  const applyNode = (scope: number, node: NodeModel, rev: number) =>
    applyChange(scope, rev, (detail) => ({
      ...detail,
      nodes: replaceById(detail.nodes, node),
      edges: node.status !== "archived" ? detail.edges : detail.edges.map((edge) => {
        const ref = `${detail.canvas.id}@HEAD:${node.id}`;
        return edge.status === "active" && (edge.src_ref === ref || edge.dst_ref === ref)
          ? { ...edge, status: "archived" }
          : edge;
      }),
    }));

  const applyEdge = (scope: number, edge: EdgeModel, rev: number) =>
    applyChange(scope, rev, (detail) => ({ ...detail, edges: replaceById(detail.edges, edge) }));

  const replay = async (undo: boolean) => {
    const { client, pushToast, locale } = useWorkspaceStore.getState();
    const from = undo ? undoStack : redoStack;
    const entry = from.at(-1);
    const detail = currentDetail();
    if (!client || !detail || !entry || get().isApplyingHistory || isCanvasReadOnly(get()) || pendingWrites) return;
    const scope = selectCanvasRequestSeq;
    const { id: canvasId, working_rev: expected_rev } = detail.canvas;
    const missing = locale === "zh" ? "找不到原操作的节点或连线" : "The original node or edge is missing";
    const changed = locale === "zh" ? "原操作涉及的内容已发生更改" : "The content affected by this action has changed";
    let edgeRebind: { oldId: string; edge: EdgeModel } | undefined;
    set({ isApplyingHistory: true });
    try {
      switch (entry.type) {
        case "node_create":
        case "node_update": {
          const node = detail.nodes.find((item) => item.id === entry.id);
          if (!node) throw new Error(missing);
          const fields = nodeFields(node);
          if (entry.type === "node_create") {
            if (undo ? node.status === "archived" : node.status !== "archived") throw new Error(changed);
            const ref = `${canvasId}@HEAD:${node.id}`;
            if (undo && detail.edges.some((edge) => edge.status === "active" && (edge.src_ref === ref || edge.dst_ref === ref))) {
              throw new Error(changed);
            }
            fields.status = undo ? "archived" : "active";
            // Omitted attachments retain their existing fingerprints on a status-only update.
            delete fields.attachments;
          } else {
            const source = undo ? entry.after : entry.before;
            const target = undo ? entry.before : entry.after;
            if (fields.status !== source.status) throw new Error(changed);
            const restoreField = <K extends keyof NodeFields>(key: K) => {
              if (sameValue(source[key], target[key])) return;
              if (!sameValue(fields[key], source[key])) throw new Error(changed);
              fields[key] = target[key];
            };
            for (const key of Object.keys(source) as Array<keyof NodeFields>) restoreField(key);
            if (sameValue(source.attachments, target.attachments)) delete fields.attachments;
          }
          const result = await client.upsertNode(canvasId, { expected_rev, node_id: entry.id, ...fields });
          if (applyNode(scope, result.node, result.working_rev) &&
            result.node.status === "archived" && get().selectedNodeId === entry.id) {
            set({ selectedNodeId: null });
          }
          break;
        }
        case "edge_update": {
          const edge = detail.edges.find((item) => item.id === entry.id);
          if (!edge) throw new Error(missing);
          if (!sameValue(edgeFields(edge), undo ? entry.after : entry.before)) throw new Error(changed);
          const result = await client.updateEdge(canvasId, entry.id, {
            expected_rev, ...(undo ? entry.before : entry.after),
          });
          applyEdge(scope, result.edge, result.working_rev);
          break;
        }
        case "edge_create":
        case "edge_delete": {
          const { id, src_ref, dst_ref, relation } = entry.edge;
          if (undo === (entry.type === "edge_create")) {
            const edge = detail.edges.find((item) => item.id === id && item.status !== "archived");
            if (!edge) throw new Error(missing);
            if (!sameValue(edgeFields(edge), edgeFields(entry.edge))) throw new Error(changed);
            const result = await client.deleteEdge(canvasId, id, expected_rev);
            applyEdge(scope, result.edge, result.working_rev);
          } else {
            if (detail.edges.some((edge) => edge.status === "active" &&
              edge.src_ref === src_ref && edge.dst_ref === dst_ref && edge.relation === relation)) {
              throw new Error(changed);
            }
            const result = await client.linkEdge(canvasId, expected_rev, { src_ref, dst_ref, ...edgeFields(entry.edge) });
            const recreated = result.edges[0];
            if (!recreated) throw new Error(missing);
            applyEdge(scope, recreated, result.working_rev);
            edgeRebind = { oldId: id, edge: recreated };
          }
          break;
        }
        case "layout_move": {
          const items = undo ? entry.before : entry.after;
          if (items.some((item) => !detail.nodes.some((node) => node.id === item.node_id && node.status !== "archived"))) {
            throw new Error(missing);
          }
          await client.saveViewStates(canvasId, layoutPayload(detail, items));
          const current = currentDetail();
          if (current && scope === selectCanvasRequestSeq) {
            refreshCanvasRequestSeq += 1;
            set({ detail: applyLayout(current, items) });
          }
          break;
        }
      }
      if (scope !== selectCanvasRequestSeq) return;
      from.pop();
      (undo ? redoStack : undoStack).push(entry);
      if (edgeRebind) {
        const { oldId, edge } = edgeRebind;
        const rebind = (item: HistoryEntry): HistoryEntry => {
          if (item.type === "edge_update" && item.id === oldId) return { ...item, id: edge.id };
          if ((item.type === "edge_create" || item.type === "edge_delete") && item.edge.id === oldId) {
            return { ...item, edge: { ...item.edge, id: edge.id } };
          }
          return item;
        };
        undoStack = undoStack.map(rebind);
        redoStack = redoStack.map(rebind);
      }
      set({ canUndo: undoStack.length > 0, canRedo: redoStack.length > 0 });
      void get().refreshLint();
    } catch (error) {
      if (scope !== selectCanvasRequestSeq) return;
      const action = undo ? (locale === "zh" ? "撤销失败" : "Undo failed") : (locale === "zh" ? "重做失败" : "Redo failed");
      pushToast(`${action} · ${error instanceof Error ? error.message : String(error)}`, "error");
      void get().refreshActiveCanvas().catch(() => {});
    } finally {
      if (scope === selectCanvasRequestSeq) set({ isApplyingHistory: false });
    }
  };

  const queueLayout = (operation: () => Promise<void>) => write(() => {
    pendingLayout = pendingLayout.then(operation);
    return pendingLayout;
  });

  return { clearHistory, record, write, currentDetail, applyNode, applyEdge, replay, queueLayout };
}

const createCanvasState = (
  set: CanvasStoreApi["setState"],
  get: CanvasStoreApi["getState"],
  history: ReturnType<typeof createCanvasHistory>,
): CanvasState => ({
  activeCanvasId: null,
  unfoldedCapsuleNodeIds: [],
  breadcrumbs: [],
  detail: null,
  loadingCanvas: false,
  selectedNodeId: null,
  hoveredNodeId: null,
  nodeFocusRequest: null,
  focusTitleToken: 0,
  expandedResult: null,
  impactResult: null,
  activeCompileHighlight: null,
  lintResult: null,
  snapshots: [],
  replaySnapshot: null,
  loadingReplay: false,
  cleanArchitectureMode: false,
  highlightExtensionPoints: true,
  dimPlannedNodes: true,
  linkSourceNodeId: null,
  lastEventSeq: 0,
  canUndo: false,
  canRedo: false,
  isApplyingHistory: false,
  undo: () => history.replay(true),
  redo: () => history.replay(false),
  reset: async () => {
    set({ lastEventSeq: 0 });
    await get().selectCanvas(null);
  },

  selectCanvas: async (canvasId, opts) => {
    const { client, workspace, canvases, pushToast, refreshRepoStatus } = useWorkspaceStore.getState();
    const reqSeq = ++selectCanvasRequestSeq;
    refreshCanvasRequestSeq += 1;
    refreshLintRequestSeq += 1;
    history.clearHistory();
    if (!canvasId) {
      set({
        activeCanvasId: null,
        unfoldedCapsuleNodeIds: [],
        loadingCanvas: false,
        breadcrumbs: [],
        detail: null,
        selectedNodeId: null,
        hoveredNodeId: null,
        nodeFocusRequest: null,
        expandedResult: null,
        impactResult: null,
        activeCompileHighlight: null,
        lintResult: null,
        snapshots: [],
        replaySnapshot: null,
        loadingReplay: false,
        linkSourceNodeId: null,
      });
      void refreshRepoStatus();
      return;
    }
    if (!client) return;
    set((state) => ({
      activeCanvasId: canvasId,
      unfoldedCapsuleNodeIds: [],
      detail: canvasId === state.detail?.canvas.id ? state.detail : null,
      breadcrumbs: canvasBreadcrumbs(canvasId, canvases, workspace?.hierarchy_edges, opts?.parentCanvasId),
      loadingCanvas: true,
      selectedNodeId: null,
      hoveredNodeId: null,
      nodeFocusRequest: null,
      expandedResult: null,
      impactResult: null,
      activeCompileHighlight: null,
      lintResult: null,
      snapshots: canvasId === state.detail?.canvas.id ? state.snapshots : [],
      replaySnapshot: null,
      loadingReplay: false,
      linkSourceNodeId: null,
    }));
    try {
      const [det, events, lint, snapshots] = await Promise.all([
        client.getCanvasDetail(canvasId),
        client.listCanvasEvents(canvasId, 0).catch(() => []),
        client.lintCanvas(canvasId).catch(() => null),
        client.listSnapshots ? client.listSnapshots(canvasId).catch(() => []) : Promise.resolve([]),
      ]);
      if (reqSeq !== selectCanvasRequestSeq || get().activeCanvasId !== canvasId) return;
      const maxSeq = events.reduce((acc, ev) => Math.max(acc, ev.seq ?? 0), get().lastEventSeq);
      set({ detail: det, lintResult: lint, snapshots, loadingCanvas: false, lastEventSeq: maxSeq });
      void refreshRepoStatus(canvasId);
    } catch (err) {
      if (reqSeq !== selectCanvasRequestSeq) return;
      set({ loadingCanvas: false });
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  toggleUnfoldCapsuleNode: (nodeId) => set((state) => {
    if (isCanvasReplayReadOnly(state) || !unfoldableCapsuleIds(state.detail).includes(nodeId)) return state;
    const ids = state.unfoldedCapsuleNodeIds;
    return {
      unfoldedCapsuleNodeIds: ids.includes(nodeId) ? ids.filter((id) => id !== nodeId) : [...ids, nodeId],
      linkSourceNodeId: null,
      impactResult: null,
      expandedResult: null,
    };
  }),
  unfoldAllCapsules: () => set((state) => isCanvasReplayReadOnly(state) ? state : {
    unfoldedCapsuleNodeIds: unfoldableCapsuleIds(state.detail),
    linkSourceNodeId: null,
    impactResult: null,
    expandedResult: null,
  }),
  foldAllCapsules: () => set({ unfoldedCapsuleNodeIds: [] }),

  drillIntoCanvas: async (targetCanvasId, focusNodeId) => {
    const current = get().detail?.canvas;
    if (!current || current.id === targetCanvasId) return;
    const selection = get().selectCanvas(targetCanvasId, { parentCanvasId: current.id });
    const scope = selectCanvasRequestSeq;
    await selection;
    const { detail, activeCanvasId } = get();
    if (scope !== selectCanvasRequestSeq || activeCanvasId !== targetCanvasId ||
        detail?.canvas.id !== targetCanvasId || !focusNodeId) return;
    const target = detail.nodes.find((n) => n.id === focusNodeId && n.status !== "archived");
    if (!target) return;
    if (target.kind === "evidence" || target.kind === "reference") set({ cleanArchitectureMode: false });
    get().focusCanvasNode(target.id);
  },

  navigateBreadcrumb: async (canvasId) => {
    const crumbs = get().breadcrumbs;
    const idx = crumbs.findIndex((b) => b.id === canvasId);
    await get().selectCanvas(canvasId, { parentCanvasId: idx > 0 ? crumbs[idx - 1].id : undefined });
  },

  refreshActiveCanvas: async () => {
    const { client } = useWorkspaceStore.getState();
    const canvasId = get().activeCanvasId;
    if (!client || !canvasId) return;
    const reqSeq = ++refreshCanvasRequestSeq;
    const [det, lint, snapshots] = await Promise.all([
      client.getCanvasDetail(canvasId),
      client.lintCanvas(canvasId).catch(() => null),
      client.listSnapshots
        ? client.listSnapshots(canvasId).catch(() => get().snapshots)
        : Promise.resolve(get().snapshots),
    ]);
    if (reqSeq !== refreshCanvasRequestSeq || get().activeCanvasId !== canvasId) return;
    if (det.canvas.working_rev < (get().detail?.canvas.working_rev ?? 0)) return;
    const available = new Set(unfoldableCapsuleIds(det));
    set((state) => ({
      detail: det, lintResult: lint, snapshots,
      unfoldedCapsuleNodeIds: state.unfoldedCapsuleNodeIds.filter((id) => available.has(id)),
    }));
  },

  loadSnapshots: async (canvasId) => {
    const { client } = useWorkspaceStore.getState();
    const targetId = canvasId ?? get().activeCanvasId;
    if (!client || !targetId || !client.listSnapshots) return;
    const snapshots = await client.listSnapshots(targetId).catch(() => null);
    if (snapshots && get().activeCanvasId === targetId) {
      set({ snapshots });
    }
  },

  enterSnapshotReplay: async (version) => {
    get().foldAllCapsules();
    if (version === null) {
      set({ replaySnapshot: null, loadingReplay: false });
      return;
    }
    const { client, pushToast } = useWorkspaceStore.getState();
    const canvasId = get().activeCanvasId;
    if (!client || !canvasId) return;
    const scope = selectCanvasRequestSeq;
    set({ loadingReplay: true, linkSourceNodeId: null, impactResult: null });
    try {
      const snap = await client.getSnapshotDetail(canvasId, version);
      if (scope !== selectCanvasRequestSeq || get().activeCanvasId !== canvasId) return;
      const activeSnapIds = new Set(
        snap.nodes.filter((n) => n.status !== "archived").map((n) => n.id)
      );
      set((state) => ({
        replaySnapshot: snap,
        loadingReplay: false,
        selectedNodeId:
          state.selectedNodeId && activeSnapIds.has(state.selectedNodeId)
            ? state.selectedNodeId
            : null,
      }));
    } catch (err) {
      if (scope !== selectCanvasRequestSeq) return;
      set({ loadingReplay: false });
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  createMilestoneSnapshot: async (commitMsg) => {
    const { client, pushToast, locale } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail || isCanvasReadOnly(get())) return false;
    const scope = selectCanvasRequestSeq;
    try {
      const res = await client.createSnapshot(
        detail.canvas.id,
        commitMsg.trim() || "Milestone snapshot",
        detail.canvas.working_rev
      );
      if (scope !== selectCanvasRequestSeq || get().activeCanvasId !== detail.canvas.id) {
        return false;
      }
      set((state) => {
        if (!state.detail || state.detail.canvas.id !== detail.canvas.id) return state;
        const exists = state.snapshots.some((s) => s.version === res.snapshot.version);
        const nextSnapshots = exists
          ? state.snapshots.map((s) =>
              s.version === res.snapshot.version ? res.snapshot : s
            )
          : [...state.snapshots, res.snapshot];
        return {
          detail: {
            ...state.detail,
            canvas: {
              ...state.detail.canvas,
              working_rev: res.working_rev,
              latest_version: Math.max(state.detail.canvas.latest_version, res.snapshot.version),
            },
          },
          snapshots: nextSnapshots,
        };
      });
      pushToast(
        locale === "zh"
          ? `已定格里程碑 v${res.snapshot.version} · ${res.snapshot.commit_msg}`
          : `Saved milestone v${res.snapshot.version} · ${res.snapshot.commit_msg}`,
        "success"
      );
      return true;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return false;
    }
  },

  toggleCleanArchitectureMode: () =>
    set((state) => ({ cleanArchitectureMode: !state.cleanArchitectureMode })),

  toggleHighlightExtensionPoints: () =>
    set((state) => ({ highlightExtensionPoints: !state.highlightExtensionPoints })),

  toggleDimPlannedNodes: () =>
    set((state) => ({ dimPlannedNodes: !state.dimPlannedNodes })),

  updateNodeMetadata: (nodeId, patch) =>
    history.write(async () => {
      const { client, pushToast } = useWorkspaceStore.getState();
      const detail = history.currentDetail();
      if (!client || !detail || get().isApplyingHistory || isCanvasReadOnly(get())) return null;
      const existing = detail.nodes.find((n) => n.id === nodeId);
      if (!existing) return null;
      const scope = selectCanvasRequestSeq;
      const nextMetadata: Record<string, unknown> = { ...existing.metadata };
      for (const [k, v] of Object.entries(patch)) {
        if (v === null || v === undefined || v === "") {
          delete nextMetadata[k];
        } else {
          nextMetadata[k] = v;
        }
      }
      try {
        const result = await client.upsertNode(detail.canvas.id, {
          expected_rev: detail.canvas.working_rev,
          node_id: existing.id,
          kind: existing.kind,
          title: existing.title,
          content: existing.content,
          source_ref: existing.source_ref,
          status: existing.status,
          progress: existing.progress,
          metadata: nextMetadata,
        });
        if (history.applyNode(scope, result.node, result.working_rev)) {
          const before = nodeFields(existing);
          const after = nodeFields(result.node);
          if (!sameValue(before, after)) {
            history.record({ type: "node_update", id: result.node.id, before, after });
          }
        }
        return result.node;
      } catch (err) {
        pushToast(err instanceof Error ? err.message : String(err), "error");
        return null;
      }
    }),

  refreshLint: async () => {
    const { client, workspace } = useWorkspaceStore.getState();
    const canvasId = get().activeCanvasId;
    if (!client || !canvasId) return;
    const requestSeq = ++refreshLintRequestSeq;
    const lint = await client.lintCanvas(canvasId).catch(() => null);
    if (
      requestSeq === refreshLintRequestSeq &&
      canvasId === get().activeCanvasId &&
      workspace?.workspace_dir === useWorkspaceStore.getState().workspace?.workspace_dir
    ) {
      set({ lintResult: lint });
    }
  },

  setSelectedNodeId: (selectedNodeId) => set({ selectedNodeId }),
  setHoveredNodeId: (hoveredNodeId) => set({ hoveredNodeId }),
  focusCanvasNode: (nodeId) => set({ selectedNodeId: nodeId, nodeFocusRequest: { nodeId } }),
  clearExpandedResult: () => set({ expandedResult: null }),
  clearImpact: () => set({ impactResult: null }),
  setActiveCompileHighlight: (activeCompileHighlight) => set({ activeCompileHighlight }),
  clearActiveCompileHighlight: () => set({ activeCompileHighlight: null }),
  startLinkMode: (linkSourceNodeId) => {
    if (isCanvasReadOnly(get())) return;
    set({ linkSourceNodeId, impactResult: null });
  },
  cancelLinkMode: () => set({ linkSourceNodeId: null }),

  createNodeAt: async (pos, payload) => {
    if (isCanvasReadOnly(get())) return null;
    const scope = selectCanvasRequestSeq;
    const created = await get().upsertNode({
      kind: payload.kind,
      title: payload.title,
      content: payload.content ?? "",
      progress: payload.progress ?? "planned",
      attachments: payload.attachments,
    });
    if (!created || scope !== selectCanvasRequestSeq) return null;
    await get().saveViewStates([
      {
        node_id: created.id,
        x: Math.round(pos.x),
        y: Math.round(pos.y),
        pinned_by_user: true,
      },
    ], { recordHistory: false });
    if (scope !== selectCanvasRequestSeq) return null;
    set((state) => ({
      selectedNodeId: created.id,
      focusTitleToken: state.focusTitleToken + 1,
    }));
    return created;
  },

  upsertNode: (payload) => history.write(async () => {
    const { client, pushToast } = useWorkspaceStore.getState();
    const detail = history.currentDetail();
    if (!client || !detail || get().isApplyingHistory || isCanvasReadOnly(get())) return null;
    const scope = selectCanvasRequestSeq;
    const previous = detail.nodes.find((node) => node.id === payload.node_id);
    try {
      const result = await client.upsertNode(detail.canvas.id, {
        expected_rev: detail.canvas.working_rev,
        metadata: previous?.metadata,
        ...payload,
      });
      if (history.applyNode(scope, result.node, result.working_rev)) {
        if (!previous) history.record({ type: "node_create", id: result.node.id });
        else {
          const before = nodeFields(previous);
          const after = nodeFields(result.node);
          if (!sameValue(before, after)) {
            history.record({ type: "node_update", id: result.node.id, before, after });
          }
        }
        if (!payload.node_id) set({ selectedNodeId: result.node.id });
        void get().refreshLint();
      }
      return result.node;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return null;
    }
  }),

  loadNodeForEdit: async (target) => {
    const { client, workspace } = useWorkspaceStore.getState();
    if (!client || (workspace?.workspace_dir ?? null) !== target.workspaceDir) {
      throw new Error("The project is no longer connected.");
    }
    const detail = await client.getCanvasDetail(target.canvasId);
    const current = useWorkspaceStore.getState();
    if (current.client !== client || (current.workspace?.workspace_dir ?? null) !== target.workspaceDir) {
      throw new Error("The project changed while loading the node.");
    }
    const node = detail.nodes.find((item) => item.id === target.nodeId && item.status !== "archived");
    if (!node) throw new Error("The node is unavailable.");
    const currentDetail = history.currentDetail();
    if (currentDetail?.canvas.id === target.canvasId && detail.canvas.working_rev >= currentDetail.canvas.working_rev) {
      refreshCanvasRequestSeq += 1;
      set({ detail });
    }
    return { node, revision: detail.canvas.working_rev };
  },

  saveNodeFields: (target, base, dirty) => history.write(async () => {
    if (isCanvasReadOnly(get())) {
      throw new Error("Canvas is in read-only mode.");
    }
    const { client, workspace } = useWorkspaceStore.getState();
    if (!client || (workspace?.workspace_dir ?? null) !== target.workspaceDir) {
      throw new Error("The project is no longer connected.");
    }
    const result = await client.upsertNode(target.canvasId, {
      expected_rev: base.revision,
      node_id: target.nodeId,
      kind: base.node.kind,
      title: base.node.title,
      content: base.node.content,
      source_ref: base.node.source_ref,
      progress: base.node.progress,
      status: base.node.status,
      ...dirty,
    });
    const current = useWorkspaceStore.getState();
    if (
      current.client === client && (current.workspace?.workspace_dir ?? null) === target.workspaceDir &&
      history.currentDetail()?.canvas.id === target.canvasId &&
      history.applyNode(selectCanvasRequestSeq, result.node, result.working_rev)
    ) {
      const before = nodeFields(base.node);
      const after = nodeFields(result.node);
      if (!sameValue(before, after)) {
        history.record({ type: "node_update", id: result.node.id, before, after });
      }
      void get().refreshLint();
    }
    return { node: result.node, revision: result.working_rev };
  }),

  archiveNode: async (nodeId) => {
    const { client, pushToast, refreshWorkspaceLists, locale } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail || isCanvasReadOnly(get())) return false;
    const target = detail.nodes.find((n) => n.id === nodeId);
    if (!target) return false;
    try {
      await client.upsertNode(detail.canvas.id, {
        expected_rev: detail.canvas.working_rev,
        node_id: target.id,
        kind: target.kind,
        title: target.title,
        content: target.content,
        source_ref: target.source_ref,
        status: "archived",
      });
      set((state) => ({
        selectedNodeId: state.selectedNodeId === nodeId ? null : state.selectedNodeId,
      }));
      await Promise.all([refreshWorkspaceLists(), get().refreshActiveCanvas()]);
      pushToast(
        locale === "zh" ? `已归档节点「${target.title}」` : `Archived "${target.title}"`,
        "info"
      );
      return true;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return false;
    }
  },

  attachNodeArtifact: async (nodeId, attachment) => {
    const { client, pushToast, refreshWorkspaceLists } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail || isCanvasReadOnly(get())) return null;
    try {
      const res = await client.attachNodeArtifact(
        detail.canvas.id,
        nodeId,
        detail.canvas.working_rev,
        attachment
      );
      set((state) => {
        if (!state.detail || state.detail.canvas.id !== detail.canvas.id) return state;
        return {
          detail: {
            ...state.detail,
            canvas: { ...state.detail.canvas, working_rev: res.working_rev },
            nodes: state.detail.nodes.map((n) => (n.id === res.node.id ? res.node : n)),
          },
        };
      });
      void Promise.all([refreshWorkspaceLists(), get().refreshLint()]);
      return res.attachment;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return null;
    }
  },

  detachNodeArtifact: async (nodeId, attachmentId) => {
    const { client, pushToast } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail || isCanvasReadOnly(get())) return false;
    try {
      const res = await client.detachNodeArtifact(
        detail.canvas.id,
        nodeId,
        attachmentId,
        detail.canvas.working_rev
      );
      set((state) => {
        if (!state.detail || state.detail.canvas.id !== detail.canvas.id) return state;
        return {
          detail: {
            ...state.detail,
            canvas: { ...state.detail.canvas, working_rev: res.working_rev },
            nodes: state.detail.nodes.map((n) => (n.id === res.node.id ? res.node : n)),
          },
        };
      });
      void get().refreshLint();
      return true;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return false;
    }
  },

  linkEdge: ({ srcNodeId, dstNodeId, relation, rationale }) => history.write(async () => {
    const { client, pushToast } = useWorkspaceStore.getState();
    const detail = history.currentDetail();
    if (!client || !detail || get().isApplyingHistory || isCanvasReadOnly(get())) return null;
    const scope = selectCanvasRequestSeq;
    const canvasId = detail.canvas.id;
    try {
      const result = await client.linkEdge(canvasId, detail.canvas.working_rev, {
        src_ref: `${canvasId}@HEAD:${srcNodeId}`,
        dst_ref: `${canvasId}@HEAD:${dstNodeId}`,
        relation,
        rationale: rationale || "",
      });
      for (const edge of result.edges) {
        if (!history.applyEdge(scope, edge, result.working_rev)) break;
        const previous = detail.edges.find((item) => item.id === edge.id);
        if (!previous) history.record({ type: "edge_create", edge });
        else {
          const before = edgeFields(previous);
          const after = edgeFields(edge);
          if (!sameValue(before, after)) {
            history.record({ type: "edge_update", id: edge.id, before, after });
          }
        }
      }
      if (scope === selectCanvasRequestSeq) set({ linkSourceNodeId: null });
      return result.edges;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return null;
    }
  }),

  saveViewStates: (requested, opts) => {
    if (get().isApplyingHistory || isCanvasReadOnly(get()) || !requested.length) return Promise.resolve();
    const scope = selectCanvasRequestSeq;
    return history.queueLayout(async () => {
      const { client, pushToast } = useWorkspaceStore.getState();
      const detail = history.currentDetail();
      if (!client || !detail || scope !== selectCanvasRequestSeq) return;
      const items = opts?.onlyMissing
        ? requested.filter((item) => !detail.view_states.some((view) => view.node_id === item.node_id))
        : opts?.onlyUnpinned
          ? requested.filter((item) => {
              const existing = detail.view_states.find((view) => view.node_id === item.node_id);
              return !existing || !existing.pinned_by_user;
            })
          : requested;
      if (!items.length) return;
      const updated = applyLayout(detail, items);
      const before: LayoutItem[] = [];
      const after: LayoutItem[] = [];
      if (opts?.recordHistory !== false) {
        const baselines = new Map((opts?.baseline ?? []).map((view) => [view.node_id, view]));
        for (const item of items) {
          const previous = detail.view_states.find((view) => view.node_id === item.node_id) ?? baselines.get(item.node_id);
          const next = updated.view_states.find((view) => view.node_id === item.node_id)!;
          const prior = previous ?? { ...item, pinned_by_user: false, pinned_to_context: false };
          const { node_id, x, y, pinned_by_user } = prior;
          const pinned_to_context = prior.pinned_to_context ?? false;
          if (x !== next.x || y !== next.y || pinned_by_user !== next.pinned_by_user || pinned_to_context !== next.pinned_to_context) {
            before.push({ node_id, x, y, pinned_by_user, pinned_to_context });
            after.push({ ...item, pinned_to_context: next.pinned_to_context });
          }
        }
      }
      try {
        await client.saveViewStates(detail.canvas.id, layoutPayload(detail, items));
        const current = history.currentDetail();
        if (current && scope === selectCanvasRequestSeq) {
          refreshCanvasRequestSeq += 1;
          set({ detail: applyLayout(current, items) });
          if (before.length) history.record({ type: "layout_move", before, after });
        }
      } catch (err) {
        if (opts?.recordHistory !== false && scope === selectCanvasRequestSeq) {
          pushToast(err instanceof Error ? err.message : String(err), "error");
          void get().refreshActiveCanvas().catch(() => {});
        }
      }
    });
  },

  toggleNodePinToContext: async (nodeId) => {
    const detail = get().detail;
    if (!detail || isCanvasReadOnly(get())) return;
    const prev = detail.view_states.find((v) => v.node_id === nodeId);
    const nextPinned = !Boolean(prev?.pinned_to_context);
    await get().saveViewStates([
      {
        node_id: nodeId,
        x: prev?.x ?? 80,
        y: prev?.y ?? 80,
        pinned_by_user: prev?.pinned_by_user ?? false,
        pinned_to_context: nextPinned,
      },
    ]);
  },

  packActiveCanvas: async (contract) => {
    const { client, refreshWorkspaceLists, pushToast } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail || isCanvasReadOnly(get())) return false;
    try {
      await client.packCanvas(detail.canvas.id, detail.canvas.working_rev, contract);
      await Promise.all([refreshWorkspaceLists(), get().refreshActiveCanvas()]);
      return true;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return false;
    }
  },

  compactSubcanvas: async (payload) => {
    const { client, refreshWorkspaceLists, pushToast, locale } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail || isCanvasReadOnly(get())) return false;
    try {
      const res = await client.compactSubcanvas(detail.canvas.id, {
        ...payload,
        expected_rev: detail.canvas.working_rev,
      });
      await Promise.all([refreshWorkspaceLists(), get().refreshActiveCanvas()]);
      pushToast(
        locale === "zh"
          ? `已将 ${res.archived_node_ids.length} 个节点折叠为子画布胶囊「${res.sub_canvas_title}」`
          : `Compacted ${res.archived_node_ids.length} nodes into Capsule "${res.sub_canvas_title}"`,
        "success"
      );
      return true;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return false;
    }
  },

  deleteCanvas: async (canvasId) => {
    const { client, refreshWorkspaceLists, pushToast, locale } = useWorkspaceStore.getState();
    if (!client) return false;
    try {
      const res = await client.deleteCanvas(canvasId);
      const remaining = await refreshWorkspaceLists();
      if (get().activeCanvasId === canvasId) {
        const nextId = remaining[0]?.id ?? null;
        if (nextId) {
          await get().selectCanvas(nextId);
        } else {
          await get().selectCanvas(null);
        }
      }
      pushToast(
        locale === "zh" ? `已删除画布「${res.title}」` : `Deleted canvas "${res.title}"`,
        "success"
      );
      return true;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return false;
    }
  },

  updateEdge: (edgeId, payload) => history.write(async () => {
    const { client, pushToast } = useWorkspaceStore.getState();
    const detail = history.currentDetail();
    const previous = detail?.edges.find((edge) => edge.id === edgeId);
    if (!client || !detail || !previous || get().isApplyingHistory || isCanvasReadOnly(get())) return null;
    const scope = selectCanvasRequestSeq;
    try {
      const result = await client.updateEdge(detail.canvas.id, edgeId, {
        expected_rev: detail.canvas.working_rev,
        ...payload,
      });
      if (history.applyEdge(scope, result.edge, result.working_rev)) {
        const before = edgeFields(previous);
        const after = edgeFields(result.edge);
        if (!sameValue(before, after)) {
          history.record({ type: "edge_update", id: edgeId, before, after });
        }
        void get().refreshLint();
      }
      return result.edge;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return null;
    }
  }),

  deleteEdge: (edgeId) => history.write(async () => {
    const { client, pushToast, locale } = useWorkspaceStore.getState();
    const detail = history.currentDetail();
    const edge = detail?.edges.find((item) => item.id === edgeId && item.status !== "archived");
    if (!client || !detail || !edge || get().isApplyingHistory || isCanvasReadOnly(get())) return false;
    const scope = selectCanvasRequestSeq;
    try {
      const result = await client.deleteEdge(detail.canvas.id, edgeId, detail.canvas.working_rev);
      if (history.applyEdge(scope, result.edge, result.working_rev)) {
        history.record({ type: "edge_delete", edge });
        void get().refreshLint();
        pushToast(locale === "zh" ? "已删除连线" : "Edge removed", "info");
      }
      return true;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return false;
    }
  }),

  importCapsule: async (capsuleId, targetNodeId) => {
    const { client, refreshWorkspaceLists, pushToast } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail || isCanvasReadOnly(get())) return false;
    try {
      await client.importCapsule(
        detail.canvas.id,
        detail.canvas.working_rev,
        capsuleId,
        targetNodeId
      );
      await Promise.all([refreshWorkspaceLists(), get().refreshActiveCanvas()]);
      return true;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return false;
    }
  },

  expandCapsule: async (capsuleId, query) => {
    const { client, pushToast } = useWorkspaceStore.getState();
    const activeCanvasId = get().activeCanvasId;
    if (!client || !activeCanvasId) return;
    try {
      const res = await client.expandCapsule(capsuleId, {
        query: query || "",
        via_canvas_id: activeCanvasId,
        token_budget: 1200,
        max_depth: 2,
      });
      set({ expandedResult: res, impactResult: null });
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  runTraceImpact: async (source) => {
    const { client, pushToast } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!detail) return;
    if (typeof source === "object") {
      const sourceNodeId = source.source_node_ids[0] ?? null;
      if (!sourceNodeId && !source.affected_node_ids.length) return;
      const total = detail.nodes.filter((node) => node.status !== "archived").length;
      const untouched = Math.max(0, total - source.source_node_ids.length - source.affected_node_ids.length);
      set({
        selectedNodeId: sourceNodeId ?? source.affected_node_ids[0],
        expandedResult: null,
        linkSourceNodeId: null,
        impactResult: {
          ...source,
          source_canvas_id: detail.canvas.id,
          source_node_id: sourceNodeId,
          total_nodes: total,
          dormant_ratio: total > 0 ? untouched / total : 0,
        },
      });
      return;
    }
    const firstActive = detail.nodes.find((n) => n.status !== "archived");
    const targetNodeId = source ?? get().selectedNodeId ?? firstActive?.id;
    if (!targetNodeId) return;

    set({ selectedNodeId: targetNodeId, expandedResult: null, linkSourceNodeId: null });
    if (!client) {
      set({ impactResult: computeLocalImpact(detail, targetNodeId) });
      return;
    }
    try {
      const res = await client.traceImpact(detail.canvas.id, targetNodeId);
      set({ impactResult: res });
    } catch {
      // Graceful local fallback if server is running an older build without /trace-impact.
      try {
        set({ impactResult: computeLocalImpact(detail, targetNodeId) });
      } catch (err) {
        pushToast(err instanceof Error ? err.message : String(err), "error");
      }
    }
  },

  resetEventSeq: () => set({ lastEventSeq: 0 }),

  handleServerEvent: (ev) => {
    if (typeof ev.seq === "number" && ev.seq > get().lastEventSeq) {
      set({ lastEventSeq: ev.seq });
    }
    const { refreshWorkspaceLists } = useWorkspaceStore.getState();
    const currentDetail = get().detail;
    const isCurrentCanvas =
      Boolean(currentDetail) && Boolean(ev.canvas_id) && ev.canvas_id === currentDetail?.canvas.id;

    const scheduleDebouncedRefresh = () => {
      if (wsRefreshDebounceTimer !== null) {
        window.clearTimeout(wsRefreshDebounceTimer);
      }
      wsRefreshDebounceTimer = window.setTimeout(() => {
        wsRefreshDebounceTimer = null;
        void get().refreshActiveCanvas();
      }, 150);
    };

    if (ev.event_type === "workspace.switched") {
      void get().reset();
      const workspaceDir = ev.payload?.workspace_dir;
      void refreshWorkspaceLists().then((canvases) => {
        const { workspace } = useWorkspaceStore.getState();
        const expectedWorkspace = typeof workspaceDir !== "string" || workspace?.workspace_dir === workspaceDir;
        if (!get().activeCanvasId && expectedWorkspace) {
          void get().selectCanvas(rootCanvasId(canvases, workspace));
        }
      }).catch(() => {});

      return;
    }

    if (ev.event_type === "workspace.repo_updated") {
      void Promise.all([refreshWorkspaceLists(), get().refreshLint()]).catch(() => {});
      return;
    }

    if (ev.event_type === "canvas.created") {
      void refreshWorkspaceLists();
      return;
    }

    if (ev.event_type === "canvas.node_upserted" && isCurrentCanvas) {
      const payloadNode = ev.payload?.node as NodeModel | undefined;
      const newRev = typeof ev.payload?.working_rev === "number" ? ev.payload.working_rev : null;
      if (payloadNode && payloadNode.id) {
        set((state) => {
          if (!state.detail) return state;
          const exists = state.detail.nodes.some((n) => n.id === payloadNode.id);
          const nextNodes = exists
            ? state.detail.nodes.map((n) => (n.id === payloadNode.id ? payloadNode : n))
            : [...state.detail.nodes, payloadNode];
          const nextSelected =
            payloadNode.status === "archived" && state.selectedNodeId === payloadNode.id
              ? null
              : state.selectedNodeId;
          const detail = {
            ...state.detail,
            canvas: newRev !== null
              ? { ...state.detail.canvas, working_rev: newRev }
              : state.detail.canvas,
            nodes: nextNodes,
          };
          const unfolded = state.unfoldedCapsuleNodeIds;
          return {
            selectedNodeId: nextSelected,
            detail,
            unfoldedCapsuleNodeIds: unfolded.includes(payloadNode.id) && !unfoldableCapsuleIds(detail).includes(payloadNode.id)
              ? unfolded.filter((id) => id !== payloadNode.id)
              : unfolded,
          };
        });
        return;
      }
      scheduleDebouncedRefresh();
      return;
    }

    if (
      (ev.event_type === "canvas.edge_linked" || ev.event_type === "canvas.edge_upserted") &&
      isCurrentCanvas
    ) {
      scheduleDebouncedRefresh();
      return;
    }

    if (
      ev.event_type === "canvas.snapshot_committed" &&
      isCurrentCanvas
    ) {
      void get().loadSnapshots(ev.canvas_id ?? undefined);
      return;
    }

    if (
      ev.event_type === "capsule.packed" ||
      ev.event_type === "capsule.imported" ||
      ev.event_type === "canvas.subcanvas_compacted"
    ) {
      void refreshWorkspaceLists();
      if (isCurrentCanvas) {
        scheduleDebouncedRefresh();
      }
      return;
    }

    if (ev.event_type === "canvas.deleted") {
      void refreshWorkspaceLists().then((remaining) => {
        if (ev.canvas_id && get().activeCanvasId === ev.canvas_id) {
          const nextId = remaining[0]?.id ?? null;
          if (nextId) {
            void get().selectCanvas(nextId);
          } else {
            set({ activeCanvasId: null, unfoldedCapsuleNodeIds: [], detail: null, lintResult: null });
          }
        }
      });
    }
  },

  resyncMissedEvents: async () => {
    const { client, refreshWorkspaceLists } = useWorkspaceStore.getState();
    const { activeCanvasId, lastEventSeq } = get();
    if (!client) return;
    try {
      await refreshWorkspaceLists();
      if (!activeCanvasId) return;
      const missed = await client.listCanvasEvents(activeCanvasId, lastEventSeq);
      if (missed.length > 0) {
        const maxSeq = missed.reduce((acc, ev) => Math.max(acc, ev.seq ?? 0), lastEventSeq);
        set({ lastEventSeq: maxSeq });
        await get().refreshActiveCanvas();
      }
    } catch {
      // ignore resync error
    }
  },
});

export const useCanvasStore = create<CanvasState>((set, get) =>
  createCanvasState(set, get, createCanvasHistory(set, get))
);
