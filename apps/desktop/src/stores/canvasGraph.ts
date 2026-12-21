import { useWorkspaceStore } from "./useWorkspaceStore";
import { requests,
  type LayoutItem, isCanvasReadOnly, sameValue, edgeFields, layoutPayload, applyLayout,
  computeLocalImpact, type CanvasState, type CanvasStoreApi,
} from "./canvasState";
import { createCanvasHistory } from "./canvasHistory";

export const canvasGraph = (
  set: CanvasStoreApi["setState"],
  get: CanvasStoreApi["getState"],
  history: ReturnType<typeof createCanvasHistory>,
): Pick<CanvasState,
    "linkEdge" | "saveViewStates" | "toggleNodePinToContext" | "packActiveCanvas" | "compactSubcanvas" |
    "deleteCanvas" | "updateEdge" | "deleteEdge" | "importCapsule" | "expandCapsule" |
    "runTraceImpact"
> => ({
  linkEdge: ({ srcNodeId, dstNodeId, relation, rationale }) => history.write(async () => {
    const { client, pushToast } = useWorkspaceStore.getState();
    const detail = history.currentDetail();
    if (!client || !detail || get().isApplyingHistory || isCanvasReadOnly(get())) return null;
    const scope = requests.selectCanvasRequestSeq;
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
      if (scope === requests.selectCanvasRequestSeq) set({ linkSourceNodeId: null });
      return result.edges;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
      return null;
    }
  }),

  saveViewStates: (requested, opts) => {
    if (get().isApplyingHistory || isCanvasReadOnly(get()) || !requested.length) return Promise.resolve();
    const scope = requests.selectCanvasRequestSeq;
    return history.queueLayout(async () => {
      const { client, pushToast } = useWorkspaceStore.getState();
      const detail = history.currentDetail();
      if (!client || !detail || scope !== requests.selectCanvasRequestSeq) return;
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
        if (current && scope === requests.selectCanvasRequestSeq) {
          requests.refreshCanvasRequestSeq += 1;
          set({ detail: applyLayout(current, items) });
          if (before.length) history.record({ type: "layout_move", before, after });
        }
      } catch (err) {
        if (opts?.recordHistory !== false && scope === requests.selectCanvasRequestSeq) {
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
    const scope = requests.selectCanvasRequestSeq;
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
    const scope = requests.selectCanvasRequestSeq;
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

});
