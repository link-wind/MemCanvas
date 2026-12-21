import { beforeEach, describe, expect, it, vi } from "vitest";

import type { MemCanvasApiClient } from "../api/client";
import type { CanvasDetailResponse, EdgeModel, NodeModel, ViewStateModel } from "../api/types";
import { computeLocalImpact, useCanvasStore } from "./useCanvasStore";
import { useWorkspaceStore } from "./useWorkspaceStore";

const mockDetail: CanvasDetailResponse = {
  canvas: {
    id: "c_demo",
    title: "Demo",
    description: "",
    working_rev: 3,
    latest_version: 1,
    owner_scope: "human",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  },
  nodes: [
    {
      id: "ev_1",
      canvas_id: "c_demo",
      kind: "evidence",
      title: "Root Evidence",
      content: "Body",
      source_ref: null,
      status: "active",
      metadata: {},
    },
    {
      id: "cl_1",
      canvas_id: "c_demo",
      kind: "claim",
      title: "Claim",
      content: "",
      source_ref: null,
      status: "active",
      metadata: {},
    },
    {
      id: "dec_1",
      canvas_id: "c_demo",
      kind: "decision",
      title: "Decision",
      content: "",
      source_ref: null,
      status: "active",
      metadata: {},
    },
    {
      id: "q_unrelated",
      canvas_id: "c_demo",
      kind: "question",
      title: "Unrelated Question",
      content: "",
      source_ref: null,
      status: "active",
      metadata: {},
    },
  ],
  edges: [
    {
      id: "e1",
      canvas_id: "c_demo",
      src_ref: "c_demo:ev_1",
      dst_ref: "c_demo:cl_1",
      relation: "contradicts",
      status: "active",
      rationale: "",
    },
    {
      id: "e2",
      canvas_id: "c_demo",
      src_ref: "c_demo:cl_1",
      dst_ref: "c_demo:dec_1",
      relation: "depends_on",
      status: "active",
      rationale: "",
    },
  ],
  imports: [],
  imported_capsules: {},
  view_states: [],
};

describe("useCanvasStore & local impact", () => {
  beforeEach(() => {
    useCanvasStore.setState({
      activeCanvasId: "c_demo",
      detail: structuredClone(mockDetail),
      selectedNodeId: null,
      impactResult: null,
      lastEventSeq: 0,
    });
  });

  it("computes exact downstream nodes and dormant ratio", () => {
    const impact = computeLocalImpact(mockDetail, "ev_1");
    expect(impact.affected_node_ids).toEqual(["cl_1", "dec_1"]);
    expect(impact.affected_edge_ids).toEqual(["e1", "e2"]);
    expect(impact.dormant_ratio).toBeCloseTo(0.25, 3);
  });

  it("incrementally patches node upsert WS events without wiping unrelated state", () => {
    useCanvasStore.getState().handleServerEvent({
      seq: 12,
      event_type: "canvas.node_upserted",
      canvas_id: "c_demo",
      payload: {
        working_rev: 4,
        node: {
          id: "ev_new",
          canvas_id: "c_demo",
          kind: "evidence",
          title: "Streamed Node",
          content: "Arrived via WS",
          source_ref: null,
          status: "active",
          metadata: {},
        },
      },
    });

    const state = useCanvasStore.getState();
    expect(state.lastEventSeq).toBe(12);
    expect(state.detail?.canvas.working_rev).toBe(4);
    expect(state.detail?.nodes.some((n) => n.id === "ev_new")).toBe(true);
  });
});

