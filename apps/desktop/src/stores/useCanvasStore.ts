import { create } from "zustand";

import type {
  AttachmentModel,
  CanvasDetailResponse,
  CanvasLintResponse,
  CapsuleContract,
  EdgeModel,
  EdgeRelation,
  ExpandResult,
  NodeKind,
  NodeModel,
  NodeProgress,
  ServerEvent,
  TraceImpactResult,
} from "../api/types";
import { useWorkspaceStore } from "./useWorkspaceStore";

/** Local BFS fallback if backend /trace-impact is unavailable. */
export function computeLocalImpact(
  detail: CanvasDetailResponse,
  sourceNodeId: string
): TraceImpactResult {
  const affectedNodes = new Set<string>();
  const affectedEdges = new Set<string>();
  const queue: string[] = [sourceNodeId];
  const validNodeIds = new Set(detail.nodes.map((n) => n.id));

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

  const total = detail.nodes.length;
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
  detail: CanvasDetailResponse | null;
  loadingCanvas: boolean;
  selectedNodeId: string | null;
  highlightedNodeIds: Set<string>;
  expandedResult: ExpandResult | null;
  impactResult: TraceImpactResult | null;
  lintResult: CanvasLintResponse | null;
  linkSourceNodeId: string | null;
  lastEventSeq: number;

  selectCanvas: (canvasId: string | null) => Promise<void>;
  refreshActiveCanvas: () => Promise<void>;
  refreshLint: () => Promise<void>;
  setSelectedNodeId: (nodeId: string | null) => void;
  setHighlightedNodeIds: (ids: Set<string>) => void;
  clearExpandedResult: () => void;
  clearImpact: () => void;
  startLinkMode: (sourceNodeId: string) => void;
  cancelLinkMode: () => void;

  upsertNode: (payload: {
    node_id?: string;
    kind: NodeKind;
    title: string;
    content: string;
    source_ref?: string | null;
    progress?: NodeProgress | null;
    attachments?: AttachmentModel[];
  }) => Promise<NodeModel | null>;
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
  saveViewStates: (
    items: Array<{ node_id: string; x: number; y: number; pinned_by_user: boolean }>
  ) => Promise<void>;
  packActiveCanvas: (contract: CapsuleContract) => Promise<boolean>;
  importCapsule: (capsuleId: string) => Promise<boolean>;
  expandCapsule: (capsuleId: string, query?: string) => Promise<void>;
  runTraceImpact: (nodeId?: string) => Promise<void>;

  handleServerEvent: (ev: ServerEvent) => void;
  resyncMissedEvents: () => Promise<void>;
}

