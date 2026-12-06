import { describe, expect, it } from "vitest";

import type { CanvasModel, CapsuleModel, HierarchyEdgeItem } from "../api/types";
import { buildCanvasHierarchyTree, groupCapsulesBySource } from "./canvasHierarchy";

const mkCanvas = (id: string, title: string, latest_version = 0): CanvasModel => ({
  id,
  title,
  description: "",
  working_rev: 1,
  latest_version,
  owner_scope: "human",
  created_at: "2026-12-06T00:00:00Z",
  updated_at: "2026-12-06T00:00:00Z",
});

const mkCapsule = (id: string, source_canvas_id: string, source_version: number): CapsuleModel => ({
  id,
  source_canvas_id,
  source_version,
  contract: {
    purpose: "Sub-system",
    key_claims: [],
    caveats_and_assumptions: [],
    open_questions: [],
    exported_node_ids: [],
  },
  lint_warnings: [],
  system_caveat_refs: [],
  node_stats: { module: 2 },
  created_at: "2026-12-06T00:00:00Z",
});

describe("canvasHierarchy helpers", () => {
  it("builds a cycle-safe multi-level tree with multi-parent sub-canvases", () => {
    const canvases = [
      mkCanvas("root_a", "Root App"),
      mkCanvas("sub_engine", "Playback Engine", 2),
      mkCanvas("sub_codec", "Codec Pipeline", 1),
      mkCanvas("root_b", "Alt App"),
    ];
    const edges: HierarchyEdgeItem[] = [
      {
        container_canvas_id: "root_a",
        source_canvas_id: "sub_engine",
        capsule_id: "cap_e2",
        source_version: 2,
        target_node_id: "capnode_1",
      },
      {
        container_canvas_id: "sub_engine",
        source_canvas_id: "sub_codec",
        capsule_id: "cap_c1",
        source_version: 1,
        target_node_id: "capnode_2",
      },
      {
        container_canvas_id: "root_b",
        source_canvas_id: "sub_engine",
        capsule_id: "cap_e1",
        source_version: 1,
        target_node_id: "capnode_3",
      },
    ];

    const rows = buildCanvasHierarchyTree(canvases, edges);
    expect(rows.map((r) => [r.canvas.id, r.depth, r.importedVersion])).toEqual([
      ["root_a", 0, null],
      ["sub_engine", 1, 2],
      ["sub_codec", 2, 1],
      ["root_b", 0, null],
      ["sub_engine", 1, 1],
      ["sub_codec", 2, 1],
    ]);
  });

  it("groups multi-version capsules per source canvas newest-first", () => {
    const grouped = groupCapsulesBySource([
      mkCapsule("cap_1", "sub_a", 1),
      mkCapsule("cap_2", "sub_b", 1),
      mkCapsule("cap_3", "sub_a", 3),
      mkCapsule("cap_4", "sub_a", 2),
    ]);
    expect(grouped).toHaveLength(2);
    expect(grouped[0].latest.id).toBe("cap_3");
    expect(grouped[0].versions.map((v) => v.source_version)).toEqual([3, 2, 1]);
  });
});
