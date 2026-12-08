import { describe, expect, it } from "vitest";

import type { EdgeModel } from "../../api/types";
import { bundleCanvasEdges } from "./edgeBundling";

function mkEdge(
  id: string,
  src: string,
  dst: string,
  relation: EdgeModel["relation"],
  status: EdgeModel["status"] = "active"
): EdgeModel {
  return {
    id,
    canvas_id: "c_main",
    src_ref: `c_main@HEAD:${src}`,
    dst_ref: `c_main@HEAD:${dst}`,
    relation,
    status,
    rationale: "",
  };
}

describe("bundleCanvasEdges", () => {
  it("merges multiple same-direction relations between the same node pair into one prioritized wire", () => {
    const validIds = new Set(["mod-overview", "dec-reference", "mod-desktop"]);
    const edges: EdgeModel[] = [
      mkEdge("e_ref", "mod-overview", "dec-reference", "references"),
      mkEdge("e_sup", "mod-overview", "dec-reference", "supersedes"),
      mkEdge("e_supp", "mod-overview", "dec-reference", "supports"),
      mkEdge("e_dup", "mod-overview", "dec-reference", "supports"),
      mkEdge("e_dep", "mod-overview", "mod-desktop", "depends_on"),
      mkEdge("e_arch", "mod-overview", "dec-reference", "contradicts", "archived"),
    ];

    const bundled = bundleCanvasEdges("c_main", edges, validIds);
    expect(bundled).toHaveLength(2);

    const overviewToDec = bundled.find((b) => b.target === "dec-reference")!;
    expect(overviewToDec.source).toBe("mod-overview");
    expect(overviewToDec.bidirectional).toBe(false);
    expect(overviewToDec.primary.id).toBe("e_supp");
    expect(overviewToDec.items.map((item) => item.edge.relation)).toEqual([
      "supports",
      "supersedes",
      "references",
    ]);
  });

  it("merges opposing edges between the same two nodes into one bidirectional wire", () => {
    const validIds = new Set(["mod-engine", "dec-output"]);
    const edges: EdgeModel[] = [
      mkEdge("e_imp", "mod-engine", "dec-output", "implements"),
      mkEdge("e_qual", "dec-output", "mod-engine", "qualifies"),
    ];

    const bundled = bundleCanvasEdges("c_main", edges, validIds);
    expect(bundled).toHaveLength(1);

    const pair = bundled[0];
    expect(pair.bidirectional).toBe(true);
    // Higher-priority constraint `qualifies` leads the merged wire
    expect(pair.primary.id).toBe("e_qual");
    expect(pair.source).toBe("dec-output");
    expect(pair.target).toBe("mod-engine");
    expect(pair.items.map((i) => ({ rel: i.edge.relation, dir: i.direction }))).toEqual([
      { rel: "qualifies", dir: "forward" },
      { rel: "implements", dir: "reverse" },
    ]);
  });
});
