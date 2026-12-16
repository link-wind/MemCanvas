import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Position, ReactFlowProvider } from "@xyflow/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { NodeModel, PendingApprovalItem } from "../../api/types";
import {
  AnimatedNumber,
  applyThemeToDocument,
  computeTwoStateToggleNext,
  runCanvasViewTransition,
  THEME_STORAGE_KEY,
} from "../../components/ui";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { ApprovalReviewCard } from "../inspector/ApprovalReviewCard";
import { deriveApprovalGhostPreview } from "./approvalPreview";
import { CanvasNodeCard, type CanvasFlowNodeData } from "./CanvasNodeCard";
import { CanvasEdgeRoutingContext, SmartAvoidEdge } from "./SmartAvoidEdge";

vi.mock("@xyflow/react", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@xyflow/react")>();
  return {
    ...actual,
    NodeToolbar: ({ isVisible, children }: { isVisible?: boolean; children?: ReactNode }) =>
      isVisible ? <div data-testid="mock-node-toolbar">{children}</div> : null,
  };
});

afterEach(() => {
  cleanup();
  delete document.documentElement.dataset.theme;
  delete document.documentElement.dataset.themeTransition;
  delete document.documentElement.dataset.canvasTransition;
  try {
    window.localStorage.removeItem(THEME_STORAGE_KEY);
  } catch {
    // ignore
  }
  useCanvasStore.setState(useCanvasStore.getInitialState(), true);
  useInspectorStore.setState(useInspectorStore.getInitialState(), true);
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
});

const EXISTING_NODES: NodeModel[] = [
  {
    id: "n_gateway",
    canvas_id: "arch",
    kind: "module",
    title: "API Gateway",
    content: "Routes requests",
    source_ref: null,
    status: "active",
    metadata: {},
  },
  {
    id: "n_legacy",
    canvas_id: "arch",
    kind: "module",
    title: "Legacy Poller",
    content: "Old polling worker",
    source_ref: null,
    status: "active",
    metadata: {},
  },
];

