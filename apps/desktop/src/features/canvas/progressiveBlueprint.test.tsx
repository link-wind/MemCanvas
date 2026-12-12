import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { CanvasSnapshotDetail, CanvasSnapshotSummary, EdgeModel, NodeModel } from "../../api/types";
import { CanvasTimelineBar } from "./CanvasTimelineBar";
import { computeAutoLayout, computeBlueprintZoneFrames, estimateNodeDimensions, getNodeZone } from "./layout";

function makeNode(
  id: string,
  kind: NodeModel["kind"],
  title: string,
  metadata: Record<string, unknown> = {}
): NodeModel {
  return {
    id,
    canvas_id: "c_bp",
    kind,
    title,
    content: "desc",
    source_ref: null,
    status: "active",
    progress: "building",
    attachments: [],
    metadata,
  };
}

describe("Progressive Blueprint Layout & Zone Frames", () => {
  it("arranges entry < core < external horizontally and crosscutting at the bottom without overlap", async () => {
    const nodes: NodeModel[] = [
      makeNode("n_entry", "module", "UI Entry", { zone: "entry" }),
      makeNode("n_core", "capsule", "Playback Core", { zone: "core", extension_point: "Adapter" }),
      makeNode("n_ext", "module", "Cloud Cache", { zone: "external" }),
      makeNode("n_cross", "decision", "Observability Spec", { zone: "crosscutting" }),
    ];
    const edges: EdgeModel[] = [
      {
        id: "e1",
        canvas_id: "c_bp",
        src_ref: "c_bp@HEAD:n_entry",
        dst_ref: "c_bp@HEAD:n_core",
        relation: "depends_on",
        status: "active",
        rationale: "",
      },
      {
        id: "e2",
        canvas_id: "c_bp",
        src_ref: "c_bp@HEAD:n_core",
        dst_ref: "c_bp@HEAD:n_ext",
        relation: "depends_on",
        status: "active",
        rationale: "",
      },
    ];

    const pos = await computeAutoLayout("c_bp", nodes, edges, [], true);
    expect(pos.n_entry.x).toBeLessThan(pos.n_core.x);
    expect(pos.n_core.x).toBeLessThan(pos.n_ext.x);
    const maxUpperBottom = Math.max(
      pos.n_entry.y + estimateNodeDimensions(nodes[0]).height,
      pos.n_core.y + estimateNodeDimensions(nodes[1]).height,
      pos.n_ext.y + estimateNodeDimensions(nodes[2]).height
    );
    expect(pos.n_cross.y).toBeGreaterThan(maxUpperBottom);

    const frames = computeBlueprintZoneFrames(
      nodes.map((n) => ({
        zone: getNodeZone(n),
        x: pos[n.id].x,
        y: pos[n.id].y,
        ...estimateNodeDimensions(n),
      }))
    );
    expect(frames.map((f) => f.zone)).toEqual(["entry", "core", "external", "crosscutting"]);
  });

  it("returns empty zone frames for unzoned scientific canvases", () => {
    const frames = computeBlueprintZoneFrames([
      { zone: null, x: 40, y: 40, width: 288, height: 162 },
    ]);
    expect(frames).toEqual([]);
  });
});

describe("CanvasTimelineBar", () => {
  const snapshots: CanvasSnapshotSummary[] = [
    {
      canvas_id: "c_bp",
      version: 1,
      parent_version: null,
      commit_msg: "M0 Skeleton",
      created_at: "2026-12-12T00:00:00Z",
      node_count: 2,
      edge_count: 1,
      diff: { added_node_ids: ["n1", "n2"], modified_node_ids: [], removed_node_ids: [] },
    },
    {
      canvas_id: "c_bp",
      version: 2,
      parent_version: 1,
      commit_msg: "M1 Loop",
      created_at: "2026-12-12T01:00:00Z",
      node_count: 3,
      edge_count: 2,
      diff: { added_node_ids: ["n3"], modified_node_ids: ["n1"], removed_node_ids: [] },
    },
  ];

  const replayDetail: CanvasSnapshotDetail = {
    canvas_id: "c_bp",
    version: 2,
    parent_version: 1,
    commit_msg: "M1 Loop",
    created_at: "2026-12-12T01:00:00Z",
    nodes: [],
    edges: [],
    diff: { added_node_ids: ["n3"], modified_node_ids: ["n1"], removed_node_ids: [] },
  };

  it("switches versions and shows All / Core toggle only when auxiliary nodes exist", () => {
    const onSelectVersion = vi.fn();
    const onToggleCleanMode = vi.fn();

    const { rerender } = render(
      <CanvasTimelineBar
        locale="zh"
        snapshots={snapshots}
        replaySnapshot={null}
        loadingReplay={false}
        cleanArchitectureMode={false}
        canFilterArchitecture={false}
        hasNodes={true}
        onSelectVersion={onSelectVersion}
        onCreateMilestone={vi.fn().mockResolvedValue(true)}
        onToggleCleanMode={onToggleCleanMode}
      />
    );

    // HEAD mode hides the Replay diff legend and hides view filter when no auxiliary nodes exist
    expect(screen.queryByText(/返回 HEAD/)).toBeNull();
    expect(screen.queryByRole("radiogroup", { name: "视图范围" })).toBeNull();

    rerender(
      <CanvasTimelineBar
        locale="zh"
        snapshots={snapshots}
        replaySnapshot={null}
        loadingReplay={false}
        cleanArchitectureMode={false}
        canFilterArchitecture={true}
        hasNodes={true}
        onSelectVersion={onSelectVersion}
        onCreateMilestone={vi.fn().mockResolvedValue(true)}
        onToggleCleanMode={onToggleCleanMode}
      />
    );

    fireEvent.click(screen.getByText("v1"));
    expect(onSelectVersion).toHaveBeenCalledWith(1);

    fireEvent.click(screen.getByRole("radio", { name: "仅架构" }));
    expect(onToggleCleanMode).toHaveBeenCalledTimes(1);
  });

  it("displays diff counts and returns to HEAD in Replay mode", () => {
    const onSelectVersion = vi.fn();

    render(
      <CanvasTimelineBar
        locale="zh"
        snapshots={snapshots}
        replaySnapshot={replayDetail}
        loadingReplay={false}
        cleanArchitectureMode={false}
        canFilterArchitecture={true}
        hasNodes={true}
        onSelectVersion={onSelectVersion}
        onCreateMilestone={vi.fn().mockResolvedValue(true)}
        onToggleCleanMode={vi.fn()}
      />
    );

    expect(screen.getByText(/新增 1/)).toBeTruthy();
    expect(screen.getByText(/改动 1/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "返回 HEAD" }));
    expect(onSelectVersion).toHaveBeenCalledWith(null);
  });
});
