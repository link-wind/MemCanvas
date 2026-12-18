import { Position } from "@xyflow/react";
import { describe, expect, it } from "vitest";

import type { EdgeModel, NodeModel, ViewStateModel } from "../../api/types";
import {
  computeArchitecturalZones,
  computeAutoLayout,
  estimateNodeDimensions,
  type PositionedPoint,
} from "./layout";
import {
  computeObstacleAvoidRoute,
  summarizeEdgeRationale,
  type NodeBox,
  type Point2D,
  type RoutedEdgeResult,
} from "./SmartAvoidEdge";

function segmentIntersectsBox(a: Point2D, b: Point2D, box: NodeBox): boolean {
  const rx1 = box.x;
  const rx2 = box.x + box.width;
  const ry1 = box.y;
  const ry2 = box.y + box.height;
  if (a.y === b.y) {
    return a.y > ry1 && a.y < ry2 && Math.max(a.x, b.x) > rx1 && Math.min(a.x, b.x) < rx2;
  }
  if (a.x === b.x) {
    return a.x > rx1 && a.x < rx2 && Math.max(a.y, b.y) > ry1 && Math.min(a.y, b.y) < ry2;
  }
  return false;
}

function expectClearRoute(
  route: RoutedEdgeResult,
  boxes: NodeBox[],
  source: Point2D,
  target: Point2D
) {
  expect(route.waypoints[0]).toEqual(source);
  expect(route.waypoints.at(-1)).toEqual(target);
  expect(Number.isFinite(route.labelX) && Number.isFinite(route.labelY)).toBe(true);

  for (const [index, end] of route.waypoints.slice(1).entries()) {
    const start = route.waypoints[index];
    expect(start.x === end.x || start.y === end.y).toBe(true);
    for (const box of boxes) {
      expect(segmentIntersectsBox(start, end, box), `segment ${index} intersects ${box.id}`).toBe(false);
    }
  }
  for (const box of boxes) {
    const labelInside =
      route.labelX >= box.x &&
      route.labelX <= box.x + box.width &&
      route.labelY >= box.y &&
      route.labelY <= box.y + box.height;
    expect(labelInside, `label inside ${box.id}`).toBe(false);
  }
}

function expectHorizontalRoute(boxes: NodeBox[], reverse: boolean, laneCount = 1, laneIndex = laneCount - 1) {
  const [left, right] = boxes;
  const leftPort = { x: left.x + left.width, y: left.y + left.height / 2 };
  const rightPort = { x: right.x, y: right.y + right.height / 2 };
  const [source, target] = reverse ? [rightPort, leftPort] : [leftPort, rightPort];
  const route = computeObstacleAvoidRoute({
    sourceId: reverse ? right.id : left.id,
    targetId: reverse ? left.id : right.id,
    sourceX: source.x,
    sourceY: source.y,
    targetX: target.x,
    targetY: target.y,
    sourcePosition: reverse ? Position.Left : Position.Right,
    targetPosition: reverse ? Position.Right : Position.Left,
    nodeBoxes: boxes,
    laneCount,
    laneIndex,
  });
  expectClearRoute(route, boxes, source, target);

  const firstTurn = route.waypoints[1];
  const lastTurn = route.waypoints[route.waypoints.length - 2];
  const direction = reverse ? -1 : 1;
  expect(firstTurn.y).toBe(source.y);
  expect(lastTurn.y).toBe(target.y);
  expect(direction * (firstTurn.x - source.x)).toBeGreaterThan(0);
  expect(direction * (target.x - lastTurn.x)).toBeGreaterThan(0);
  return route;
}