export const useCanvasStore = create<CanvasState>((set, get) => ({
  activeCanvasId: null,
  detail: null,
  loadingCanvas: false,
  selectedNodeId: null,
  highlightedNodeIds: new Set(),
  expandedResult: null,
  impactResult: null,
  lintResult: null,
  linkSourceNodeId: null,
  lastEventSeq: 0,

  selectCanvas: async (canvasId) => {
    const { client, pushToast } = useWorkspaceStore.getState();
    if (!canvasId) {
      set({
        activeCanvasId: null,
        detail: null,
        selectedNodeId: null,
        highlightedNodeIds: new Set(),
        expandedResult: null,
        impactResult: null,
        lintResult: null,
        linkSourceNodeId: null,
      });
      return;
    }
    if (!client) return;

    set({
      activeCanvasId: canvasId,
      loadingCanvas: true,
      selectedNodeId: null,
      highlightedNodeIds: new Set(),
      expandedResult: null,
      impactResult: null,
      lintResult: null,
      linkSourceNodeId: null,
    });
    try {
      const [det, events, lint] = await Promise.all([
        client.getCanvasDetail(canvasId),
        client.listCanvasEvents(canvasId, 0).catch(() => []),
        client.lintCanvas(canvasId).catch(() => null),
      ]);
      const maxSeq = events.reduce((acc, ev) => Math.max(acc, ev.seq ?? 0), get().lastEventSeq);
      set({ detail: det, lintResult: lint, loadingCanvas: false, lastEventSeq: maxSeq });
    } catch (err) {
      set({ loadingCanvas: false });
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  refreshActiveCanvas: async () => {
    const { client } = useWorkspaceStore.getState();
    const canvasId = get().activeCanvasId;
    if (!client || !canvasId) return;
    const [det, lint] = await Promise.all([
      client.getCanvasDetail(canvasId),
      client.lintCanvas(canvasId).catch(() => null),
    ]);
    set({ detail: det, lintResult: lint });
  },

  refreshLint: async () => {
    const { client } = useWorkspaceStore.getState();
    const canvasId = get().activeCanvasId;
    if (!client || !canvasId) return;
    const lint = await client.lintCanvas(canvasId).catch(() => null);
    set({ lintResult: lint });
  },

  setSelectedNodeId: (selectedNodeId) => set({ selectedNodeId }),
  setHighlightedNodeIds: (highlightedNodeIds) => set({ highlightedNodeIds }),
  clearExpandedResult: () => set({ expandedResult: null }),
  clearImpact: () => set({ impactResult: null }),
  startLinkMode: (linkSourceNodeId) => set({ linkSourceNodeId, impactResult: null }),
  cancelLinkMode: () => set({ linkSourceNodeId: null }),

  upsertNode: async (payload) => {
    const { client, pushToast } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail) return null;
    try {
      const res = await client.upsertNode(detail.canvas.id, {
        expected_rev: detail.canvas.working_rev,
        ...payload,
      });
      // Optimistically apply returned node + working_rev without full workspace reload.
      set((state) => {
        if (!state.detail || state.detail.canvas.id !== detail.canvas.id) return state;
        const exists = state.detail.nodes.some((n) => n.id === res.node.id);
        const nextNodes = exists
          ? state.detail.nodes.map((n) => (n.id === res.node.id ? res.node : n))
          : [...state.detail.nodes, res.node];
        return {
          detail: {
            ...state.detail,
            canvas: { ...state.detail.canvas, working_rev: res.working_rev },
            nodes: nextNodes,
          },
          selectedNodeId: res.node.id,
        };
      });
      void get().refreshLint();
      return res.node;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return null;
    }
  },

  attachNodeArtifact: async (nodeId, attachment) => {
    const { client, pushToast, refreshWorkspaceLists } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail) return null;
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
    if (!client || !detail) return false;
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

  linkEdge: async ({ srcNodeId, dstNodeId, relation, rationale }) => {
    const { client, pushToast } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail) return null;
    const canvasId = detail.canvas.id;
    try {
      const res = await client.linkEdge(canvasId, detail.canvas.working_rev, {
        src_ref: `${canvasId}@HEAD:${srcNodeId}`,
        dst_ref: `${canvasId}@HEAD:${dstNodeId}`,
        relation,
        rationale: rationale || "",
      });
      set((state) => {
        if (!state.detail || state.detail.canvas.id !== canvasId) return state;
        const existingIds = new Set(state.detail.edges.map((e) => e.id));
        const mergedEdges = [
          ...state.detail.edges,
          ...res.edges.filter((e) => !existingIds.has(e.id)),
        ];
        return {
          detail: {
            ...state.detail,
            canvas: { ...state.detail.canvas, working_rev: res.working_rev },
            edges: mergedEdges,
          },
          linkSourceNodeId: null,
        };
      });
      return res.edges;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return null;
    }
  },

  saveViewStates: async (items) => {
    const { client } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail || items.length === 0) return;
    try {
      await client.saveViewStates(detail.canvas.id, items);
      set((state) => {
        if (!state.detail || state.detail.canvas.id !== detail.canvas.id) return state;
        const map = new Map(state.detail.view_states.map((v) => [v.node_id, v]));
        for (const it of items) {
          const prev = map.get(it.node_id);
          map.set(it.node_id, {
            canvas_id: detail.canvas.id,
            node_id: it.node_id,
            x: it.x,
            y: it.y,
            width: prev?.width ?? null,
            height: prev?.height ?? null,
            collapsed: prev?.collapsed ?? false,
            pinned_by_user: it.pinned_by_user,
            color: prev?.color ?? null,
          });
        }
        return {
          detail: {
            ...state.detail,
            view_states: Array.from(map.values()),
          },
        };
      });
    } catch {
      // Non-critical UI coordinate persistence error.
    }
  },

  packActiveCanvas: async (contract) => {
    const { client, refreshWorkspaceLists, pushToast } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail) return false;
    try {
      await client.packCanvas(detail.canvas.id, detail.canvas.working_rev, contract);
      await Promise.all([refreshWorkspaceLists(), get().refreshActiveCanvas()]);
      return true;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return false;
    }
  },

  importCapsule: async (capsuleId) => {
    const { client, refreshWorkspaceLists, pushToast } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail) return false;
    try {
      await client.importCapsule(detail.canvas.id, detail.canvas.working_rev, capsuleId);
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

  runTraceImpact: async (nodeId) => {
    const { client, pushToast } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!detail) return;
    const targetNodeId = nodeId ?? get().selectedNodeId ?? detail.nodes[0]?.id;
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

  handleServerEvent: (ev) => {
    if (typeof ev.seq === "number" && ev.seq > get().lastEventSeq) {
      set({ lastEventSeq: ev.seq });
    }
    const { refreshWorkspaceLists } = useWorkspaceStore.getState();
    const currentDetail = get().detail;
    const isCurrentCanvas =
      Boolean(currentDetail) && Boolean(ev.canvas_id) && ev.canvas_id === currentDetail?.canvas.id;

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
          return {
            detail: {
              ...state.detail,
              canvas:
                newRev !== null
                  ? { ...state.detail.canvas, working_rev: newRev }
                  : state.detail.canvas,
              nodes: nextNodes,
            },
          };
        });
        return;
      }
      // Fallback: only refresh the single active canvas, NOT all 4 workspace endpoints.
      void get().refreshActiveCanvas();
      return;
    }

    if (ev.event_type === "canvas.edge_linked" && isCurrentCanvas) {
      void get().refreshActiveCanvas();
      return;
    }

    if (ev.event_type === "capsule.packed" || ev.event_type === "capsule.imported") {
      void refreshWorkspaceLists();
      if (isCurrentCanvas) {
        void get().refreshActiveCanvas();
      }
    }
  },

  resyncMissedEvents: async () => {
    const { client } = useWorkspaceStore.getState();
    const { activeCanvasId, lastEventSeq } = get();
    if (!client || !activeCanvasId) return;
    try {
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
}));
