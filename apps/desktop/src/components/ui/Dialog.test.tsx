import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";

import { Dialog } from "./Dialog";

function DialogHarness() {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button type="button" onClick={() => setOpen(true)}>
        Open Modal
      </button>
      <Dialog open={open} onClose={() => setOpen(false)} title="Test Dialog">
        <p>Modal body content</p>
      </Dialog>
    </div>
  );
}

afterEach(cleanup);

describe("Dialog", () => {
  it("closes immediately from the X button and cancel when no animations are available", () => {
    render(<DialogHarness />);

    fireEvent.click(screen.getByRole("button", { name: "Open Modal" }));
    fireEvent.click(screen.getByRole("button", { name: "Close dialog" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Open Modal" }));
    fireEvent(screen.getByRole("dialog"), new Event("cancel", { cancelable: true }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("can open, close via native close/X button, and reopen repeatedly", () => {
    render(<DialogHarness />);

    expect(screen.queryByText("Modal body content")).not.toBeInTheDocument();

    // First open
    fireEvent.click(screen.getByRole("button", { name: "Open Modal" }));
    expect(screen.getByText("Modal body content")).toBeInTheDocument();

    // Simulate native dialog close triggered by X button or Esc
    const dialogEl = document.querySelector("dialog");
    expect(dialogEl).not.toBeNull();
    fireEvent(dialogEl!, new Event("close"));
    expect(screen.queryByText("Modal body content")).not.toBeInTheDocument();

    // Second open (must not be permanently locked)
    fireEvent.click(screen.getByRole("button", { name: "Open Modal" }));
    expect(screen.getByText("Modal body content")).toBeInTheDocument();
  });
});