describe("canvas undo and redo", () => {
  const state = useCanvasStore.getState;
  const nodeId = "ev_1";
  const toast = vi.fn();
  const api = {
    upsertNode: vi.fn<MemCanvasApiClient["upsertNode"]>(),
    linkEdge: vi.fn<MemCanvasApiClient["linkEdge"]>(),
    updateEdge: vi.fn<MemCanvasApiClient["updateEdge"]>(),
    deleteEdge: vi.fn<MemCanvasApiClient["deleteEdge"]>(),
    saveViewStates: vi.fn<MemCanvasApiClient["saveViewStates"]>(),
    lintCanvas: vi.fn().mockResolvedValue(null),
    getCanvasDetail: vi.fn(),
  };

  beforeEach(async () => {
    vi.clearAllMocks();
    useWorkspaceStore.setState({ client: api as unknown as MemCanvasApiClient, locale: "en", pushToast: toast });
    await state().reset();
    useCanvasStore.setState({ activeCanvasId: "c_demo", detail: structuredClone(mockDetail) });
  });

  it("keeps replay and compilation highlights intact on same-canvas navigation", () => {
    const activeCompileHighlight = { canvasId: "c_demo", includedIds: [nodeId], omittedIds: [], hintCapsuleNodeIds: [] };
    const replaySnapshot = { nodes: mockDetail.nodes } as NonNullable<ReturnType<typeof state>["replaySnapshot"]>;
    useCanvasStore.setState({ activeCompileHighlight, replaySnapshot });
    useWorkspaceStore.getState().focusCanvasNode(nodeId, "c_demo");
    expect(state().selectedNodeId).toBe(nodeId);
    expect(state().replaySnapshot).toBe(replaySnapshot);
    expect(state().activeCompileHighlight).toBe(activeCompileHighlight);
  });

  it("opens HEAD when a newly adopted node is absent from the replay", () => {
    const replaySnapshot = { nodes: mockDetail.nodes.filter(n => n.id !== nodeId) } as NonNullable<ReturnType<typeof state>["replaySnapshot"]>;
    useCanvasStore.setState({ replaySnapshot });
    useWorkspaceStore.getState().focusCanvasNode(nodeId, "c_demo");
    expect(state().replaySnapshot).toBeNull();
    expect(state().nodeFocusRequest?.nodeId).toBe(nodeId);
  });

  it("preserves a later selection when an existing-node upsert resolves", async () => {
    const updated = { ...mockDetail.nodes[0], title: "New title" };
    let finish!: (result: { node: NodeModel; working_rev: number }) => void;
    api.upsertNode.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    state().setSelectedNodeId(nodeId);
    const saving = state().upsertNode({ node_id: nodeId, kind: updated.kind, title: updated.title, content: updated.content });
    state().setSelectedNodeId("cl_1");
    finish({ node: updated, working_rev: 4 });
    await saving;
    expect(state().selectedNodeId).toBe("cl_1");
    expect(state().detail?.nodes[0].title).toBe("New title");
  });

  it("archives and restores a new node using the current revision", async () => {
    const created = { ...mockDetail.nodes[0], id: "new-node", title: "New" };
    const archived: NodeModel = { ...created, status: "archived" };
    api.upsertNode
      .mockResolvedValueOnce({ node: created, working_rev: 4 })
      .mockResolvedValueOnce({ node: archived, working_rev: 5 })
      .mockResolvedValueOnce({ node: created, working_rev: 6 });
    api.saveViewStates.mockResolvedValue({ saved: 1 });

    await state().createNodeAt({ x: 40, y: 80 }, { kind: created.kind, title: "New" });
    expect(state()).toMatchObject({ canUndo: true, canRedo: false });
    await state().undo();
    expect(api.upsertNode).toHaveBeenNthCalledWith(2, "c_demo", expect.objectContaining({
      expected_rev: 4, node_id: "new-node", status: "archived",
    }));
    expect(state().detail?.nodes.find((node) => node.id === created.id)?.status).toBe("archived");
    expect(state()).toMatchObject({ canUndo: false, canRedo: true, selectedNodeId: null });
    await state().redo();
    expect(api.upsertNode).toHaveBeenNthCalledWith(3, "c_demo", expect.objectContaining({
      expected_rev: 5, node_id: "new-node", status: "active",
    }));
    expect(state()).toMatchObject({ canUndo: true, canRedo: false, isApplyingHistory: false });
    expect(state().detail?.view_states.find((item) => item.node_id === created.id)?.x).toBe(40);
  });

  it("restores semantic snapshots for edits and invalidates redo on a new edit", async () => {
    const [original] = mockDetail.nodes;
    const edited: NodeModel = { ...original, title: "Updated", content: "Changed", progress: "verified" };
    api.upsertNode
      .mockResolvedValueOnce({ node: edited, working_rev: 4 })
      .mockResolvedValueOnce({ node: original, working_rev: 5 })
      .mockResolvedValueOnce({ node: edited, working_rev: 6 })
      .mockResolvedValueOnce({ node: original, working_rev: 7 })
      .mockResolvedValueOnce({ node: { ...original, title: "Another edit" }, working_rev: 8 });

    await state().upsertNode({ ...edited, node_id: nodeId });
    useWorkspaceStore.getState().setActivePage("files");
    useWorkspaceStore.getState().focusCanvasNode(nodeId, "c_demo");
    expect(state()).toMatchObject({ canUndo: true, nodeFocusRequest: { nodeId } });
    await state().undo();
    expect(state().detail?.nodes[0]).toEqual(original);
    useWorkspaceStore.getState().focusCanvasNode(nodeId, "c_demo");
    expect(state().canRedo).toBe(true);
    await state().redo();
    expect(api.upsertNode).toHaveBeenNthCalledWith(3, "c_demo", expect.objectContaining({
      expected_rev: 5, title: "Updated", progress: "verified",
    }));
    expect(state().detail?.nodes[0]).toEqual(edited);
    await state().undo();
    await state().upsertNode({ ...original, title: "Another edit", node_id: nodeId });
    expect(state()).toMatchObject({ canUndo: true, canRedo: false });
  });

  it("rebinds the ID across create, update and delete entries in both stacks", async () => {
    const created: EdgeModel = {
      id: "created", canvas_id: "c_demo", src_ref: "c_demo@HEAD:ev_1",
      dst_ref: "c_demo@HEAD:cl_1", relation: "supports", rationale: "Original", status: "active",
    };
    const edited: EdgeModel = { ...created, relation: "qualifies", rationale: "Updated", status: "proposed" };
    const archived = (edge: EdgeModel): EdgeModel => ({ ...edge, status: "archived" });
    const reattached = { ...edited, id: "recreated-on-undo" };
    const recreated = { ...created, id: "recreated-on-redo" };
    api.linkEdge
      .mockResolvedValueOnce({ edges: [created], working_rev: 4 })
      .mockResolvedValueOnce({ edges: [reattached], working_rev: 7 })
      .mockResolvedValueOnce({ edges: [recreated], working_rev: 10 });
    api.updateEdge
      .mockResolvedValueOnce({ edge: edited, working_rev: 5 })
      .mockResolvedValueOnce({ edge: { ...created, id: reattached.id }, working_rev: 8 })
      .mockResolvedValueOnce({ edge: { ...edited, id: recreated.id }, working_rev: 11 });
    api.deleteEdge
      .mockResolvedValueOnce({ edge: archived(edited), working_rev: 6 })
      .mockResolvedValueOnce({ edge: archived({ ...created, id: reattached.id }), working_rev: 9 })
      .mockResolvedValueOnce({ edge: archived({ ...edited, id: recreated.id }), working_rev: 12 });

    await state().linkEdge({ srcNodeId: nodeId, dstNodeId: "cl_1", relation: "supports", rationale: "Original" });
    await state().updateEdge(created.id, { relation: edited.relation, rationale: edited.rationale, status: edited.status });
    await state().deleteEdge(created.id);
    await state().undo();
    expect(api.linkEdge).toHaveBeenNthCalledWith(2, "c_demo", 6, expect.objectContaining({
      relation: "qualifies", rationale: "Updated", status: "proposed",
    }));
    await state().undo();
    expect(api.updateEdge).toHaveBeenNthCalledWith(2, "c_demo", reattached.id, {
      expected_rev: 7, relation: "supports", rationale: "Original", status: "active",
    });
    await state().undo();
    expect(api.deleteEdge).toHaveBeenNthCalledWith(2, "c_demo", reattached.id, 8);
    expect(state()).toMatchObject({ canUndo: false, canRedo: true });

    await state().redo();
    expect(api.linkEdge).toHaveBeenNthCalledWith(3, "c_demo", 9, expect.objectContaining({ status: "active" }));
    await state().redo();
    expect(api.updateEdge).toHaveBeenNthCalledWith(3, "c_demo", recreated.id, {
      expected_rev: 10, relation: "qualifies", rationale: "Updated", status: "proposed",
    });
    await state().redo();
    expect(api.deleteEdge).toHaveBeenNthCalledWith(3, "c_demo", recreated.id, 11);
    expect(state()).toMatchObject({ canUndo: true, canRedo: false });
  });

  it("replays coordinates and both pin flags and clears history on canvas selection", async () => {
    const original: ViewStateModel = {
      canvas_id: "c_demo", node_id: nodeId, x: 10, y: 20, pinned_by_user: false, pinned_to_context: true,
      width: null, height: null, collapsed: false, color: null,
    };
    useCanvasStore.setState({ detail: { ...mockDetail, view_states: [original] } });
    api.saveViewStates.mockResolvedValue({ saved: 1 });
    const moved = { node_id: nodeId, x: 100, y: 200, pinned_by_user: true, pinned_to_context: false };
    await state().saveViewStates([moved]);
    await state().undo();
    expect(state().detail?.view_states).toEqual([original]);
    expect(api.saveViewStates).toHaveBeenLastCalledWith("c_demo", [
      { node_id: nodeId, x: 10, y: 20, pinned_by_user: false, pinned_to_context: true,
        width: null, height: null, collapsed: false, color: null },
    ]);
    await state().redo();
    expect(state().detail?.view_states[0]).toMatchObject(moved);
    expect(state()).toMatchObject({ canUndo: true, canRedo: false });
    await state().selectCanvas(null);
    expect(state()).toMatchObject({ canUndo: false, canRedo: false, detail: null });
  });

  it("saves only unpinned and missing view states without creating an undo entry", async () => {
    const pinned: ViewStateModel = {
      canvas_id: "c_demo", node_id: "ev_1", x: 10, y: 20, pinned_by_user: true,
      pinned_to_context: false, width: null, height: null, collapsed: false, color: null,
    };
    const unpinned: ViewStateModel = {
      ...pinned, node_id: "cl_1", pinned_by_user: false, pinned_to_context: true,
      width: 300, height: 210, collapsed: true, color: "#334155",
    };
    useCanvasStore.setState({ detail: { ...mockDetail, view_states: [pinned, unpinned] } });
    api.saveViewStates.mockResolvedValue({ saved: 2 });
    const skipped = { node_id: pinned.node_id, x: 100, y: 200, pinned_by_user: false };
    const updated = { node_id: unpinned.node_id, x: 120, y: 220, pinned_by_user: false };
    const inserted = { node_id: "dec_1", x: 140, y: 240, pinned_by_user: false };
    const options = { onlyUnpinned: true, recordHistory: false };

    await state().saveViewStates([skipped, updated, inserted], options);
    expect(api.saveViewStates).toHaveBeenCalledExactlyOnceWith("c_demo", [
      { ...updated, width: 300, height: 210, collapsed: true, color: "#334155" },
      inserted,
    ]);
    expect(state().detail?.view_states).toEqual([
      pinned,
      { ...unpinned, ...updated },
      { ...inserted, canvas_id: "c_demo", pinned_to_context: false, width: null, height: null,
        collapsed: false, color: null },
    ]);
    expect(state().canUndo).toBe(false);

    await state().saveViewStates([skipped], options);
    expect(api.saveViewStates).toHaveBeenCalledTimes(1);
  });

  it("rechecks the pin after a queued manual move completes", async () => {
    api.saveViewStates.mockResolvedValue({ saved: 1 });
    const pinned = { node_id: "ev_1", x: 32, y: 48, pinned_by_user: true };
    const manualSave = state().saveViewStates([pinned]);
    const autoSave = state().saveViewStates(
      [{ ...pinned, x: 200, y: 300, pinned_by_user: false }],
      { onlyUnpinned: true, recordHistory: false },
    );

    await Promise.all([manualSave, autoSave]);
    expect(api.saveViewStates).toHaveBeenCalledExactlyOnceWith("c_demo", [pinned]);
    expect(state().detail?.view_states[0]).toMatchObject(pinned);
  });

  it("bounds history to 30 entries and leaves a failed replay available to retry", async () => {
    api.saveViewStates.mockResolvedValue({ saved: 1 });
    const place = (x: number) => [{ node_id: nodeId, x, y: 50, pinned_by_user: true }];
    await state().saveViewStates(place(0), { recordHistory: false });
    for (let i = 1; i <= 31; i += 1) await state().saveViewStates(place(i));
    expect(state().detail?.view_states[0].x).toBe(31);

    api.getCanvasDetail.mockRejectedValueOnce(new Error("offline"));
    api.saveViewStates.mockRejectedValueOnce(new Error("conflict"));
    await state().undo();
    expect(toast).toHaveBeenCalledWith("Undo failed · conflict", "error");
    expect(state()).toMatchObject({ canUndo: true, canRedo: false, isApplyingHistory: false });
    expect(state().detail?.view_states[0].x).toBe(31);

    for (let i = 0; i < 30; i += 1) await state().undo();
    expect(state().detail?.view_states[0].x).toBe(1);
    expect(state()).toMatchObject({ canUndo: false, canRedo: true });
  });
});
