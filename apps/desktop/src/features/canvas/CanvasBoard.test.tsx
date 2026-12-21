import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { Edge, Node, OnNodesChange } from "@xyflow/react";
import type { CanvasDetailResponse, EdgeRelation, NodeZone } from "../../api/types";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { CanvasBoard } from "./CanvasBoard";
import { computeAutoLayout, type PositionedPoint } from "./layout";
import { panoramaFixture } from "./panoramaFixtures.testData";

const captureNodes = vi.hoisted(() => vi.fn<(nodes: Node[]) => void>());
const captureChanges = vi.hoisted(() => vi.fn<(onChange: OnNodesChange) => void>());
const captureEdges = vi.hoisted(() => vi.fn<(edges: Edge[]) => void>());
vi.mock("@xyflow/react", async (importOriginal) => ({
  ...await importOriginal<typeof import("@xyflow/react")>(),
  ReactFlow: ({ nodes, edges, onNodesChange }: {
    nodes: Node[]; edges: Edge[]; onNodesChange: OnNodesChange;
  }) => {
    captureChanges(onNodesChange);
    captureNodes(nodes);
    captureEdges(edges);
    return null;
  },
}));
vi.mock("./layout", async (importOriginal) => ({
  ...await importOriginal<typeof import("./layout")>(),
  computeAutoLayout: vi.fn(),
}));

afterEach(() => {
  cleanup();
  useCanvasStore.setState(useCanvasStore.getInitialState(), true);
  vi.resetAllMocks();
});

it("retries a cancelled topology layout even when all nodes already have view states", async () => {
  const detail: CanvasDetailResponse = {
    canvas: {
      id: "architecture", title: "Architecture", description: "", working_rev: 3,
      latest_version: 0, owner_scope: "human", created_at: "", updated_at: "",
    },
    nodes: [{
      id: "engine", canvas_id: "architecture", kind: "module", title: "Engine",
      content: "", source_ref: null, status: "active", metadata: {},
    }],
    edges: [],
    imports: [],
    imported_capsules: {},
    view_states: [{
      canvas_id: "architecture", node_id: "engine", x: 10, y: 20, pinned_by_user: false,
      pinned_to_context: false, width: null, height: null, collapsed: false, color: null,
    }],
  };
  const saveViewStates = vi.fn().mockResolvedValue(undefined);
  useCanvasStore.setState({ detail, activeCanvasId: detail.canvas.id, saveViewStates });
  let finishCancelledLayout!: (positions: Record<string, PositionedPoint>) => void;
  const cancelledLayout = new Promise<Record<string, PositionedPoint>>((resolve) => {
    finishCancelledLayout = resolve;
  });
  const layout = vi.mocked(computeAutoLayout);
  layout.mockReturnValueOnce(cancelledLayout).mockResolvedValue({ engine: { x: 80, y: 160 } });

  render(<CanvasBoard />);
  expect(layout).toHaveBeenCalledTimes(1);
  act(() => useCanvasStore.setState({ selectedNodeId: "engine" }));
  await waitFor(() => {
    expect(saveViewStates).toHaveBeenCalledExactlyOnceWith(
      [{ node_id: "engine", x: 80, y: 160, pinned_by_user: false }],
      { recordHistory: false, onlyUnpinned: true },
    );
  });
  await act(async () => finishCancelledLayout({ engine: { x: 300, y: 400 } }));
  expect(saveViewStates).toHaveBeenCalledTimes(1);
});

function renderGraph(
  cards: [string, NodeZone, number, number][],
  links: [string, string, EdgeRelation?][]
) {
  const detail: CanvasDetailResponse = {
    canvas: {
      id: "architecture", title: "Architecture", description: "", working_rev: 3,
      latest_version: 0, owner_scope: "human", created_at: "", updated_at: "",
    },
    nodes: cards.map(([id, zone]) => ({
      id, canvas_id: "architecture", kind: "module", title: id,
      content: "", source_ref: null, status: "active", metadata: { zone },
    })),
    edges: links.map(([src, dst, relation = "depends_on"]) => ({
      id: src + "-" + dst, canvas_id: "architecture", relation,
      src_ref: "architecture@HEAD:" + src, dst_ref: "architecture@HEAD:" + dst,
      status: "active", rationale: "",
    })),
    imports: [],
    imported_capsules: {},
    view_states: cards.map(([node_id, , x, y]) => ({
      canvas_id: "architecture", node_id, x, y, pinned_by_user: true,
      pinned_to_context: false, width: null, height: null, collapsed: false, color: null,
    })),
  };
  useCanvasStore.setState({ detail, activeCanvasId: detail.canvas.id });
  render(<CanvasBoard />);
  return (id: string) => captureEdges.mock.lastCall![0].find((edge) => edge.id === id)!;
}

it("uses Bézier only for clear, adjacent, single-lane horizontal links", () => {
  const edge = renderGraph([
    ["entry", "entry", 0, 0], ["external", "external", 744, 0],
    ["left", "entry", 0, 250], ["middle", "core", 372, 250], ["right", "core", 744, 250],
    ["app", "entry", 0, 500], ["domain", "core", 372, 500], ["service", "core", 372, 750],
    ["cloud", "external", 744, 500],
  ], [
    ["external", "entry"], ["left", "right"], ["app", "domain"], ["app", "service"], ["domain", "cloud"],
  ]);
  expect(edge("external-entry")).toMatchObject({ sourceHandle: "left-src", data: { curveMode: "ortho" } });
  expect(edge("left-right").data).toMatchObject({ laneCount: 1, curveMode: "ortho" });
  expect(edge("app-domain").data).toMatchObject({ laneCount: 2, curveMode: "ortho" });
  expect(edge("app-service").data).toMatchObject({ laneCount: 2, curveMode: "ortho" });
  expect(edge("domain-cloud").data?.curveMode).toBe("bezier");
});

