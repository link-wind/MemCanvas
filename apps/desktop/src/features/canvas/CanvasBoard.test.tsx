import { act, cleanup, render, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { CanvasDetailResponse } from "../../api/types";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { CanvasBoard } from "./CanvasBoard";
import { computeAutoLayout, type PositionedPoint } from "./layout";

vi.mock("@xyflow/react", async (importOriginal) => ({
  ...await importOriginal<typeof import("@xyflow/react")>(),
  ReactFlow: () => null,
}));
vi.mock("./layout", async (importOriginal) => ({
  ...await importOriginal<typeof import("./layout")>(),
  computeAutoLayout: vi.fn(),
}));

afterEach(() => {
  cleanup();
  useCanvasStore.setState(useCanvasStore.getInitialState(), true);
  vi.resetAllMocks();
});

it("retries a cancelled topology layout even when all nodes already have view states", async () => {
  const detail: CanvasDetailResponse = {
    canvas: {
      id: "architecture", title: "Architecture", description: "", working_rev: 3,
      latest_version: 0, owner_scope: "human", created_at: "", updated_at: "",
    },
    nodes: [{
      id: "engine", canvas_id: "architecture", kind: "module", title: "Engine",
      content: "", source_ref: null, status: "active", metadata: {},
    }],
    edges: [],
    imports: [],
    imported_capsules: {},
    view_states: [{
      canvas_id: "architecture", node_id: "engine", x: 10, y: 20, pinned_by_user: false,
      pinned_to_context: false, width: null, height: null, collapsed: false, color: null,
    }],
  };
  const saveViewStates = vi.fn().mockResolvedValue(undefined);
  useCanvasStore.setState({ detail, activeCanvasId: detail.canvas.id, saveViewStates });
  let finishCancelledLayout!: (positions: Record<string, PositionedPoint>) => void;
  const cancelledLayout = new Promise<Record<string, PositionedPoint>>((resolve) => {
    finishCancelledLayout = resolve;
  });
  const layout = vi.mocked(computeAutoLayout);
  layout.mockReturnValueOnce(cancelledLayout).mockResolvedValue({ engine: { x: 80, y: 160 } });

  render(<CanvasBoard />);
  expect(layout).toHaveBeenCalledTimes(1);
  act(() => useCanvasStore.setState({ selectedNodeId: "engine" }));
  await waitFor(() => {
    expect(saveViewStates).toHaveBeenCalledExactlyOnceWith(
      [{ node_id: "engine", x: 80, y: 160, pinned_by_user: false }],
      { recordHistory: false, onlyUnpinned: true },
    );
  });
  await act(async () => finishCancelledLayout({ engine: { x: 300, y: 400 } }));
  expect(saveViewStates).toHaveBeenCalledTimes(1);
});
