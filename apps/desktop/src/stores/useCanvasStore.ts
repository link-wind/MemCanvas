import { create } from "zustand";

import type {
  AttachmentModel,
  CanvasDetailResponse,
  CanvasLintResponse,
  CapsuleContract,
  DriftImpactSummary,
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

let selectCanvasRequestSeq = 0;
let refreshCanvasRequestSeq = 0;
let refreshLintRequestSeq = 0;
let wsRefreshDebounceTimer: number | null = null;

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
  nodeFocusRequest: { nodeId: string } | null;
  focusTitleToken: number;
  highlightedNodeIds: Set<string>;
  expandedResult: ExpandResult | null;
  impactResult: TraceImpactResult | null;
  lintResult: CanvasLintResponse | null;
  linkSourceNodeId: string | null;
  lastEventSeq: number;

  selectCanvas: (canvasId: string | null, opts?: { keepBreadcrumbs?: boolean }) => Promise<void>;
  drillIntoCanvas: (targetCanvasId: string) => Promise<void>;
  navigateBreadcrumb: (canvasId: string) => Promise<void>;
  refreshActiveCanvas: () => Promise<void>;
  refreshLint: () => Promise<void>;
  setSelectedNodeId: (nodeId: string | null) => void;
  focusCanvasNode: (nodeId: string) => void;
  setHighlightedNodeIds: (ids: Set<string>) => void;
  clearExpandedResult: () => void;
  clearImpact: () => void;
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
    payload: { relation?: EdgeRelation; rationale?: string }
  ) => Promise<EdgeModel | null>;
  deleteEdge: (edgeId: string) => Promise<boolean>;
  saveViewStates: (
    items: Array<{
      node_id: string;
      x: number;
      y: number;
      pinned_by_user: boolean;
      pinned_to_context?: boolean;
    }>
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

export const useCanvasStore = create<CanvasState>((set, get) => ({
  activeCanvasId: null,
  breadcrumbs: [],
  detail: null,
  loadingCanvas: false,
  selectedNodeId: null,
  nodeFocusRequest: null,
  focusTitleToken: 0,
  highlightedNodeIds: new Set(),
  expandedResult: null,
  impactResult: null,
  lintResult: null,
  linkSourceNodeId: null,
  lastEventSeq: 0,

  selectCanvas: async (canvasId, opts) => {
    const { client, pushToast, refreshRepoStatus } = useWorkspaceStore.getState();
    const keepBreadcrumbs = Boolean(opts?.keepBreadcrumbs);
    if (!canvasId) {
      set({
        activeCanvasId: null,
        breadcrumbs: [],
        detail: null,
        selectedNodeId: null,
        nodeFocusRequest: null,
        highlightedNodeIds: new Set(),
        expandedResult: null,
        impactResult: null,
        lintResult: null,
        linkSourceNodeId: null,
      });
      void refreshRepoStatus();
      return;
    }
    if (!client) return;
    const reqSeq = ++selectCanvasRequestSeq;
    refreshCanvasRequestSeq += 1;

    if (canvasId !== get().activeCanvasId) {
      useWorkspaceStore.setState({ repoStatus: null });
    }
    set((state) => ({
      activeCanvasId: canvasId,
      breadcrumbs: keepBreadcrumbs ? state.breadcrumbs : [],
      loadingCanvas: true,
      selectedNodeId: null,
      nodeFocusRequest: null,
      highlightedNodeIds: new Set(),
      expandedResult: null,
      impactResult: null,
      lintResult: null,
      linkSourceNodeId: null,
    }));
    try {
      const [det, events, lint] = await Promise.all([
        client.getCanvasDetail(canvasId),
        client.listCanvasEvents(canvasId, 0).catch(() => []),
        client.lintCanvas(canvasId).catch(() => null),
      ]);
      if (reqSeq !== selectCanvasRequestSeq || get().activeCanvasId !== canvasId) return;
      const maxSeq = events.reduce((acc, ev) => Math.max(acc, ev.seq ?? 0), get().lastEventSeq);
      set({ detail: det, lintResult: lint, loadingCanvas: false, lastEventSeq: maxSeq });
      void refreshRepoStatus(canvasId);
    } catch (err) {
      if (reqSeq !== selectCanvasRequestSeq) return;
      set({ loadingCanvas: false });
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  drillIntoCanvas: async (targetCanvasId) => {
    const current = get().detail?.canvas;
    if (!current || current.id === targetCanvasId) return;
    set((state) => {
      const already = state.breadcrumbs.some((b) => b.id === current.id);
      return {
        breadcrumbs: already
          ? state.breadcrumbs
          : [...state.breadcrumbs, { id: current.id, title: current.title }],
      };
    });
    await get().selectCanvas(targetCanvasId, { keepBreadcrumbs: true });
  },

  navigateBreadcrumb: async (canvasId) => {
    set((state) => {
      const idx = state.breadcrumbs.findIndex((b) => b.id === canvasId);
      return {
        breadcrumbs: idx >= 0 ? state.breadcrumbs.slice(0, idx) : [],
      };
    });
    await get().selectCanvas(canvasId, { keepBreadcrumbs: true });
  },

  refreshActiveCanvas: async () => {
    const { client } = useWorkspaceStore.getState();
    const canvasId = get().activeCanvasId;
    if (!client || !canvasId) return;
    const reqSeq = ++refreshCanvasRequestSeq;
    const [det, lint] = await Promise.all([
      client.getCanvasDetail(canvasId),
      client.lintCanvas(canvasId).catch(() => null),
    ]);
    if (reqSeq !== refreshCanvasRequestSeq || get().activeCanvasId !== canvasId) return;
    set({ detail: det, lintResult: lint });
  },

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
  focusCanvasNode: (nodeId) => set({ selectedNodeId: nodeId, nodeFocusRequest: { nodeId } }),
  setHighlightedNodeIds: (highlightedNodeIds) => set({ highlightedNodeIds }),
  clearExpandedResult: () => set({ expandedResult: null }),
  clearImpact: () => set({ impactResult: null }),
  startLinkMode: (linkSourceNodeId) => set({ linkSourceNodeId, impactResult: null }),
  cancelLinkMode: () => set({ linkSourceNodeId: null }),

  createNodeAt: async (pos, payload) => {
    const created = await get().upsertNode({
      kind: payload.kind,
      title: payload.title,
      content: payload.content ?? "",
      progress: payload.progress ?? "planned",
      attachments: payload.attachments,
    });
    if (!created) return null;
    await get().saveViewStates([
      {
        node_id: created.id,
        x: Math.round(pos.x),
        y: Math.round(pos.y),
        pinned_by_user: true,
      },
    ]);
    set((state) => ({
      selectedNodeId: created.id,
      focusTitleToken: state.focusTitleToken + 1,
    }));
    return created;
  },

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

  archiveNode: async (nodeId) => {
    const { client, pushToast, refreshWorkspaceLists, locale } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail) return false;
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
            pinned_to_context: it.pinned_to_context ?? prev?.pinned_to_context ?? false,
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

  toggleNodePinToContext: async (nodeId) => {
    const detail = get().detail;
    if (!detail) return;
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

  compactSubcanvas: async (payload) => {
    const { client, refreshWorkspaceLists, pushToast, locale } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail) return false;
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
          set({ activeCanvasId: null, detail: null, lintResult: null });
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

  updateEdge: async (edgeId, payload) => {
    const { client, pushToast } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail) return null;
    try {
      const res = await client.updateEdge(detail.canvas.id, edgeId, {
        expected_rev: detail.canvas.working_rev,
        ...payload,
      });
      await get().refreshActiveCanvas();
      return res.edge;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return null;
    }
  },

  deleteEdge: async (edgeId) => {
    const { client, pushToast, locale } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail) return false;
    try {
      await client.deleteEdge(detail.canvas.id, edgeId, detail.canvas.working_rev);
      await get().refreshActiveCanvas();
      pushToast(locale === "zh" ? "已删除连线" : "Edge removed", "info");
      return true;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return false;
    }
  },

  importCapsule: async (capsuleId, targetNodeId) => {
    const { client, refreshWorkspaceLists, pushToast } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail) return false;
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
      const sourceNodeId = source.source_node_ids[0];
      if (!sourceNodeId) return;
      const total = detail.nodes.filter((node) => node.status !== "archived").length;
      const untouched = Math.max(0, total - source.source_node_ids.length - source.affected_node_ids.length);
      set({
        selectedNodeId: sourceNodeId,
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
      set({ lastEventSeq: 0 });
      void refreshWorkspaceLists().then((canvases) => {
        const nextId = canvases[0]?.id ?? null;
        void get().selectCanvas(nextId);
      });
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
          return {
            selectedNodeId: nextSelected,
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
            set({ activeCanvasId: null, detail: null, lintResult: null });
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
}));
