import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { useCanvasStore } from "../../stores/useCanvasStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { PackCapsuleModal } from "./PackCapsuleModal";

describe("PackCapsuleModal", () => {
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

  it("shows live linter warning and clears it when clicking Add to Caveats", () => {
    render(<PackCapsuleModal />);

    expect(screen.getByText("UNREPORTED_CONTRADICTION")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Add to Caveats/i }));

    expect(screen.queryByText("UNREPORTED_CONTRADICTION")).not.toBeInTheDocument();
    expect(screen.getAllByText("Clean").length).toBeGreaterThan(0);
  });
});
