import type { Node } from "@xyflow/react";
import { afterEach, expect, it, vi } from "vitest";

import type { MemCanvasApiClient } from "../../api/client";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import type { CanvasFlowNodeData } from "./CanvasNodeCard";
import { computeAutoLayout, estimateNodeDimensions } from "./layout";
import { panoramaFixture } from "./panoramaFixtures.testData";
import { projectPanorama, rootDimensions } from "./panoramaProjection";

afterEach(() => {
  useCanvasStore.setState(useCanvasStore.getInitialState(), true);
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
});

function expectNoOverlap(boxes: Array<{ x: number; y: number; width: number; height: number }>) {
  boxes.forEach((a, i) => {
    for (const b of boxes.slice(i + 1)) {
      expect(a.x + a.width <= b.x || b.x + b.width <= a.x ||
        a.y + a.height <= b.y || b.y + b.height <= a.y).toBe(true);
    }
  });
}

it.each([1, 5])("unfolds %i capsule(s) with isolated inner wires and bounded children", (count) => {
  const detail = panoramaFixture();
  const original = structuredClone(detail);
  const roots: Node<CanvasFlowNodeData>[] = detail.nodes.map((node) => ({
    id: node.id, type: "memNode", position: { x: 10, y: 20 },
    data: { node, locale: "zh", capsulePreview: detail.imported_capsule_previews![String(node.metadata.capsule_id)] },
  }));
  const ids = roots.slice(0, count).map((n) => n.id);
  const result = projectPanorama(roots, ids);
  expect(result.roots.filter((n) => n.type === "subsystemGroup").map((n) => n.id)).toEqual(ids);
  expect(result.roots.filter((n) => n.type === "memNode")).toHaveLength(5 - count);
  expectNoOverlap(result.roots.map((n) => ({ ...n.position, ...rootDimensions(n) })));
  expect(new Set(result.children.map((c) => c.id)).size).toBe(6 * count);
  expect(new Set(result.edges.map((e) => e.id)).size).toBe(2 * count);
  for (const group of result.roots.filter((n) => ids.includes(n.id))) {
    const tiles = result.children.filter((c) => c.parentId === group.id);
    expect(tiles).toHaveLength(6);
    for (const tile of tiles) {
      expect(tile).toMatchObject({ extent: "parent", draggable: false, selectable: false });
      expect(tile.position.x).toBeGreaterThan(0);
      expect(tile.position.y).toBeGreaterThan(48);
      expect(tile.position.x + tile.width!).toBeLessThan(group.width!);
      expect(tile.position.y + tile.height!).toBeLessThan(group.height!);
    }
    expectNoOverlap(tiles.map((n) => ({ ...n.position, width: n.width!, height: n.height! })));
    const local = new Set(tiles.map((c) => c.id));
    expect(result.edges.filter((edge) => local.has(edge.source) && local.has(edge.target))).toHaveLength(2);
  }
  expect(detail).toEqual(original);
  expect(roots.every((n) => n.position.x === 10 && n.type === "memNode")).toBe(true);
});

it("skips archived, proposed, empty and missing previews and resets projection on replay", async () => {
  const detail = panoramaFixture();
  detail.nodes[1].status = "archived";
  detail.nodes[2].status = "proposed";
  detail.imported_capsule_previews!.cap3.nodes = [];
  delete detail.imported_capsule_previews!.cap4;
  useCanvasStore.setState({ detail, activeCanvasId: "root" });
  const store = useCanvasStore.getState;
  store().unfoldAllCapsules();
  expect(store().unfoldedCapsuleNodeIds).toEqual(["n0"]);
  store().toggleUnfoldCapsuleNode("n0");
  expect(store().unfoldedCapsuleNodeIds).toEqual([]);
  store().toggleUnfoldCapsuleNode("n0");
  await store().enterSnapshotReplay(null);
  expect(store().unfoldedCapsuleNodeIds).toEqual([]);
});

it("opens the selected child in its own canvas and reveals filtered evidence", async () => {
  const detail = panoramaFixture();
  const target = { ...detail, canvas: { ...detail.canvas, id: "src-cap0" } };
  target.nodes = [{ ...detail.nodes[0], id: "5", canvas_id: "src-cap0", kind: "evidence" }];
  const api = {
    getCanvasDetail: vi.fn().mockResolvedValue(target), listCanvasEvents: vi.fn().mockResolvedValue([]),
    lintCanvas: vi.fn().mockResolvedValue(null), saveViewStates: vi.fn(),
  };
  useWorkspaceStore.setState({ client: api as unknown as MemCanvasApiClient, refreshRepoStatus: vi.fn() });
  useCanvasStore.setState({ detail, activeCanvasId: "root", cleanArchitectureMode: true });
  const store = useCanvasStore.getState;
  store().unfoldAllCapsules();
  await store().saveViewStates([{ node_id: "n0", x: 27, y: 18, pinned_by_user: false }]);
  expect(api.saveViewStates).not.toHaveBeenCalled();
  await store().drillIntoCanvas("src-cap0", "5");
  expect(store()).toMatchObject({
    activeCanvasId: "src-cap0", selectedNodeId: "5", nodeFocusRequest: { nodeId: "5" },
    cleanArchitectureMode: false, unfoldedCapsuleNodeIds: [],
  });
});

it("reserves the full preview and constraint height in layered auto-layout", async () => {
  const detail = panoramaFixture();
  const dims = Object.fromEntries(detail.nodes.map((node) => [node.id, estimateNodeDimensions(
    node, detail.imported_capsule_previews![String(node.metadata.capsule_id)], true,
  )]));
  expect(dims.n0.width).toBe(328);
  expect(dims.n0.height).toBeGreaterThan(300);
  const positions = await computeAutoLayout("root", detail.nodes, detail.edges, [], true, dims);
  expectNoOverlap(detail.nodes.map(({ id }) => ({ ...positions[id], ...dims[id] })));
});

it("leaves the projection when the last unfolded capsule is archived remotely", () => {
  const detail = panoramaFixture();
  useCanvasStore.setState({ detail, activeCanvasId: "root" });
  useCanvasStore.getState().toggleUnfoldCapsuleNode("n0");
  useCanvasStore.getState().handleServerEvent({
    seq: 1, event_type: "canvas.node_upserted", canvas_id: "root",
    payload: { node: { ...detail.nodes[0], status: "archived" }, working_rev: 4 },
  });
  expect(useCanvasStore.getState().unfoldedCapsuleNodeIds).toEqual([]);
});
