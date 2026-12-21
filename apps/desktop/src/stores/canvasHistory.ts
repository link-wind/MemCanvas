import type { CanvasDetailResponse, EdgeModel, NodeModel } from "../api/types";
import { useWorkspaceStore } from "./useWorkspaceStore";
import { requests,
  HISTORY_LIMIT, type NodeFields, isCanvasReadOnly, type HistoryEntry, nodeFields, sameValue,
  edgeFields, replaceById, layoutPayload, applyLayout, type CanvasStoreApi,
} from "./canvasState";

export function createCanvasHistory(set: CanvasStoreApi["setState"], get: CanvasStoreApi["getState"]) {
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
    const scope = requests.selectCanvasRequestSeq;
    pendingWrites += 1;
    try {
      return await operation();
    } finally {
      if (scope === requests.selectCanvasRequestSeq) pendingWrites -= 1;
    }
  };

  const currentDetail = () => {
    const state = get();
    return state.detail?.canvas.id === state.activeCanvasId ? state.detail : null;
  };

  const applyChange = (scope: number, rev: number, update: (detail: CanvasDetailResponse) => CanvasDetailResponse) => {
    const detail = currentDetail();
    if (scope !== requests.selectCanvasRequestSeq || !detail) return false;
    if (rev >= detail.canvas.working_rev) {
      requests.refreshCanvasRequestSeq += 1;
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
    const scope = requests.selectCanvasRequestSeq;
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
          if (current && scope === requests.selectCanvasRequestSeq) {
            requests.refreshCanvasRequestSeq += 1;
            set({ detail: applyLayout(current, items) });
          }
          break;
        }
      }
      if (scope !== requests.selectCanvasRequestSeq) return;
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
      if (scope !== requests.selectCanvasRequestSeq) return;
      const action = undo ? (locale === "zh" ? "撤销失败" : "Undo failed") : (locale === "zh" ? "重做失败" : "Redo failed");
      pushToast(`${action} · ${error instanceof Error ? error.message : String(error)}`, "error");
      void get().refreshActiveCanvas().catch(() => {});
    } finally {
      if (scope === requests.selectCanvasRequestSeq) set({ isApplyingHistory: false });
    }
  };

  const queueLayout = (operation: () => Promise<void>) => write(() => {
    pendingLayout = pendingLayout.then(operation);
    return pendingLayout;
  });

  return { clearHistory, record, write, currentDetail, applyNode, applyEdge, replay, queueLayout };
}