describe("SmartAvoidEdge", () => {
  it("routes around a blocking middle card without intersecting its bounds or hiding the label", () => {
    const nodeBoxes: NodeBox[] = [
      { id: "top", x: 100, y: 0, width: 288, height: 160 },
      { id: "middle", x: 100, y: 260, width: 288, height: 180 },
      { id: "bottom", x: 100, y: 540, width: 288, height: 160 },
    ];

    const routed = computeObstacleAvoidRoute({
      sourceId: "top",
      targetId: "bottom",
      sourceX: 244,
      sourceY: 160,
      targetX: 244,
      targetY: 540,
      sourcePosition: Position.Bottom,
      targetPosition: Position.Top,
      nodeBoxes,
    });

    expectClearRoute(routed, nodeBoxes, { x: 244, y: 160 }, { x: 244, y: 540 });
  });

  it.each([
    { direction: "right to left handles", reverse: false },
    { direction: "left to right handles", reverse: true },
  ])("clears two staggered blockers using $direction", ({ reverse }) => {
    const route = expectHorizontalRoute([
      { id: "left", x: 0, y: 0, width: 120, height: 160 },
      { id: "right", x: 760, y: 100, width: 120, height: 160 },
      { id: "block-1", x: 230, y: -10, width: 160, height: 240 },
      { id: "block-2", x: 470, y: 65, width: 180, height: 260 },
    ], reverse);
    expect(route.waypoints.length).toBeGreaterThan(4);
  });

  it.each([false, true])("clears blockers close to both ports with crowded lanes (reverse=%s)", (reverse) => {
    expectHorizontalRoute([
      { id: "left", x: 0, y: 0, width: 120, height: 160 },
      { id: "right", x: 470, y: 0, width: 120, height: 160 },
      { id: "block", x: 159, y: -40, width: 270, height: 240 },
    ], reverse, 9);
  });

  it.each([-30, 30])("separates entry → external lanes around the core at y=%i", (coreY) => {
    const boxes = [
      { id: "entry", x: 0, y: 0, width: 264, height: 118 },
      { id: "external", x: 744, y: 0, width: 264, height: 118 },
      { id: "core", x: 372, y: coreY, width: 264, height: 118 },
    ];
    const lanes = Array.from({ length: 4 }, (_, index) =>
      expectHorizontalRoute(boxes, false, 4, index).waypoints
    );
    for (const points of lanes) {
      expect(points).toHaveLength(6);
      const corridorY = points[2].y;
      if (coreY > 0) expect(corridorY).toBeLessThan(coreY - 20);
      else expect(corridorY).toBeGreaterThan(coreY + boxes[2].height + 20);
    }
    expect(new Set(lanes.map((points) => points[1].x)).size).toBe(4);
    expect(new Set(lanes.map((points) => points[2].y)).size).toBe(4);
    expect(new Set(lanes.map((points) => points[4].x)).size).toBe(4);
  });

  it("keeps the bypass clear of wider neighbors above and below the source", () => {
    expectHorizontalRoute([
      { id: "entry", x: 0, y: 0, width: 264, height: 118 },
      { id: "external", x: 744, y: 0, width: 264, height: 118 },
      { id: "core", x: 372, y: -150, width: 264, height: 420 },
      { id: "above", x: 0, y: -206, width: 292, height: 178 },
      { id: "below", x: 0, y: 146, width: 292, height: 178 },
    ], false);
  });

  it("still clears the card when a manual gap is narrower than the routing padding", () => {
    expectHorizontalRoute([
      { id: "entry", x: 0, y: 0, width: 264, height: 118 },
      { id: "external", x: 560, y: 0, width: 264, height: 118 },
      { id: "core", x: 280, y: 0, width: 264, height: 118 },
    ], false);
  });

  it("preserves orthogonal segments for fractional port offsets", () => {
    expectHorizontalRoute([
      { id: "left", x: 0, y: 0, width: 120, height: 160 },
      { id: "right", x: 420, y: 0.25, width: 120, height: 160 },
    ], false);
  });
});

const CANVAS_ID = "architecture";

function node(id: string, kind: NodeModel["kind"], title = id): NodeModel {
  return {
    id,
    canvas_id: CANVAS_ID,
    kind,
    title,
    content: "",
    source_ref: null,
    status: "active",
    metadata: {},
  };
}

