import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import { useWorkspaceStore } from "../stores/useWorkspaceStore";
import { ToastStack } from "./ToastStack";

afterEach(() => {
  cleanup();
  const { toasts, dismissToast } = useWorkspaceStore.getState();
  for (const item of toasts) dismissToast(item.id);
  useWorkspaceStore.setState({ locale: useWorkspaceStore.getInitialState().locale });
});

it("renders store-pushed Sonner toasts and dismisses them through the workspace store", async () => {
  useWorkspaceStore.setState({ locale: "en" });
  render(<ToastStack />);
  act(() => useWorkspaceStore.getState().pushToast("Unable to save", "error"));

  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("Unable to save");
  expect(alert.closest("[data-sonner-toast]")).toBeInTheDocument();
  fireEvent.click(within(alert).getByRole("button", { name: "Dismiss notification" }));

  expect(useWorkspaceStore.getState().toasts).toEqual([]);
  await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
});
