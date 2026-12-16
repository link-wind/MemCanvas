import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useCanvasStore } from "../../stores/useCanvasStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { PackCapsuleModal } from "./PackCapsuleModal";

describe("PackCapsuleModal", () => {
  afterEach(cleanup);
  beforeEach(() => {
    useWorkspaceStore.setState({ locale: "en" });
    useCanvasStore.setState({
      activeCanvasId: "c1",
      detail: {
        canvas: {
          id: "c1",
          title: "Retrieval Proposal",
          description: "",
          working_rev: 2,
          latest_version: 1,
          owner_scope: "human",
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
        },
        nodes: [
          {
            id: "ev_risk",
            canvas_id: "c1",
            kind: "evidence",
            title: "High Latency Refutation",
            content: "420ms at 100k",
            source_ref: null,
            status: "active",
            metadata: {},
          },
          {
            id: "cl_main",
            canvas_id: "c1",
            kind: "claim",
            title: "Use Hybrid RRF",
            content: "Default choice",
            source_ref: null,
            status: "active",
            metadata: {},
          },
        ],
        edges: [
          {
            id: "e1",
            canvas_id: "c1",
            src_ref: "c1:ev_risk",
            dst_ref: "c1:cl_main",
            relation: "contradicts",
            status: "active",
            rationale: "SLA risk",
          },
        ],
        imports: [],
        imported_capsules: {},
        view_states: [],
      },
    });
    useModalStore.setState({ packModalOpen: true });
  });

  it("shows node kind badges in both lists without exposing node IDs", () => {
    render(<PackCapsuleModal />);

    expect(screen.getAllByRole("checkbox", { name: /^Evidence\s*High Latency Refutation$/ })).toHaveLength(2);
    expect(screen.getAllByRole("checkbox", { name: /^Claim\s*Use Hybrid RRF$/ })).toHaveLength(2);
    expect(screen.queryByText("ev_risk", { exact: true })).not.toBeInTheDocument();
    expect(screen.queryByText("cl_main", { exact: true })).not.toBeInTheDocument();
  });

  it("shows live linter warning and clears it when clicking Add to Caveats", () => {
    render(<PackCapsuleModal />);

    expect(screen.getByText("UNREPORTED_CONTRADICTION")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Add to Caveats/i }));

    expect(screen.queryByText("UNREPORTED_CONTRADICTION")).not.toBeInTheDocument();
    expect(screen.getAllByText("Clean").length).toBeGreaterThan(0);
  });

  it("offers the recommended subcanvas and packs its suggested nodes", async () => {
    const compactSubcanvas = vi.fn().mockResolvedValue(true);
    useCanvasStore.setState({
      compactSubcanvas,
      lintResult: {
        canvas_id: "c1", active_node_count: 2, active_edge_count: 1, risk_edge_count: 1,
        grounded_evidence_count: 1, stale_artifact_node_ids: [], ready_to_pack: true,
        finding_count: 0, findings: [], node_ids: ["ev_risk", "cl_main"],
        compact_recommended: true,
        compaction_suggestions: [{
          suggested_title: "Retrieval", anchor_node_id: "cl_main",
          node_ids: ["ev_risk", "cl_main"], node_titles: ["High Latency Refutation", "Use Hybrid RRF"],
          internal_edge_count: 1, boundary_edge_count: 0, reason: "Related nodes",
        }],
      },
    });
    render(<PackCapsuleModal />);
    expect(screen.getByText("Move 2 related nodes into “Retrieval”.")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Pack into subcanvas" }));
    await waitFor(() => expect(useModalStore.getState().packModalOpen).toBe(false));
    expect(compactSubcanvas).toHaveBeenCalledWith({
      node_ids: ["ev_risk", "cl_main"], subcanvas_title: "Retrieval",
    });
  });
});
