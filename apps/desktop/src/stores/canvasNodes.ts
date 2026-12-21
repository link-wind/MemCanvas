import { useWorkspaceStore } from "./useWorkspaceStore";
import { requests, isCanvasReadOnly, nodeFields, sameValue, type CanvasState, type CanvasStoreApi } from "./canvasState";
import { createCanvasHistory } from "./canvasHistory";

export const canvasNodes = (
  set: CanvasStoreApi["setState"],
  get: CanvasStoreApi["getState"],
  history: ReturnType<typeof createCanvasHistory>,
): Pick<CanvasState,
    "createNodeAt" | "upsertNode" | "loadNodeForEdit" | "saveNodeFields" | "archiveNode" |
    "attachNodeArtifact" | "detachNodeArtifact"
> => ({
  createNodeAt: async (pos, payload) => {
    if (isCanvasReadOnly(get())) return null;
    const scope = requests.selectCanvasRequestSeq;
    const created = await get().upsertNode({
      kind: payload.kind,
      title: payload.title,
      content: payload.content ?? "",
      progress: payload.progress ?? "planned",
      attachments: payload.attachments,
    });
    if (!created || scope !== requests.selectCanvasRequestSeq) return null;
    await get().saveViewStates([
      {
        node_id: created.id,
        x: Math.round(pos.x),
        y: Math.round(pos.y),
        pinned_by_user: true,
      },
    ], { recordHistory: false });
    if (scope !== requests.selectCanvasRequestSeq) return null;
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
    const scope = requests.selectCanvasRequestSeq;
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
      requests.refreshCanvasRequestSeq += 1;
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
      history.applyNode(requests.selectCanvasRequestSeq, result.node, result.working_rev)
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
    const { client, workspace, pushToast, refreshWorkspaceLists } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail || isCanvasReadOnly(get())) return null;
    const current = () => useWorkspaceStore.getState().client === client &&
      useWorkspaceStore.getState().workspace?.workspace_dir === workspace?.workspace_dir &&
      get().activeCanvasId === detail.canvas.id;
    try {
      const res = await client.attachNodeArtifact(
        detail.canvas.id,
        nodeId,
        detail.canvas.working_rev,
        attachment
      );
      if (!current()) return null;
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
      if (current()) pushToast(err instanceof Error ? err.message : String(err), "error");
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

});
