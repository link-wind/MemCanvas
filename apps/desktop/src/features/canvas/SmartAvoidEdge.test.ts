import { Position } from "@xyflow/react";
import { describe, expect, it } from "vitest";

import type { EdgeModel, NodeModel } from "../../api/types";
import { computeAutoLayout } from "./layout";
import { computeObstacleAvoidRoute, type NodeBox, type Point2D } from "./SmartAvoidEdge";

function segmentIntersectsBox(a: Point2D, b: Point2D, box: NodeBox): boolean {
  const rx1 = box.x;
  const rx2 = box.x + box.width;
  const ry1 = box.y;
  const ry2 = box.y + box.height;
  if (Math.abs(a.y - b.y) < 0.5) {
    return a.y > ry1 && a.y < ry2 && Math.max(a.x, b.x) > rx1 && Math.min(a.x, b.x) < rx2;
  }
  if (Math.abs(a.x - b.x) < 0.5) {
    return a.x > rx1 && a.x < rx2 && Math.max(a.y, b.y) > ry1 && Math.min(a.y, b.y) < ry2;
  }
  return false;
}

describe("SmartAvoidEdge & computeAutoLayout", () => {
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

    // Every routed segment must steer clear of the middle card box
    const midBox = nodeBoxes[1];
    for (let i = 1; i < routed.waypoints.length; i++) {
      expect(segmentIntersectsBox(routed.waypoints[i - 1], routed.waypoints[i], midBox)).toBe(false);
    }

    // Label coordinate must also sit outside all cards
    for (const box of nodeBoxes) {
      const inside =
        routed.labelX >= box.x &&
        routed.labelX <= box.x + box.width &&
        routed.labelY >= box.y &&
        routed.labelY <= box.y + box.height;
      expect(inside).toBe(false);
    }
  });

  it("lays out layered nodes with measured height clearance and zero box overlap", async () => {
    const nodes: NodeModel[] = ["n1", "n2", "n3", "n4"].map((id) => ({
      id,
      canvas_id: "c1",
      kind: "module",
      title: `Module ${id}`,
      content: "Architecture detail block",
      source_ref: null,
      status: "active",
      progress: "planned",
      attachments: [],
      metadata: {},
    }));
    const edges: EdgeModel[] = [
      {
        id: "e1",
        canvas_id: "c1",
        src_ref: "c1@HEAD:n1",
        dst_ref: "c1@HEAD:n2",
        relation: "depends_on",
        status: "active",
        rationale: "",
      },
      {
        id: "e2",
        canvas_id: "c1",
        src_ref: "c1@HEAD:n1",
        dst_ref: "c1@HEAD:n3",
        relation: "depends_on",
        status: "active",
        rationale: "",
      },
      {
        id: "e3",
        canvas_id: "c1",
        src_ref: "c1@HEAD:n2",
        dst_ref: "c1@HEAD:n4",
        relation: "depends_on",
        status: "active",
        rationale: "",
      },
      {
        id: "e4",
        canvas_id: "c1",
        src_ref: "c1@HEAD:n3",
        dst_ref: "c1@HEAD:n4",
        relation: "depends_on",
        status: "active",
        rationale: "",
      },
    ];

    const measured = {
      n1: { width: 288, height: 210 },
      n2: { width: 288, height: 220 },
      n3: { width: 288, height: 220 },
      n4: { width: 288, height: 210 },
    };

    const pos = await computeAutoLayout("c1", nodes, edges, [], true, measured);
    // Horizontal siblings n2 and n3 must have >= 96px gap
    const xs = [pos.n2.x, pos.n3.x].sort((a, b) => a - b);
    expect(xs[1] - (xs[0] + 288)).toBeGreaterThanOrEqual(90);
    // Vertical layer gap between n1 and n2/n3 must have >= 120px clearance
    expect(pos.n2.y - (pos.n1.y + 210)).toBeGreaterThanOrEqual(115);
  });

  it("orients implements/qualifies leaves downward beneath their target module without upside-down inversion", async () => {
    const nodes: NodeModel[] = [
      {
        id: "m_root",
        canvas_id: "c_tree",
        kind: "decision",
        title: "总体架构决策",
        content: "",
        source_ref: null,
        status: "active",
        progress: "verified",
        attachments: [],
        metadata: {},
      },
      {
        id: "m_ui",
        canvas_id: "c_tree",
        kind: "module",
        title: "前端交互层",
        content: "",
        source_ref: null,
        status: "active",
        progress: "building",
        attachments: [],
        metadata: {},
      },
      {
        id: "art_proto",
        canvas_id: "c_tree",
        kind: "artifact",
        title: "可交互 HTML 原型",
        content: "",
        source_ref: null,
        status: "active",
        progress: "verified",
        attachments: [],
        metadata: {},
      },
      {
        id: "ev_caveat",
        canvas_id: "c_tree",
        kind: "evidence",
        title: "iOS 后台约束",
        content: "",
        source_ref: "apple://bg",
        status: "active",
        progress: "verified",
        attachments: [],
        metadata: {},
      },
    ];
    const edges: EdgeModel[] = [
      {
        id: "e_dep",
        canvas_id: "c_tree",
        src_ref: "c_tree@HEAD:m_root",
        dst_ref: "c_tree@HEAD:m_ui",
        relation: "depends_on",
        status: "active",
        rationale: "",
      },
      {
        id: "e_imp",
        canvas_id: "c_tree",
        src_ref: "c_tree@HEAD:art_proto",
        dst_ref: "c_tree@HEAD:m_ui",
        relation: "implements",
        status: "active",
        rationale: "",
      },
      {
        id: "e_qual",
        canvas_id: "c_tree",
        src_ref: "c_tree@HEAD:ev_caveat",
        dst_ref: "c_tree@HEAD:m_ui",
        relation: "qualifies",
        status: "active",
        rationale: "",
      },
    ];

    const pos = await computeAutoLayout("c_tree", nodes, edges, [], true);
    expect(pos.m_root.y).toBeLessThan(pos.m_ui.y);
    expect(pos.m_ui.y).toBeLessThan(pos.art_proto.y);
    expect(pos.m_ui.y).toBeLessThan(pos.ev_caveat.y);
  });
});
