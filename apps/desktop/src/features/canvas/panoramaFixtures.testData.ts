import type { CanvasDetailResponse, CapsulePreviewData, NodeKind, NodeZone } from "../../api/types";

export function previewFixture(id: string): CapsulePreviewData {
  const kinds: NodeKind[] = ["reference", "decision", "module", "artifact", "capsule", "evidence"];
  return {
    capsule_id: id, source_canvas_id: "src-" + id, source_version: 7,
    node_count: kinds.length, edge_count: 2,
    nodes: kinds.map((kind, index) => ({
      id: String(index), title: "Child " + kind, kind, content: "Summary " + kind,
      primary_code_ref: index === 2 ? "src/router.ts" : null, attachment_count: 0,
      progress: null, zone: null, extension_point: null, exported: kind === "evidence",
    })),
    edges: [
      { id: "call", src_id: "2", dst_id: "3", relation: "depends_on", rationale: "请求授权" },
      { id: "source", src_id: "0", dst_id: "5", relation: "references", rationale: "" },
    ],
  };
}

export function panoramaFixture(): CanvasDetailResponse {
  const zones: NodeZone[] = ["entry", "core", "core", "external", "crosscutting"];
  const nodes = zones.map((zone, index) => ({
    id: "n" + index, canvas_id: "root", kind: "capsule" as const, status: "active" as const,
    title: "Capsule " + index, content: "", source_ref: null, metadata: { capsule_id: "cap" + index, zone },
  }));
  return {
    canvas: {
      id: "root", title: "Root", description: "", working_rev: 3, latest_version: 0,
      owner_scope: "human", created_at: "", updated_at: "",
    },
    nodes,
    edges: [{
      id: "global", canvas_id: "root", src_ref: "root:n0", dst_ref: "root:n1",
      status: "active", relation: "depends_on", rationale: "验证身份",
    }],
    imports: [],
    imported_capsules: {
      cap0: {
        id: "cap0", source_canvas_id: "src-cap0", source_version: 7, created_at: "",
        contract: {
          purpose: "Route", key_claims: [], caveats_and_assumptions: [], open_questions: [],
          exported_node_ids: [], constraints: [
            { statement: "Optional", severity: "soft" }, { statement: "No writes" },
            { key: "limit", value: "10" }, { statement: "Overflow" },
          ],
        },
        node_stats: {}, lint_warnings: [], system_caveat_refs: [],
      },
    },
    imported_capsule_previews: Object.fromEntries(nodes.map(({ metadata: { capsule_id } }) =>
      [capsule_id, previewFixture(capsule_id)]
    )),
    view_states: nodes.map(({ id }, i) => ({
      canvas_id: "root", node_id: id, x: i * 500, y: 20, pinned_by_user: true,
      pinned_to_context: false, width: null, height: null, collapsed: false, color: null,
    })),
  };
}
