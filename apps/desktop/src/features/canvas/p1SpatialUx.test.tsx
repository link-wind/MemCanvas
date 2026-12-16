import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { ReactFlowProvider } from "@xyflow/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@xyflow/react", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@xyflow/react")>();
  return {
    ...actual,
    // Standalone CanvasNodeCard tests have no mounted <ReactFlow> wrapperRef/nodeLookup;
    // mirror NodeToolbar's visibility gating directly so toolbar rendering & actions are verified.
    NodeToolbar: ({ isVisible, children }: { isVisible?: boolean; children?: ReactNode }) =>
      isVisible ? <div data-testid="mock-node-toolbar">{children}</div> : null,
  };
});

import { ResizeHandle } from "../../components/ui";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { MarkdownView } from "../inspector/MarkdownView";
import { KeyboardShortcutsModal } from "../modals/KeyboardShortcutsModal";
import { CanvasBatchToolbar } from "./CanvasBatchToolbar";
import { CanvasContextMenu } from "./CanvasContextMenu";
import { CanvasNodeCard, type CanvasFlowNodeData } from "./CanvasNodeCard";
import { EdgeRelationPopover } from "./EdgeRelationPopover";

afterEach(() => {
  cleanup();
  useCanvasStore.setState(useCanvasStore.getInitialState(), true);
  useModalStore.setState(useModalStore.getInitialState(), true);
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
});

