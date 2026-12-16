import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import { NodeKindPicker } from "../NodeKindPicker";
import { Disclosure } from "./Disclosure";

afterEach(cleanup);

it("renders a native disclosure with an inline chevron and trailing content", async () => {
  render(<Disclosure summary="Advanced" trailing={<span>Optional</span>} defaultOpen>Settings</Disclosure>);

  const summary = screen.getByText("Advanced", { exact: true }).closest("summary")!;
  const details = summary.closest("details.mc-disclosure");
  expect(summary.tagName).toBe("SUMMARY");
  expect(details).toHaveAttribute("open");
  expect(summary.firstElementChild).toHaveClass("mc-chevron");
  expect(summary.firstElementChild).toHaveAttribute("aria-hidden", "true");
  expect(summary).toContainElement(screen.getByText("Optional"));

  fireEvent.click(summary);
  await waitFor(() => expect(details).not.toHaveAttribute("open"));
  fireEvent.click(summary);
  await waitFor(() => expect(details).toHaveAttribute("open"));
});

it("keeps the More types summary directly discoverable in the node kind picker", () => {
  render(<NodeKindPicker locale="en" kind="artifact" onChange={() => {}} />);

  const summary = screen.getByText("More types", { exact: true }).closest("summary")!;
  const details = summary.closest("details.mc-disclosure");
  expect(summary.tagName).toBe("SUMMARY");
  expect(summary.querySelector(".mc-chevron")).toBeInTheDocument();
  expect(summary).toHaveTextContent("Artifact");

  fireEvent.click(summary);
  expect(details).toHaveAttribute("open");
  expect(screen.getByRole("radio", { name: "Artifact", checked: true })).toBeInTheDocument();
});
