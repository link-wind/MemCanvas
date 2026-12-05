import { describe, expect, it } from "vitest";

import type { CapsuleContract, EdgeModel, NodeModel } from "../../api/types";
import { computeContractLinterPreview } from "./linterPreview";

const sampleNodes: NodeModel[] = [
  {
    id: "ev_1",
    canvas_id: "c1",
    kind: "evidence",
    title: "Hybrid RRF gain",
    content: "+14% recall",
    source_ref: "doc#c1",
    status: "active",
    metadata: {},
  },
  {
    id: "ev_2",
    canvas_id: "c1",
    kind: "evidence",
    title: "100k latency spike",
    content: "420ms P95",
    source_ref: "doc#c2",
    status: "active",
    metadata: {},
  },
  {
    id: "cl_1",
    canvas_id: "c1",
    kind: "claim",
    title: "Adopt Hybrid RRF",
    content: "Use RRF by default",
    source_ref: null,
    status: "active",
    metadata: {},
  },
];

const sampleEdges: EdgeModel[] = [
  {
    id: "e1",
    canvas_id: "c1",
    src_ref: "c1:ev_2",
    dst_ref: "c1:cl_1",
    relation: "contradicts",
    status: "active",
    rationale: "Latency SLA violated at 100k",
  },
  {
    id: "e2",
    canvas_id: "c1",
    src_ref: "c1:ev_1",
    dst_ref: "c1:cl_1",
    relation: "qualifies",
    status: "active",
    rationale: "Only tested on <50k",
  },
];

describe("computeContractLinterPreview", () => {
  it("flags unreported contradiction and qualifier edges with system_caveat_refs", () => {
    const contract: CapsuleContract = {
      purpose: "Summarize retrieval architecture",
      key_claims: [{ statement: "Adopt Hybrid RRF", evidence_node_ids: ["cl_1"] }],
      caveats_and_assumptions: [],
      open_questions: [],
      exported_node_ids: ["cl_1"],
    };

    const res = computeContractLinterPreview("c1", sampleNodes, sampleEdges, contract);
    expect(res.warnings.map((w) => w.code)).toEqual([
      "UNREPORTED_CONTRADICTION",
      "UNREPORTED_QUALIFIER",
    ]);
    expect(res.systemCaveatRefs).toContain("c1:ev_2");
    expect(res.systemCaveatRefs).toContain("c1:ev_1");
  });

  it("clears warnings once caveats disclose the risk nodes", () => {
    const contract: CapsuleContract = {
      purpose: "Summarize retrieval architecture",
      key_claims: [{ statement: "Adopt Hybrid RRF", evidence_node_ids: ["cl_1"] }],
      caveats_and_assumptions: [
        { condition: "Latency spike >100k", source_node_ids: ["ev_2"] },
        { condition: "Tested <50k", source_node_ids: ["ev_1"] },
      ],
      open_questions: [],
      exported_node_ids: ["cl_1"],
    };

    const res = computeContractLinterPreview("c1", sampleNodes, sampleEdges, contract);
    expect(res.warnings).toHaveLength(0);
    expect(res.systemCaveatRefs).toHaveLength(0);
  });
});