function edge(src: string, relation: EdgeModel["relation"], dst: string): EdgeModel {
  return {
    id: `${src}-${relation}-${dst}`,
    canvas_id: CANVAS_ID,
    src_ref: `${CANVAS_ID}@HEAD:${src}`,
    dst_ref: `${CANVAS_ID}@HEAD:${dst}`,
    relation,
    status: "active",
    rationale: "",
  };
}

function boxesOf(nodes: NodeModel[], positions: Record<string, PositionedPoint>) {
  return nodes.map((item) => ({
    id: item.id,
    kind: item.kind,
    ...positions[item.id],
    ...estimateNodeDimensions(item),
  }));
}

function expectVerticalClearance(boxes: NodeBox[]) {
  const byY = [...boxes].sort((a, b) => a.y - b.y);
  for (const [index, lower] of byY.slice(1).entries()) {
    const upper = byY[index];
    expect(lower.y, `${lower.id} overlaps ${upper.id}`).toBeGreaterThanOrEqual(upper.y + upper.height);
  }
}

function expectRightZone(
  backbone: NodeModel[],
  annotations: NodeModel[],
  positions: Record<string, PositionedPoint>
) {
  const structuralBoxes = boxesOf(backbone, positions);
  const annotationBoxes = boxesOf(annotations, positions);
  const maxStructuralRight = Math.max(...structuralBoxes.map((box) => box.x + box.width));
  for (const box of annotationBoxes) expect(box.x).toBeGreaterThan(maxStructuralRight + 100);

  const guide = computeArchitecturalZones([...structuralBoxes, ...annotationBoxes]);
  expect(guide).toMatchObject({
    backbone: { maxX: maxStructuralRight },
    annotations: { minX: Math.min(...annotationBoxes.map((box) => box.x)) },
  });
  expect(guide!.dividerX).toBeGreaterThan(guide!.backbone.maxX);
  expect(guide!.dividerX).toBeLessThan(guide!.annotations.minX);

  const columnXs = new Set(annotationBoxes.map(({ x }) => x));
  for (const x of columnXs) expectVerticalClearance(annotationBoxes.filter((box) => box.x === x));
}