it("emphasizes both directions of a selection, with impact tracing taking precedence", () => {
  const edge = renderGraph([
    ["app", "entry", 0, 0], ["core", "core", 372, 0],
    ["cloud", "external", 744, 0], ["db", "external", 744, 250],
  ], [["app", "core"], ["core", "cloud"], ["cloud", "db"]]);
  expect(edge("cloud-db").style?.opacity).toBe(0.9);
  act(() => useCanvasStore.setState({ selectedNodeId: "core" }));
  for (const id of ["app-core", "core-cloud"]) {
    expect(edge(id)).toMatchObject({ data: { dimmed: false }, style: { opacity: 1, strokeWidth: 2 } });
  }
  expect(edge("cloud-db")).toMatchObject({ data: { dimmed: true }, style: { opacity: 0.16 } });

  act(() => useCanvasStore.setState({ impactResult: {
    source_canvas_id: "architecture", source_node_id: "cloud", affected_node_ids: ["db"],
    affected_edge_ids: ["cloud-db"], affected_canvas_ids: [], total_nodes: 4, dormant_ratio: 0,
  } }));
  expect(edge("cloud-db")).toMatchObject({ data: { dimmed: false }, style: { opacity: 0.9 } });
  expect(edge("app-core")).toMatchObject({ data: { dimmed: true }, style: { opacity: 0.2 } });
});

it("softens only secondary relations at twelve unfocused bundles", () => {
  const relations: EdgeRelation[] = [
    "implements", "references", "cites", "depends_on", "contradicts", "qualifies",
    "supersedes", "supports", "depends_on", "depends_on", "depends_on", "depends_on",
  ];
  const edge = renderGraph(
    [["app", "entry", 0, 0], ...relations.map((_, i): [string, NodeZone, number, number] =>
      [String(i), "core", 372, i * 200])],
    relations.map((relation, i) => ["app", String(i), relation])
  );
  relations.forEach((_, i) => {
    expect(edge("app-" + i).style?.opacity).toBe(i < 3 ? 0.55 : 0.88);
  });
});

it("reveals business phrases for incident wires without replacing caveats or merged labels", () => {
  const edge = renderGraph([
    ["a", "entry", 0, 0], ["b", "core", 500, 0], ["c", "external", 1000, 0],
    ["d", "external", 1000, 300],
  ], [["a", "b"], ["b", "c"], ["a", "d", "qualifies"], ["a", "c"], ["a", "c", "references"]]);
  const detail = useCanvasStore.getState().detail!;
  act(() => useCanvasStore.setState({ detail: { ...detail, edges: detail.edges.map((e) =>
    ({ ...e, rationale: "核验客户身份；签发令牌并同步授权结果到下游服务。" })) } }));
  expect(edge("a-b").data).toMatchObject({ showLabel: false, labelText: "依赖 · 核验客户身份" });
  expect(edge("a-d").data).toMatchObject({ showLabel: true, labelText: "约束" });
  expect(edge("a-c").data).toMatchObject({ showLabel: true, labelText: "依赖 · 参照" });
  act(() => useCanvasStore.setState({ selectedNodeId: "b" }));
  expect(edge("a-b").data?.showLabel).toBe(true);
  expect(edge("b-c").data?.showLabel).toBe(true);
  act(() => useCanvasStore.setState({ selectedNodeId: "a" }));
  expect(edge("b-c").data?.showLabel).toBe(false);
});

it("keeps the outer edge anchored, restores layered coordinates and never saves projection", () => {
  const detail = panoramaFixture();
  const saveViewStates = vi.fn();
  useCanvasStore.setState({ activeCanvasId: "root", detail, saveViewStates });
  render(<CanvasBoard />);
  const roots = () => captureNodes.mock.lastCall![0].filter((n) => !n.parentId);
  const positions = roots().map((n) => n.position);
  act(() => useCanvasStore.getState().toggleUnfoldCapsuleNode("n1"));
  expect(roots().filter((n) => n.type === "subsystemGroup")).toHaveLength(1);
  fireEvent.click(screen.getByRole("radio", { name: "全局全景" }));
  expect(roots().filter((n) => n.type === "subsystemGroup")).toHaveLength(5);
  expect(captureEdges.mock.lastCall![0]).toHaveLength(11);
  expect(captureEdges.mock.lastCall![0][0]).toMatchObject({ source: "n0", target: "n1", type: "smartAvoid" });
  fireEvent.click(screen.getByText("收起全部"));
  expect(roots().map((n) => n.position)).toEqual(positions);
  expect(captureEdges.mock.lastCall![0]).toHaveLength(1);
  expect(saveViewStates).not.toHaveBeenCalled();
  expect(computeAutoLayout).not.toHaveBeenCalled();
});

it("keeps measured dimensions when an unchanged card is rebuilt after a view-state save", () => {
  renderGraph([["app", "entry", 0, 0]], []);
  const dimensions = { width: 280, height: 94 };
  act(() => captureChanges.mock.lastCall![0]([{ type: "dimensions", id: "app", dimensions }]));
  const detail = useCanvasStore.getState().detail!;
  act(() => useCanvasStore.setState({
    detail: { ...detail, view_states: detail.view_states.map(v => ({ ...v, x: 300 })) },
  }));
  expect(captureNodes.mock.lastCall![0][0]).toMatchObject({
    position: { x: 300, y: 0 }, measured: dimensions,
  });
});
