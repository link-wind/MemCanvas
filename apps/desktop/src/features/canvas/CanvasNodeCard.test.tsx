import { cleanup, render, screen } from "@testing-library/react";
import { ReactFlowProvider } from "@xyflow/react";
import { afterEach, expect, it } from "vitest";

import { CanvasNodeCard, type CanvasFlowNodeData } from "./CanvasNodeCard";

afterEach(cleanup);

it("keeps a one-line summary beside attachments and uses only the icon in the kind header", () => {
  const data: CanvasFlowNodeData = {
    locale: "en",
    node: {
      id: "engine",
      canvas_id: "architecture",
      kind: "module",
      title: "Engine",
      content: "Orchestrates the retrieval pipeline.",
      status: "active",
      source_ref: null,
      metadata: {},
      attachments: [{ id: "spec", type: "doc", title: "Engine specification", uri: "engine.md" }],
    },
  };
  render(
    <ReactFlowProvider>
      <CanvasNodeCard
        id={data.node.id}
        type="canvasNode"
        data={data}
        selected
        selectable
        draggable
        deletable
        dragging={false}
        isConnectable={false}
        positionAbsoluteX={0}
        positionAbsoluteY={0}
        zIndex={0}
      />
    </ReactFlowProvider>,
  );

  const summary = screen.getByText(data.node.content);
  expect(summary).toHaveClass("line-clamp-1");
  expect(screen.getByText("Engine specification")).toBeInTheDocument();
  const kindLabel = screen.getByText("Module");
  expect(kindLabel.parentElement?.firstElementChild?.tagName.toLowerCase()).toBe("svg");
  expect(kindLabel.parentElement?.querySelector(".rounded-full")).toBeNull();
  expect(summary.closest(".mc-node")).toHaveAttribute("data-selected", "true");
});