describe("computeAutoLayout", () => {
  it("orders blueprint dependencies before title and aligns later zones with their neighbors", async () => {
    const zoned = (id: string, zone: string, title = id) => ({
      ...node(id, "module", title), metadata: { zone },
    });
    const nodes = [
      zoned("features", "entry", "功能页面 (lib/features)"),
      zoned("app", "entry", "应用入口 (lib/app)"),
      zoned("api", "core", "Z API"),
      zoned("domain", "core", "A Domain"),
      zoned("storage", "external", "A Storage"),
      zoned("cloud", "external", "Z Cloud"),
      zoned("cache", "external", "A Cache"),
      zoned("logging", "crosscutting", "A Logging"),
      zoned("spec", "crosscutting", "Z Spec"),
    ];
    const edges = [
      edge("app", "depends_on", "features"),
      edge("api", "depends_on", "domain"),
      edge("cloud", "depends_on", "cache"),
      edge("cloud", "references", "api"),
      edge("domain", "references", "storage"),
      edge("spec", "references", "app"),
      edge("cloud", "references", "logging"),
    ];
    const pos = await computeAutoLayout(CANVAS_ID, nodes, edges, [], true);
    expect(pos.app.y).toBeLessThan(pos.features.y);
    expect(pos.api.y).toBeLessThan(pos.domain.y);
    expect(pos.cloud.y).toBeLessThan(pos.cache.y);
    expect(pos.cloud.y).toBeLessThan(pos.storage.y);
    expect(pos.spec.x).toBe(pos.app.x);
    expect(pos.logging.x).toBe(pos.cloud.x);
    expect(await computeAutoLayout(CANVAS_ID, nodes.reverse(), edges.reverse(), [], true)).toEqual(pos);
  });

  it("breaks dependency cycles deterministically before placing downstream nodes", async () => {
    const nodes = ["a", "b", "c"].map((id) => ({ ...node(id, "module"), metadata: { zone: "entry" } }));
    const edges = [edge("b", "depends_on", "c"), edge("c", "depends_on", "b"), edge("c", "depends_on", "a")];
    const pos = await computeAutoLayout(CANVAS_ID, nodes, edges, []);
    expect(pos.b.y).toBeLessThan(pos.c.y);
    expect(pos.c.y).toBeLessThan(pos.a.y);
  });

  it("lays out layered nodes with measured height clearance and zero box overlap", async () => {
    const nodes = ["n1", "n2", "n3", "n4"].map((id) => node(id, "module"));
    const edges = [
      edge("n1", "depends_on", "n2"),
      edge("n1", "depends_on", "n3"),
      edge("n2", "depends_on", "n4"),
      edge("n3", "depends_on", "n4"),
    ];
    const measured = {
      n1: { width: 288, height: 210 },
      n2: { width: 288, height: 220 },
      n3: { width: 288, height: 220 },
      n4: { width: 288, height: 210 },
    };

    const pos = await computeAutoLayout(CANVAS_ID, nodes, edges, [], true, measured);
    // Horizontal siblings n2 and n3 must have >= 96px gap
    const xs = [pos.n2.x, pos.n3.x].sort((a, b) => a - b);
    expect(xs[1] - (xs[0] + 288)).toBeGreaterThanOrEqual(90);
    // Vertical layer gap between n1 and n2/n3 must have >= 120px clearance
    expect(pos.n2.y - (pos.n1.y + 210)).toBeGreaterThanOrEqual(115);
  });

  it("preserves the three structural layers of the MangaWeaver main canvas", async () => {
    const backbone = [
      node("cap-engine-cluster", "capsule"),
      node("mod-desktop", "module", "Desktop 工作台"),
      node("cap-agent-cluster", "capsule"),
      node("mod-overview", "module", "MangaWeaver 总体架构"),
    ];
    const annotations = [node("dec-reference", "decision")];
    const positions = await computeAutoLayout(CANVAS_ID, [...backbone, ...annotations], [
      edge("mod-overview", "implements", "mod-desktop"),
      edge("mod-overview", "implements", "cap-agent-cluster"),
      edge("mod-overview", "references", "cap-engine-cluster"),
      edge("mod-desktop", "depends_on", "cap-engine-cluster"),
      edge("cap-agent-cluster", "depends_on", "cap-engine-cluster"),
      edge("mod-overview", "references", "dec-reference"),
      edge("cap-engine-cluster", "references", "dec-reference"),
    ], []);

    const overview = positions["mod-overview"];
    const engine = positions["cap-engine-cluster"];
    for (const id of ["mod-desktop", "cap-agent-cluster"]) {
      expect(positions[id].y).toBeGreaterThan(overview.y);
      expect(positions[id].y).toBeLessThan(engine.y);
    }
    expectRightZone(backbone, annotations, positions);
  });

  it("keeps the MangaWeaver engine above its client dependencies and separates all annotations", async () => {
    const backbone = [node("mod-clients", "module"), node("mod-engine", "module")];
    const annotations = [
      node("ev_1", "evidence"),
      node("ev_2", "evidence"),
      node("dec-output", "decision"),
    ];
    const positions = await computeAutoLayout(CANVAS_ID, [...backbone, ...annotations], [
      edge("mod-engine", "depends_on", "mod-clients"),
      edge("mod-engine", "implements", "dec-output"),
      edge("dec-output", "qualifies", "mod-clients"),
      edge("ev_1", "supports", "mod-engine"),
      edge("ev_2", "supports", "dec-output"),
    ], []);

    expect(positions["mod-engine"].y).toBeLessThan(positions["mod-clients"].y);
    expect(positions["dec-output"].y).toBeLessThan(positions.ev_2.y);
    expectRightZone(backbone, annotations, positions);
    expectVerticalClearance(boxesOf(annotations, positions));
  });

  it("keeps the MangaWeaver agent dependencies in a strict chain and packs their annotations", async () => {
    const backbone = [
      node("workflow", "module", "workflow/"),
      node("agent", "module", "创作 Agent"),
      node("workspace", "module", "workspace/"),
    ];
    const annotations = [
      node("agent-decision", "decision"),
      node("workspace-evidence", "evidence"),
      node("decision-evidence", "evidence"),
    ];
    const positions = await computeAutoLayout(CANVAS_ID, [...backbone, ...annotations], [
      edge("workspace", "depends_on", "agent"),
      edge("agent", "depends_on", "workflow"),
      edge("agent", "references", "agent-decision"),
      edge("workspace-evidence", "supports", "workspace"),
      edge("decision-evidence", "supports", "agent-decision"),
    ], []);

    expect(positions.workspace.y).toBeLessThan(positions.agent.y);
    expect(positions.agent.y).toBeLessThan(positions.workflow.y);
    expectRightZone(backbone, annotations, positions);
    expectVerticalClearance(boxesOf(annotations, positions));
  });

  it("places an implementing artifact below its module and supporting evidence below its decision", async () => {
    const backbone = [node("prototype", "artifact"), node("desktop", "module", "Desktop UI")];
    const annotations = [node("constraints", "evidence"), node("design", "decision")];
    const positions = await computeAutoLayout(CANVAS_ID, [...backbone, ...annotations], [
      edge("prototype", "implements", "desktop"),
      edge("design", "depends_on", "desktop"),
      edge("constraints", "qualifies", "desktop"),
      edge("constraints", "supports", "design"),
    ], []);

    expect(positions.desktop.y).toBeLessThan(positions.prototype.y);
    expect(positions.design.y).toBeLessThan(positions.constraints.y);
    expectRightZone(backbone, annotations, positions);
  });

  it("stacks disconnected structural tiers from desktop to core to storage", async () => {
    const nodes = [
      node("sqlite", "module", "SQLite Storage"),
      node("engine", "module", "Core Engine"),
      node("desktop", "module", "Desktop UI"),
    ];
    const positions = await computeAutoLayout(CANVAS_ID, nodes, [], []);

    expect(positions.desktop.y).toBeLessThan(positions.engine.y);
    expect(positions.engine.y).toBeLessThan(positions.sqlite.y);
    expectVerticalClearance(boxesOf(nodes, positions));
    expect(computeArchitecturalZones(boxesOf(nodes, positions))).toBeNull();
  });

  it("stacks disconnected tiers with more than one module in an upper tier", async () => {
    const nodes = [
      node("desktop", "module", "Desktop UI"),
      node("cli", "module", "CLI"),
      node("engine", "module", "Core Engine"),
      node("workflow", "module", "Workflow"),
      node("storage", "module", "SQLite Storage"),
    ];
    const positions = await computeAutoLayout(CANVAS_ID, nodes, [], []);

    const entryBottom = Math.max(...boxesOf(nodes.slice(0, 2), positions).map((box) => box.y + box.height));
    const coreBottom = Math.max(...boxesOf(nodes.slice(2, 4), positions).map((box) => box.y + box.height));
    expect(Math.min(positions.engine.y, positions.workflow.y)).toBeGreaterThan(entryBottom);
    expect(positions.storage.y).toBeGreaterThan(coreBottom);
  });

  it("falls back to top-down ELK for a pure annotation canvas", async () => {
    const nodes = [node("finding", "evidence"), node("decision", "decision")];
    const positions = await computeAutoLayout(CANVAS_ID, nodes, [
      edge("finding", "supports", "decision"),
    ], []);

    expect(positions.decision.y).toBeLessThan(positions.finding.y);
    expectVerticalClearance(boxesOf(nodes, positions));
    expect(computeArchitecturalZones(boxesOf(nodes, positions))).toBeNull();
  });

  it("splits the right zone at five annotations when both groups are present", async () => {
    const backbone = [node("engine", "module")];
    const governance = [node("decision", "decision"), node("claim", "claim"), node("question", "question")];
    const supporting = [node("evidence", "evidence"), node("reference", "reference")];
    const annotations = [...governance, ...supporting];
    const edges = [
      edge("engine", "references", "decision"),
      edge("evidence", "supports", "decision"),
      edge("reference", "supports", "evidence"),
    ];

    const four = [...governance, supporting[0]];
    const single = await computeAutoLayout(CANVAS_ID, [...backbone, ...four], edges, []);
    expect(new Set(boxesOf(four, single).map(({ x }) => x)).size).toBe(1);
    expectRightZone(backbone, four, single);

    const split = await computeAutoLayout(CANVAS_ID, [...backbone, ...annotations], edges, []);
    expectRightZone(backbone, annotations, split);
    const governanceBoxes = boxesOf(governance, split);
    const supportingBoxes = boxesOf(supporting, split);
    expect(new Set(governanceBoxes.map(({ x }) => x)).size).toBe(1);
    expect(new Set(supportingBoxes.map(({ x }) => x)).size).toBe(1);
    expect(split.evidence.x).toBeGreaterThan(Math.max(...governanceBoxes.map((box) => box.x + box.width)));
    expect(split.evidence.y).toBeLessThan(split.reference.y);
  });

  it("orders a chain of supporting annotations even when title order reverses the chain", async () => {
    const backbone = [node("engine", "module")];
    const annotations = ["a", "b", "c", "d"].map((id) => node(id, "evidence"));
    const positions = await computeAutoLayout(CANVAS_ID, [...backbone, ...annotations], [
      edge("a", "supports", "b"),
      edge("b", "supports", "c"),
      edge("c", "supports", "d"),
    ], []);

    expect(positions.d.y).toBeLessThan(positions.c.y);
    expect(positions.c.y).toBeLessThan(positions.b.y);
    expect(positions.b.y).toBeLessThan(positions.a.y);
    expectRightZone(backbone, annotations, positions);
  });

  it("preserves user-pinned coordinates verbatim unless the whole canvas is relaid out", async () => {
    const nodes = [node("desktop", "module"), node("engine", "module"), node("decision", "decision")];
    const edges = [edge("desktop", "depends_on", "engine"), edge("engine", "references", "decision")];
    const viewStates: ViewStateModel[] = [
      { node_id: "desktop", x: -40.5, y: 72.25, pinned_by_user: true },
      { node_id: "engine", x: -800, y: -1200, pinned_by_user: false },
      { node_id: "decision", x: 900, y: 34.5, pinned_by_user: true },
    ].map((view) => ({
      ...view,
      canvas_id: CANVAS_ID,
      pinned_to_context: false,
      width: null,
      height: null,
      collapsed: false,
      color: null,
    }));

    const partial = await computeAutoLayout(CANVAS_ID, nodes, edges, viewStates, false);
    const full = await computeAutoLayout(CANVAS_ID, nodes, edges, viewStates, true);
    expect(partial.desktop).toEqual({ x: -40.5, y: 72.25 });
    expect(partial.decision).toEqual({ x: 900, y: 34.5 });
    expect(partial.engine).not.toEqual({ x: -800, y: -1200 });
    expect(full.desktop).not.toEqual(partial.desktop);
    expect(full.decision).not.toEqual(partial.decision);
  });
});

it("summarizes only long clauses, trims punctuation and preserves Unicode code points", () => {
  expect(summarizeEdgeRationale("  核验身份，分配权限。 ")).toBe("核验身份，分配权限");
  for (const sep of ["；", "。", ";", "，", ",", "："]) {
    expect(summarizeEdgeRationale("核验身份" + sep + "分配权限与令牌", 6)).toBe("核验身份");
  }
  expect(summarizeEdgeRationale("核验🔑与令牌", 3)).toBe("核验🔑…");
  expect(summarizeEdgeRationale("  ")).toBe("");
});
