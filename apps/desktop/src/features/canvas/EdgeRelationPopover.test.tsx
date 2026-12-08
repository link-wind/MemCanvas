import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { EdgeRelationPopover } from "./EdgeRelationPopover";

afterEach(cleanup);

describe("EdgeRelationPopover", () => {
  it("supports editing relation/rationale and deleting an existing edge", () => {
    const onSelect = vi.fn();
    const onDelete = vi.fn();
    const onCancel = vi.fn();

    render(
      <EdgeRelationPopover
        mode="edit"
        srcNodeId="UI Layer"
        dstNodeId="Playback Core"
        initialRelation="depends_on"
        initialRationale="Initial dependency"
        locale="en"
        onSelect={onSelect}
        onDelete={onDelete}
        onCancel={onCancel}
      />
    );

    expect(screen.getByText("Edit or Delete Edge")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "supports" })).toBeInTheDocument();
    const more = screen.getByText("More relations");
    expect(more.closest("details")).not.toHaveAttribute("open");
    fireEvent.click(more);
    expect(screen.getByRole("button", { name: "cites" })).toBeVisible();

    const rationaleInput = screen.getByDisplayValue("Initial dependency");
    fireEvent.change(rationaleInput, { target: { value: "Updated rationale" } });
    fireEvent.click(screen.getByRole("button", { name: "references" }));
    expect(onSelect).toHaveBeenCalledWith("references", "Updated rationale");

    fireEvent.click(screen.getByRole("button", { name: "Delete Edge" }));
    expect(onDelete).toHaveBeenCalledTimes(1);
  });

  it("lets users switch among bundled peer relations between the same node pair", () => {
    const onSwitchEdge = vi.fn();
    render(
      <EdgeRelationPopover
        mode="edit"
        srcNodeId="Overview"
        dstNodeId="Decision"
        initialRelation="supports"
        peerEdges={[
          { id: "e1", label: "supports", isCurrent: true },
          { id: "e2", label: "references", isCurrent: false },
        ]}
        onSwitchEdge={onSwitchEdge}
        locale="en"
        onSelect={vi.fn()}
        onDelete={vi.fn()}
        onCancel={vi.fn()}
      />
    );

    const bundledBar = screen.getByText("Bundled (2)").parentElement!;
    fireEvent.click(within(bundledBar).getByRole("button", { name: "references", pressed: false }));
    expect(onSwitchEdge).toHaveBeenCalledWith("e2");
  });
});