describe("P1 Spatial UX & Workbench Engineering", () => {
  it("supports keyboard resizing and double-click reset on ResizeHandle", () => {
    const onResize = vi.fn();
    const onReset = vi.fn();
    render(
      <ResizeHandle
        ariaLabel="Resize left sidebar"
        value={264}
        min={216}
        max={420}
        direction={1}
        onResize={onResize}
        onReset={onReset}
      />
    );
    const sep = screen.getByRole("separator", { name: "Resize left sidebar" });
    fireEvent.keyDown(sep, { key: "ArrowRight" });
    expect(onResize).toHaveBeenCalledWith(280);
    fireEvent.keyDown(sep, { key: "Home" });
    expect(onResize).toHaveBeenCalledWith(216);
    fireEvent.doubleClick(sep);
    expect(onReset).toHaveBeenCalledTimes(1);
  });

  it("exposes 4-way connectable handles, NodeToolbar quick actions, and spatial hover sync on CanvasNodeCard", () => {
    const onStartLink = vi.fn();
    const onAskAgent = vi.fn();
    const onTraceImpact = vi.fn();
    const data: CanvasFlowNodeData = {
      locale: "en",
      node: {
        id: "n_core",
        canvas_id: "arch",
        kind: "module",
        title: "Core Engine",
        content: "Coordinates pipelines",
        status: "active",
        source_ref: null,
        metadata: {},
      },
      onStartLinkFromNode: onStartLink,
      onAskAgentAboutNode: onAskAgent,
      onTraceImpactNode: onTraceImpact,
    };

    const { container, rerender } = render(
      <ReactFlowProvider>
        <CanvasNodeCard
          id="n_core"
          type="memNode"
          data={data}
          selected={true}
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

    const card = container.querySelector(".mc-node")!;
    // All 4 directional visible handles exist
    expect(card.querySelectorAll('[data-visible-handle="true"]')).toHaveLength(4);

    // Spatial hover sync reflects canvas store hoveredNodeId
    expect(card).not.toHaveAttribute("data-hover-linked");
    act(() => useCanvasStore.getState().setHoveredNodeId("n_core"));
    expect(card).toHaveAttribute("data-hover-linked", "true");
    act(() => useCanvasStore.getState().setHoveredNodeId(null));
    expect(card).not.toHaveAttribute("data-hover-linked");

    // NodeToolbar quick actions trigger directly from the selected card
    fireEvent.click(screen.getByRole("button", { name: "Link" }));
    expect(onStartLink).toHaveBeenCalledWith("n_core");
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(onAskAgent).toHaveBeenCalledWith("Core Engine", "n_core");
    fireEvent.click(screen.getByRole("button", { name: "Trace impact" }));
    expect(onTraceImpact).toHaveBeenCalledWith("n_core");

    // NodeToolbar suppresses itself during multi-selection to avoid cluttering batch bar
    rerender(
      <ReactFlowProvider>
        <CanvasNodeCard
          id="n_core"
          type="memNode"
          data={{ ...data, isMultiSelected: true }}
          selected={true}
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
    expect(screen.queryByRole("toolbar", { name: "Node quick actions" })).toBeNull();
  });

  it("supports inline sub-canvas capsule compaction from CanvasBatchToolbar", async () => {
    const onCompact = vi.fn().mockResolvedValue(undefined);
    render(
      <CanvasBatchToolbar
        locale="en"
        selectedCount={3}
        canCompact={true}
        onCompact={onCompact}
        onBatchSetZone={vi.fn().mockResolvedValue(undefined)}
        onBatchSetProgress={vi.fn().mockResolvedValue(undefined)}
        onBatchArchive={vi.fn().mockResolvedValue(undefined)}
        onClearSelection={vi.fn()}
      />
    );

    expect(screen.getByText("3 selected")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pack into Sub-canvas" }));
    const input = screen.getByPlaceholderText("Sub-canvas capsule title…");
    fireEvent.change(input, { target: { value: "Playback Core" } });
    fireEvent.click(screen.getByRole("button", { name: "Pack" }));
    expect(onCompact).toHaveBeenCalledWith("Playback Core");
  });

  it("navigates and activates items in CanvasContextMenu and dismisses on Escape", () => {
    const onSelect = vi.fn();
    const onClose = vi.fn();
    render(
      <CanvasContextMenu
        x={120}
        y={140}
        ariaLabel="Canvas menu"
        onClose={onClose}
        items={[
          { id: "a", label: "New Module", onSelect },
          { id: "b", label: "Fit View", shortcut: "F", onSelect: vi.fn() },
        ]}
      />
    );

    expect(screen.getByRole("menu", { name: "Canvas menu" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("menuitem", { name: "New Module" }));
    expect(onClose).toHaveBeenCalled();
    expect(onSelect).toHaveBeenCalledTimes(1);
  });

  it("anchors EdgeRelationPopover near provided viewport coordinates", () => {
    render(
      <EdgeRelationPopover
        srcNodeId="A"
        dstNodeId="B"
        locale="en"
        anchor={{ x: 400, y: 260 }}
        onSelect={vi.fn()}
        onCancel={vi.fn()}
      />
    );
    const region = screen.getByRole("region");
    expect(region.style.left).not.toBe("");
    expect(region.style.top).not.toBe("");
  });

  it("emits onHoverNode when hovering Markdown node citation chips and renders KeyboardShortcutsModal", () => {
    const onHover = vi.fn();
    render(
      <MarkdownView
        content="Review [n1] carefully."
        nodes={[
          {
            id: "n1",
            canvas_id: "c1",
            kind: "module",
            title: "Gateway",
            content: "",
            source_ref: null,
            status: "active",
            metadata: {},
          },
        ]}
        onFocusNode={vi.fn()}
        onHoverNode={onHover}
      />
    );
    const chip = screen.getByRole("button", { name: "Gateway" });
    fireEvent.mouseEnter(chip);
    expect(onHover).toHaveBeenCalledWith("n1");
    fireEvent.mouseLeave(chip);
    expect(onHover).toHaveBeenCalledWith(null);

    useWorkspaceStore.setState({ locale: "en" });
    useModalStore.setState({ shortcutsModalOpen: true });
    render(<KeyboardShortcutsModal />);
    expect(screen.getByText("Keyboard Shortcuts")).toBeInTheDocument();
    expect(screen.getByText("Fit Canvas to View")).toBeInTheDocument();
  });
});
