import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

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

afterEach(cleanup);

describe("MarkdownView", () => {
  it("renders GFM tables, checklists and strikethrough", () => {
    const { container } = render(<MarkdownView content={
      "| Item | State |\n| --- | --- |\n| Plan | Ready |\n\n- [x] Checked\n\n~~Old~~ and $E = mc^2$"
    } />);
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByRole("checkbox")).toBeChecked();
    expect(container.querySelector("del")).toHaveTextContent("Old");
    expect(container.textContent).toContain("$E = mc^2$");
  });

  it("keeps node citation chips clickable and leaves source code intact", async () => {
    const onFocusNode = vi.fn();
    const writeText = vi.fn().mockResolvedValue(undefined);
    const previousClipboard = Object.getOwnPropertyDescriptor(navigator, "clipboard");
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    try {
      render(<MarkdownView
        content={"See [n_x0] and `arr[n_x0]`.\n\n```ts\nconst ref = '[n_x0]';\n```"}
        nodes={sampleNodes}
        onFocusNode={onFocusNode}
      />);
      const chips = screen.getAllByRole("button", { name: "Initial State" });
      expect(chips).toHaveLength(1);
      fireEvent.click(chips[0]);
      expect(onFocusNode).toHaveBeenCalledWith("n_x0");
      expect(screen.getByText("arr[n_x0]")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "复制" }));
      await waitFor(() => expect(writeText).toHaveBeenCalledWith("const ref = '[n_x0]';"));
    } finally {
      if (previousClipboard) Object.defineProperty(navigator, "clipboard", previousClipboard);
      else Reflect.deleteProperty(navigator, "clipboard");
    }
  });

  it("keeps raw HTML disabled", () => {
    const { container } = render(<MarkdownView content={"Example <script>alert(1)</script>"} />);
    expect(container.querySelector("script")).toBeNull();
    expect(container.textContent).toContain("<script>alert(1)</script>");
  });
});
