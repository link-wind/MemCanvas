import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { ReactFlowProvider } from "@xyflow/react";
import { afterEach, expect, it, vi } from "vitest";

import { CanvasNodeCard, type CanvasFlowNodeData } from "./CanvasNodeCard";
import { SubsystemChildNode, SubsystemGroupNode } from "./SubsystemNodes";
import { panoramaFixture } from "./panoramaFixtures.testData";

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

it("prioritizes exports, shows zoned preview and hard constraints, and keeps each action distinct", () => {
  const detail = panoramaFixture();
  const data: CanvasFlowNodeData = {
    node: detail.nodes[0], locale: "en", capsule: detail.imported_capsules.cap0,
    capsulePreview: detail.imported_capsule_previews!.cap0,
    onOpenCapsuleChildNode: vi.fn(), onToggleUnfoldCapsule: vi.fn(),
    onExpandCapsule: vi.fn(), onOpenCapsule: vi.fn(),
  };
  const onClick = vi.fn();
  render(
    <ReactFlowProvider>
      <div onClick={onClick}>
        <CanvasNodeCard id="n0" type="memNode" data={data} selected={false} selectable draggable deletable
          dragging={false} isConnectable={false} positionAbsoluteX={0} positionAbsoluteY={0} zIndex={0} />
      </div>
    </ReactFlowProvider>
  );
  expect(screen.getByText("v7").closest(".mc-node")).toHaveClass("border-l-zone-entry-accent");
  expect(screen.getByText("v7").closest(".bg-zone-entry-bg")).toHaveClass("text-zone-entry-ink");
  expect(screen.getAllByRole("button", { name: /^Child/ })).toHaveLength(5);
  expect(screen.getByText("Child evidence")).toBeInTheDocument();
  expect(screen.queryByText("Child reference")).toBeNull();
  expect(screen.getByText("+1")).toBeInTheDocument();
  expect(screen.getByText("No writes")).toBeInTheDocument();
  expect(screen.getByText("limit=10")).toBeInTheDocument();
  expect(screen.queryByText("Optional")).toBeNull();
  expect(screen.queryByText("Overflow")).toBeNull();
  fireEvent.click(screen.getByTitle(/src\/router.ts/));
  expect(data.onOpenCapsuleChildNode).toHaveBeenCalledWith("src-cap0", "2");
  fireEvent.click(screen.getByText("Unfold"));
  expect(data.onToggleUnfoldCapsule).toHaveBeenCalledWith("n0");
  fireEvent.click(screen.getByTitle("Expand"));
  expect(data.onExpandCapsule).toHaveBeenCalledWith("cap0");
  fireEvent.click(screen.getByText("Open"));
  expect(data.onOpenCapsule).toHaveBeenCalledWith("src-cap0");
  expect(onClick).not.toHaveBeenCalled();
});

it("focuses a preview child locally and drills in on double-click or keyboard activation", () => {
  const detail = panoramaFixture();
  const preview = detail.imported_capsule_previews!.cap0;
  const open = vi.fn();
  const fold = vi.fn();
  const childOpen = vi.fn();
  const props = {
    selected: false, selectable: false, draggable: false, deletable: false,
    dragging: false, isConnectable: false, positionAbsoluteX: 0, positionAbsoluteY: 0, zIndex: 0,
  };
  render(
    <ReactFlowProvider>
      <SubsystemGroupNode {...props} id="n0" type="subsystemGroup" data={{
        locale: "en", node: detail.nodes[0], capsulePreview: preview,
        onToggleUnfoldCapsule: fold, onOpenCapsule: open,
      }} />
      <SubsystemChildNode {...props} id="preview:n0:2" type="subsystemChild" data={{
        locale: "en", child: preview.nodes[2], sourceCanvasId: preview.source_canvas_id,
        onOpenCapsuleChildNode: childOpen,
      }} />
    </ReactFlowProvider>
  );
  const tile = screen.getByRole("button", { name: /Child module/ });
  fireEvent.click(tile);
  expect(tile).toHaveFocus();
  expect(childOpen).not.toHaveBeenCalled();
  fireEvent.doubleClick(tile);
  expect(childOpen).toHaveBeenCalledWith("src-cap0", "2");
  fireEvent.keyDown(tile, { key: "Enter" });
  expect(childOpen).toHaveBeenCalledTimes(2);
  expect(screen.getByText("6 modules")).toBeInTheDocument();
  fireEvent.click(screen.getByText("Fold"));
  expect(fold).toHaveBeenCalledWith("n0");
  fireEvent.click(screen.getByText("Open"));
  expect(open).toHaveBeenCalledWith("src-cap0");
});
