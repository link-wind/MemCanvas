import { useWorkspaceStore } from "./useWorkspaceStore";
import { requests,
  isCanvasReplayReadOnly, isCanvasReadOnly, unfoldableCapsuleIds, canvasBreadcrumbs, nodeFields,
  sameValue, type CanvasState, type CanvasStoreApi,
} from "./canvasState";
import { createCanvasHistory } from "./canvasHistory";

export const canvasNavigation = (
  set: CanvasStoreApi["setState"],
  get: CanvasStoreApi["getState"],
  history: ReturnType<typeof createCanvasHistory>,
): Pick<CanvasState,
    "selectCanvas" | "toggleUnfoldCapsuleNode" | "unfoldAllCapsules" | "foldAllCapsules" |
    "drillIntoCanvas" | "navigateBreadcrumb" | "refreshActiveCanvas" | "loadSnapshots" |
    "enterSnapshotReplay" | "createMilestoneSnapshot" | "toggleCleanArchitectureMode" |
    "toggleHighlightExtensionPoints" | "toggleDimPlannedNodes" | "updateNodeMetadata" |
    "refreshLint" | "setSelectedNodeId" | "setHoveredNodeId" | "focusCanvasNode" |
    "clearExpandedResult" | "clearImpact" | "setActiveCompileHighlight" |
    "clearActiveCompileHighlight" | "startLinkMode" | "cancelLinkMode"
> => ({
  selectCanvas: async (canvasId, opts) => {
    const { client, workspace, canvases, pushToast, refreshRepoStatus } = useWorkspaceStore.getState();
    const reqSeq = ++requests.selectCanvasRequestSeq;
    requests.refreshCanvasRequestSeq += 1;
    requests.refreshLintRequestSeq += 1;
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
      if (reqSeq !== requests.selectCanvasRequestSeq || get().activeCanvasId !== canvasId ||
          useWorkspaceStore.getState().client !== client) return;
      const maxSeq = events.reduce((acc, ev) => Math.max(acc, ev.seq ?? 0), get().lastEventSeq);
      set({ detail: det, lintResult: lint, snapshots, loadingCanvas: false, lastEventSeq: maxSeq });
      void refreshRepoStatus(canvasId);
    } catch (err) {
      if (reqSeq !== requests.selectCanvasRequestSeq || useWorkspaceStore.getState().client !== client) return;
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
    const scope = requests.selectCanvasRequestSeq;
    await selection;
    const { detail, activeCanvasId } = get();
    if (scope !== requests.selectCanvasRequestSeq || activeCanvasId !== targetCanvasId ||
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
    const reqSeq = ++requests.refreshCanvasRequestSeq;
    const [det, lint, snapshots] = await Promise.all([
      client.getCanvasDetail(canvasId),
      client.lintCanvas(canvasId).catch(() => null),
      client.listSnapshots
        ? client.listSnapshots(canvasId).catch(() => get().snapshots)
        : Promise.resolve(get().snapshots),
    ]);
    if (reqSeq !== requests.refreshCanvasRequestSeq || get().activeCanvasId !== canvasId) return;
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
    const scope = requests.selectCanvasRequestSeq;
    set({ loadingReplay: true, linkSourceNodeId: null, impactResult: null });
    try {
      const snap = await client.getSnapshotDetail(canvasId, version);
      if (scope !== requests.selectCanvasRequestSeq || get().activeCanvasId !== canvasId || !get().loadingReplay) return;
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
      if (scope !== requests.selectCanvasRequestSeq) return;
      set({ loadingReplay: false });
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  },

  createMilestoneSnapshot: async (commitMsg) => {
    const { client, pushToast, locale } = useWorkspaceStore.getState();
    const detail = get().detail;
    if (!client || !detail || isCanvasReadOnly(get())) return false;
    const scope = requests.selectCanvasRequestSeq;
    try {
      const res = await client.createSnapshot(
        detail.canvas.id,
        commitMsg.trim() || "Milestone snapshot",
        detail.canvas.working_rev
      );
      if (scope !== requests.selectCanvasRequestSeq || get().activeCanvasId !== detail.canvas.id) {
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
      const scope = requests.selectCanvasRequestSeq;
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
    const requestSeq = ++requests.refreshLintRequestSeq;
    const lint = await client.lintCanvas(canvasId).catch(() => null);
    if (
      requestSeq === requests.refreshLintRequestSeq &&
      canvasId === get().activeCanvasId &&
      workspace?.workspace_dir === useWorkspaceStore.getState().workspace?.workspace_dir
    ) {
      set({ lintResult: lint });
    }
  },

  setSelectedNodeId: (selectedNodeId) => set({ selectedNodeId }),
  setHoveredNodeId: (hoveredNodeId) => set({ hoveredNodeId }),
  focusCanvasNode: (nodeId, canvasId) => {
    const { detail, drillIntoCanvas, selectCanvas } = get();
    if (canvasId && canvasId !== detail?.canvas.id) {
      if (detail) void drillIntoCanvas(canvasId, nodeId);
      else void selectCanvas(canvasId).then(() => {
        if (get().detail?.canvas.id === canvasId) get().focusCanvasNode(nodeId);
      });
      return;
    }
    const node = detail?.nodes.find(n => n.id === nodeId);
    set({ selectedNodeId: nodeId, nodeFocusRequest: { nodeId },
      ...(node?.kind === "evidence" || node?.kind === "reference" ? { cleanArchitectureMode: false } : {}) });
  },
  clearExpandedResult: () => set({ expandedResult: null }),
  clearImpact: () => set({ impactResult: null }),
  setActiveCompileHighlight: (activeCompileHighlight) => set({ activeCompileHighlight }),
  clearActiveCompileHighlight: () => set({ activeCompileHighlight: null }),
  startLinkMode: (linkSourceNodeId) => {
    if (isCanvasReadOnly(get())) return;
    set({ linkSourceNodeId, impactResult: null });
  },
  cancelLinkMode: () => set({ linkSourceNodeId: null }),

});
