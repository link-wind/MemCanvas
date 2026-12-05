import { beforeEach, describe, expect, it } from "vitest";

import type { CanvasDetailResponse } from "../api/types";
import { computeLocalImpact, useCanvasStore } from "./useCanvasStore";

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
