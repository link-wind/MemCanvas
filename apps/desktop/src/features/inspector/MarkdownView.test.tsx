import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { NodeModel } from "../../api/types";
import { MarkdownView } from "./MarkdownView";

const sampleNodes: NodeModel[] = [
  {
    id: "n_x0",
    canvas_id: "c1",
    kind: "claim",
    title: "Initial State",
    content: "",
    source_ref: null,
    status: "active",
    metadata: {},
  },
];

describe("MarkdownView KaTeX math rendering", () => {
  it("renders inline and block LaTeX equations with KaTeX", () => {
    const { container } = render(
      <MarkdownView
        content={"Inline energy $E = mc^2$ and block:\n\n$$\\sum_{i=1}^{n} x_i = \\alpha$$"}
      />
    );

    expect(container.querySelectorAll(".katex").length).toBeGreaterThanOrEqual(2);
    expect(container.querySelector(".katex-display")).not.toBeNull();
  });

  it("keeps node citation chips clickable while leaving brackets inside math intact", () => {
    const onFocusNode = vi.fn();
    const { container } = render(
      <MarkdownView
        content={"See [n_x0] for context and equation $f([n_x0]) = 1$."}
        nodes={sampleNodes}
        onFocusNode={onFocusNode}
      />
    );

    const buttons = screen.getAllByRole("button", { name: "Initial State" });
    expect(buttons).toHaveLength(1);
    fireEvent.click(buttons[0]);
    expect(onFocusNode).toHaveBeenCalledWith("n_x0");
    expect(container.querySelector(".katex")).not.toBeNull();
  });

  it("does not crash on invalid LaTeX and keeps raw HTML disabled", () => {
    const { container } = render(
      <MarkdownView content={"Broken $\\notacommand{$ and <script>alert(1)</script>"} />
    );

    expect(container.querySelector("script")).toBeNull();
    expect(container.textContent).toContain("<script>alert(1)</script>");
  });
});