describe("P2 Craft, Dark Mode, HITL Ghost Diff & Edge Routing Perf", () => {
  it("implements Modern Web Guidance two-state toggle and theme document persistence", () => {
    // Starting in system (light OS): toggle switches to explicit dark
    expect(computeTwoStateToggleNext("system", "light")).toBe("dark");
    // Toggling again from dark when OS is light reverts cleanly to "system" (does not pin "light")
    expect(computeTwoStateToggleNext("dark", "light")).toBe("system");
    // Starting in system (dark OS): toggle switches to explicit light, then reverts to system
    expect(computeTwoStateToggleNext("system", "dark")).toBe("light");
    expect(computeTwoStateToggleNext("light", "dark")).toBe("system");

    const meta = document.createElement("meta");
    meta.name = "color-scheme";
    meta.content = "light dark";
    document.head.appendChild(meta);

    try {
      applyThemeToDocument("dark");
      expect(meta.getAttribute("content")).toBe("dark");
      expect(document.documentElement.dataset.theme).toBe("dark");
      expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");

      applyThemeToDocument("system");
      expect(meta.getAttribute("content")).toBe("light dark");
      expect(document.documentElement.dataset.theme).toBeUndefined();
      expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBeNull();
    } finally {
      meta.remove();
    }
  });

  it("derives canvas Ghost Diff preview and reflects live Edit-in-Place revisions from ApprovalReviewCard", async () => {
    const pending: PendingApprovalItem = {
      run_id: "run_1",
      approval_id: "apr_ghost",
      call_id: "call_1",
      name: "mutate_graph",
      args: {
        upsert_nodes: [
          { temp_id: "$cache", kind: "module", title: "Redis Cache", content: "Hot key cache" },
          { node_id: "n_gateway", kind: "module", title: "API Gateway", content: "Adds cache lookup" },
        ],
        link_edges: [{ src: "n_gateway", dst: "$cache", relation: "depends_on" }],
        archive_node_ids: ["n_legacy"],
      },
    };

    const existingPositions = new Map([
      ["n_gateway", { x: 100, y: 120, width: 264, height: 140 }],
      ["n_legacy", { x: 100, y: 320, width: 264, height: 140 }],
    ]);

    const initialPreview = deriveApprovalGhostPreview({
      pending,
      approvalCanvasId: "arch",
      canvasId: "arch",
      activeNodes: EXISTING_NODES,
      existingPositions,
      edits: null,
    });
    expect(initialPreview.ghostNodes).toHaveLength(1);
    expect(initialPreview.ghostNodes[0].node.title).toBe("Redis Cache");
    // Placed cleanly to the right of existing bounds (100 + 264 + 96 = 460)
    expect(initialPreview.ghostNodes[0].position.x).toBeGreaterThanOrEqual(460);
    expect(initialPreview.updatingNodeIds.has("n_gateway")).toBe(true);
    expect(initialPreview.removingNodeIds.has("n_legacy")).toBe(true);
    expect(initialPreview.ghostEdges).toHaveLength(1);
    expect(initialPreview.ghostEdges[0].source).toBe("n_gateway");
    expect(initialPreview.ghostEdges[0].target).toBe(initialPreview.ghostNodes[0].id);

    // Edit-in-Place inside ApprovalReviewCard syncs live to useInspectorStore.approvalDraftEdits
    const onRespond = vi.fn().mockResolvedValue(undefined);
    render(
      <ApprovalReviewCard
        pending={pending}
        nodes={EXISTING_NODES}
        locale="en"
        onRespond={onRespond}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: "Edit proposed node Redis Cache" }));
    const titleInput = screen.getByLabelText("Proposed node title");
    fireEvent.change(titleInput, { target: { value: "Valkey Edge Cache" } });

    const editedPreview = deriveApprovalGhostPreview({
      pending,
      approvalCanvasId: "arch",
      canvasId: "arch",
      activeNodes: EXISTING_NODES,
      existingPositions,
      edits: useInspectorStore.getState().approvalDraftEdits,
    });
    expect(editedPreview.ghostNodes[0].node.title).toBe("Valkey Edge Cache");

    // Submitting "Revise with Edits" sends structured human revision instructions
    fireEvent.click(screen.getByRole("button", { name: "Revise with Edits" }));
    expect(onRespond).toHaveBeenCalledWith(
      false,
      expect.stringContaining('title -> "Valkey Edge Cache"'),
      false
    );

    // Unchecking the proposed node excludes both the ghost node and its incident ghost edge
    fireEvent.click(screen.getByLabelText("Include proposed node Valkey Edge Cache"));
    const excludedPreview = deriveApprovalGhostPreview({
      pending,
      approvalCanvasId: "arch",
      canvasId: "arch",
      activeNodes: EXISTING_NODES,
      existingPositions,
      edits: useInspectorStore.getState().approvalDraftEdits,
    });
    expect(excludedPreview.ghostNodes).toHaveLength(0);
    expect(excludedPreview.ghostEdges).toHaveLength(0);
  });

  it("renders ghost-add, updating sheen, and removing visual states on CanvasNodeCard", () => {
    const baseData: CanvasFlowNodeData = {
      locale: "en",
      node: EXISTING_NODES[0],
      onStartLinkFromNode: vi.fn(),
    };

    const { container, rerender } = render(
      <ReactFlowProvider>
        <CanvasNodeCard
          id="ghost_1"
          type="memNode"
          data={{ ...baseData, approvalState: "ghost-add" }}
          selected={true}
          dragging={false}
          draggable={false}
          selectable={false}
          deletable={false}
          zIndex={1}
          isConnectable={false}
          positionAbsoluteX={0}
          positionAbsoluteY={0}
        />
      </ReactFlowProvider>
    );

    expect(container.querySelector(".mc-node")).toHaveAttribute("data-approval-state", "ghost-add");
    expect(screen.getByText("+ Proposed")).toBeInTheDocument();
    // Ghost cards suppress NodeToolbar quick actions
    expect(screen.queryByRole("toolbar", { name: "Node quick actions" })).toBeNull();

    rerender(
      <ReactFlowProvider>
        <CanvasNodeCard
          id="n_gateway"
          type="memNode"
          data={{ ...baseData, approvalState: "removing" }}
          selected={false}
          dragging={false}
          draggable={true}
          selectable={true}
          deletable={true}
          zIndex={1}
          isConnectable={true}
          positionAbsoluteX={0}
          positionAbsoluteY={0}
        />
      </ReactFlowProvider>
    );
    expect(container.querySelector(".mc-node")).toHaveAttribute("data-approval-state", "removing");
    expect(screen.getByText("- Removing")).toBeInTheDocument();
  });

  it("renders AnimatedNumber safely and routes SmartAvoidEdge via O(1) straight path on large drags", async () => {
    render(<AnimatedNumber value={2400} suffix="%" />);
    expect(screen.getByText("2,400%")).toBeInTheDocument();

    const manyBoxes = Array.from({ length: 45 }, (_, idx) => ({
      id: `n_${idx}`,
      x: (idx % 9) * 320,
      y: Math.floor(idx / 9) * 200,
      width: 264,
      height: 140,
    }));

    const { container } = render(
      <ReactFlowProvider>
        <CanvasEdgeRoutingContext.Provider value={{ nodeBoxes: manyBoxes, anyDragging: true }}>
          <svg>
            <SmartAvoidEdge
              id="e_large"
              source="n_0"
              target="n_1"
              sourceX={100}
              sourceY={100}
              targetX={400}
              targetY={300}
              sourcePosition={Position.Bottom}
              targetPosition={Position.Top}
              selected={false}
              data={{ curveMode: "ortho", showLabel: false }}
            />
          </svg>
        </CanvasEdgeRoutingContext.Provider>
      </ReactFlowProvider>
    );
    const pathEl = container.querySelector("path.react-flow__edge-path");
    expect(pathEl).not.toBeNull();
    // Straight path has single M ... L ... segment without Q corner curves
    expect(pathEl!.getAttribute("d")).toMatch(/^M\s*100[, ]100\s*L\s*400[, ]300$/);

    // Canvas View Transition helper gracefully executes callback when startViewTransition is absent
    const update = vi.fn();
    await runCanvasViewTransition("in", update);
    expect(update).toHaveBeenCalledTimes(1);
  });
});
