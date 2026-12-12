import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ReactFlowProvider } from "@xyflow/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { NodeKindPicker } from "../NodeKindPicker";
import { Button } from "./Button";
import { IconButton } from "./IconButton";
import { Input } from "./Input";
import { SegmentedControl } from "./SegmentedControl";
import { CanvasNodeCard, type CanvasFlowNodeData } from "../../features/canvas/CanvasNodeCard";
import { CanvasTimelineBar } from "../../features/canvas/CanvasTimelineBar";
import { ApprovalReviewCard } from "../../features/inspector/ApprovalReviewCard";
import { QuestionOptionCard } from "../../features/inspector/QuestionOptionCard";
import { CreateCanvasModal } from "../../features/modals/CreateCanvasModal";
import { QuickAddNodeModal } from "../../features/modals/QuickAddNodeModal";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

afterEach(() => {
  cleanup();
  useModalStore.setState(useModalStore.getInitialState(), true);
  useCanvasStore.setState(useCanvasStore.getInitialState(), true);
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
  vi.restoreAllMocks();
});

describe("UI Audit Regressions (Stages 1-5)", () => {
  it("emits mutually exclusive radius and height utilities on Button, IconButton, and Input", () => {
    const { container } = render(
      <div>
        <Button pill size="xs">Pill</Button>
        <IconButton pill size="xs" aria-label="Close">×</IconButton>
        <Input fieldSize="xs" aria-label="Compact input" />
      </div>
    );
    const pillBtn = screen.getByRole("button", { name: "Pill" });
    expect(pillBtn.className).toContain("rounded-full");
    expect(pillBtn.className).not.toContain("rounded-sm");
    expect(pillBtn.className).toContain("h-7");

    const iconBtn = screen.getByRole("button", { name: "Close" });
    expect(iconBtn.className).toContain("rounded-full");
    expect(iconBtn.className).not.toContain("rounded-sm");
    expect(iconBtn.className).toContain("h-6");

    const compactInput = container.querySelector("input")!;
    expect(compactInput.className).toContain("h-7");
    expect(compactInput.className).not.toContain("h-9");
  });

  it("supports Arrow/Home/End keyboard navigation on SegmentedControl and radio semantics on NodeKindPicker", () => {
    const onChange = vi.fn();
    render(
      <SegmentedControl
        ariaLabel="Mode"
        value="a"
        onChange={onChange}
        options={[
          { value: "a", label: "Alpha" },
          { value: "b", label: "Beta" },
          { value: "c", label: "Gamma" },
        ]}
      />
    );
    const alpha = screen.getByRole("tab", { name: "Alpha" });
    const beta = screen.getByRole("tab", { name: "Beta" });
    expect(alpha).toHaveAttribute("tabindex", "0");
    expect(beta).toHaveAttribute("tabindex", "-1");

    fireEvent.keyDown(alpha, { key: "ArrowRight" });
    expect(onChange).toHaveBeenCalledWith("b");

    fireEvent.keyDown(alpha, { key: "End" });
    expect(onChange).toHaveBeenCalledWith("c");

    cleanup();
    const onKind = vi.fn();
    render(<NodeKindPicker locale="en" kind="module" onChange={onKind} />);
    expect(screen.getByRole("radiogroup", { name: "Node type" })).toBeInTheDocument();
    const modRadio = screen.getByRole("radio", { name: "Module" });
    expect(modRadio).toHaveAttribute("aria-checked", "true");
    fireEvent.keyDown(modRadio, { key: "ArrowRight" });
    expect(onKind).toHaveBeenCalledWith("decision");
  });

  it("exposes aria-pressed on QuestionOptionCard options and ignores IME Enter in ApprovalReviewCard", () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(
      <QuestionOptionCard
        locale="en"
        onSubmit={onSubmit}
        pending={{
          run_id: "r1",
          call_id: "c1",
          question_id: "q1",
          questions: [
            {
              question: "Pick cache strategy",
              options: [{ label: "Memory LRU", recommended: true }, { label: "Disk SQLite" }],
            },
          ],
        }}
      />
    );
    const opt1 = screen.getByRole("button", { name: /Memory LRU/i });
    const opt2 = screen.getByRole("button", { name: /Disk SQLite/i });
    expect(opt1).toHaveAttribute("aria-pressed", "true");
    expect(opt2).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(opt2);
    expect(opt1).toHaveAttribute("aria-pressed", "false");
    expect(opt2).toHaveAttribute("aria-pressed", "true");

    cleanup();
    const onRespond = vi.fn().mockResolvedValue(undefined);
    render(
      <ApprovalReviewCard
        locale="en"
        nodes={[]}
        onRespond={onRespond}
        pending={{
          run_id: "r1",
          call_id: "c1",
          approval_id: "a1",
          name: "upsert_node",
          args: { title: "Auth" },
        }}
      />
    );
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    const reasonInput = screen.getByPlaceholderText(/Optional feedback/i);
    fireEvent.keyDown(reasonInput, { key: "Enter", keyCode: 229 });
    expect(onRespond).not.toHaveBeenCalled();
  });

  it("blocks IME Enter and shows inline role='alert' on submit error inside CreateCanvasModal and QuickAddNodeModal", async () => {
    const createCanvas = vi.fn().mockRejectedValue(new Error("Disk full"));
    useWorkspaceStore.setState({ locale: "en", createCanvas });
    useModalStore.setState({ createCanvasModalOpen: true });

    render(<CreateCanvasModal />);
    const titleInput = screen.getByLabelText("Canvas Title");
    fireEvent.change(titleInput, { target: { value: "My Architecture" } });

    // IME composition Enter must not submit
    fireEvent.keyDown(titleInput, { key: "Enter", keyCode: 229 });
    expect(createCanvas).not.toHaveBeenCalled();

    // Real Enter submits and renders inline alert inside the dialog while preserving title
    fireEvent.keyDown(titleInput, { key: "Enter" });
    expect(await screen.findByRole("alert")).toHaveTextContent("Disk full");
    expect(titleInput).toHaveValue("My Architecture");

    cleanup();
    const upsertNode = vi.fn().mockResolvedValue(null);
    useCanvasStore.setState({ upsertNode });
    useModalStore.setState({ quickAddNodeModalOpen: true });

    render(<QuickAddNodeModal />);
    const nodeTitle = screen.getByPlaceholderText(/Title/i);
    fireEvent.change(nodeTitle, { target: { value: "Cache Layer" } });
    fireEvent.keyDown(nodeTitle, { key: "Enter", keyCode: 229 });
    expect(upsertNode).not.toHaveBeenCalled();

    fireEvent.keyDown(nodeTitle, { key: "Enter" });
    await waitFor(() => expect(screen.getByRole("alert")).toBeInTheDocument());
    expect(nodeTitle).toHaveValue("Cache Layer");
  });

  it("prevents CanvasTimelineBar keyboard shortcuts from firing while a modal dialog or overlay is open", () => {
    const onSelectVersion = vi.fn();
    render(
      <div>
        <div data-mc-overlay="true" />
        <CanvasTimelineBar
          locale="zh"
          snapshots={[
            {
              canvas_id: "c1",
              version: 1,
              parent_version: null,
              commit_msg: "M0",
              created_at: "",
              node_count: 1,
              edge_count: 0,
              diff: { added_node_ids: ["n1"], modified_node_ids: [], removed_node_ids: [] },
            },
          ]}
          replaySnapshot={{
            canvas_id: "c1",
            version: 1,
            parent_version: null,
            commit_msg: "M0",
            created_at: "",
            nodes: [],
            edges: [],
            diff: { added_node_ids: ["n1"], modified_node_ids: [], removed_node_ids: [] },
          }}
          loadingReplay={false}
          cleanArchitectureMode={false}
          canFilterArchitecture={true}
          hasNodes={true}
          onSelectVersion={onSelectVersion}
          onCreateMilestone={vi.fn().mockResolvedValue(true)}
          onToggleCleanMode={vi.fn()}
        />
      </div>
    );

    fireEvent.keyDown(window, { key: "ArrowRight" });
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onSelectVersion).not.toHaveBeenCalled();
  });

  it("renders CanvasNodeCard with independent data-selected channel and readable planned/impact cards", () => {
    const baseData: CanvasFlowNodeData = {
      node: {
        id: "n1",
        canvas_id: "c1",
        kind: "module",
        title: "Auth Gateway",
        content: "Validates incoming requests",
        source_ref: null,
        status: "active",
        progress: "planned",
        metadata: {},
      },
      dimPlannedNodes: true,
      locale: "en",
    };

    const { container, rerender } = render(
      <ReactFlowProvider>
        <CanvasNodeCard
          id="n1"
          type="memNode"
          data={baseData}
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
    expect(card).toHaveAttribute("data-selected", "true");
    expect(card.className).toContain("bg-module-card");
    expect(card.className).not.toContain("opacity-60");

    // Decision card uses its own dusty-rose mineral index-card surface and shows independent blocked badge
    rerender(
      <ReactFlowProvider>
        <CanvasNodeCard
          id="n1"
          type="memNode"
          data={{
            ...baseData,
            node: { ...baseData.node, kind: "decision", progress: "blocked" },
          }}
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
    const decisionCard = container.querySelector(".mc-node")!;
    expect(decisionCard.className).toContain("bg-decision-card");
    expect(screen.getByText("Blocked").className).toContain("bg-blocked-bg");

    // Verified card displays sage verified pill
    rerender(
      <ReactFlowProvider>
        <CanvasNodeCard
          id="n1"
          type="memNode"
          data={{
            ...baseData,
            node: { ...baseData.node, kind: "evidence", progress: "verified" },
          }}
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
    const evidenceCard = container.querySelector(".mc-node")!;
    expect(evidenceCard.className).toContain("bg-evidence-card");
    expect(screen.getByText("Verified").className).toContain("bg-success-bg");

    rerender(
      <ReactFlowProvider>
        <CanvasNodeCard
          id="n1"
          type="memNode"
          data={{ ...baseData, impactRole: "dimmed" }}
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
    const dimmedCard = container.querySelector(".mc-node")!;
    expect(dimmedCard).not.toHaveAttribute("data-selected");
    expect(dimmedCard.className).not.toContain("opacity-25");
  });
});
