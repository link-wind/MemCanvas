import { create } from "zustand";
import { canvasNavigation } from "./canvasNavigation";
import { canvasNodes } from "./canvasNodes";
import { canvasGraph } from "./canvasGraph";
import { canvasEvents } from "./canvasEvents";
import { type CanvasState, type CanvasStoreApi } from "./canvasState";
import { createCanvasHistory } from "./canvasHistory";

export { isCanvasReadOnly, isCanvasReplayReadOnly, capsuleIdForNode, unfoldableCapsuleIds, canvasBreadcrumbs, computeLocalImpact, type CompileHighlightState, type NodeEditTarget, type NodeDraftFields, type NodeEditVersion } from "./canvasState";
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

  ...canvasNavigation(set, get, history),
  ...canvasNodes(set, get, history),
  ...canvasGraph(set, get, history),
  ...canvasEvents(set, get),
});

export const useCanvasStore = create<CanvasState>((set, get) =>
  createCanvasState(set, get, createCanvasHistory(set, get))
);
