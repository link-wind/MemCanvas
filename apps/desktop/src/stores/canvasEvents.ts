import type { NodeModel } from "../api/types";
import { rootCanvasId, useWorkspaceStore } from "./useWorkspaceStore";
import { unfoldableCapsuleIds, type CanvasState, type CanvasStoreApi } from "./canvasState";

let wsRefreshDebounceTimer: number | null = null;
export const canvasEvents = (
  set: CanvasStoreApi["setState"],
  get: CanvasStoreApi["getState"],
): Pick<CanvasState,
    "resetEventSeq" | "handleServerEvent" | "resyncMissedEvents"
> => ({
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
