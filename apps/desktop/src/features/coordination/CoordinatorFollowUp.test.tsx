import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, type MemCanvasApiClient } from "../../api/client";
import type { CoordinatorBrief, ReviewPreview } from "../../api/types";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { CoordinatorFollowUp } from "./CoordinatorFollowUp";

const brief = {
  version: "v1", reviews: [], interactions: {},
  data: {
    goal: "Measure startup", status: "running", stopping: false, revision: 1,
    items: [{key: "a", title: "Bundle", status: "uncertain", attempt: 1, action: "check_launch",
      waiting_for: [], affected: [], criteria: []}],
  },
} as unknown as CoordinatorBrief;

const preview: ReviewPreview = {
  task_id: "task", version: "v1", context_digest: "digest", language: "en",
  context_summary: brief.data, model_processing_scope: { provider: "claude", endpoint: "/local/claude" },
};

function setup() {
  const previewReview = vi.fn().mockResolvedValue(preview);
  const reviewTask = vi.fn().mockRejectedValue(new ApiError("offline", 503));
  const onRefresh = vi.fn().mockResolvedValue(undefined);
  const onLocate = vi.fn();
  useWorkspaceStore.setState({client: {previewReview, reviewTask} as unknown as MemCanvasApiClient});
  const props = { taskId: "task", brief, defaultAgent: "claude" as const, zh: false, onRefresh, onLocate };
  const view = render(<CoordinatorFollowUp {...props} />);
  fireEvent.click(screen.getByText("Agent review"));
  return { previewReview, reviewTask, onRefresh, onLocate, props, view };
}

afterEach(() => {
  cleanup();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
});

it("keeps an unknown launch in review and expires a preview on progress or provider changes", async () => {
  const {view, props, onLocate, previewReview, reviewTask} = setup();
  expect(screen.getByRole("status").textContent).toContain("original process");
  fireEvent.click(within(screen.getByRole("status")).getByRole("button", {name: "Locate Bundle"}));
  expect(onLocate).toHaveBeenCalledWith("a");
  expect(previewReview).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("Preview review data"));
  await screen.findByText("Review with Claude Code");
  view.rerender(<CoordinatorFollowUp {...props} brief={{...brief, version:"v2"}} />);
  expect(screen.queryByText("Review with Claude Code")).toBeNull();
  expect(screen.getByText("Progress changed. Preview again.")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Review agent"), {target: {value:"codex"}});
  expect(screen.queryByText("Review with Codex")).toBeNull();
  expect(reviewTask).not.toHaveBeenCalled();
});

it("binds the reviewed version to one agent and leaves local advice usable offline", async () => {
  const { reviewTask, onRefresh } = setup();
  fireEvent.click(screen.getByText("Preview review data"));
  fireEvent.click(await screen.findByText("Review with Claude Code"));
  expect((await screen.findByRole("alert")).textContent).toContain("sign-in");
  expect(reviewTask).toHaveBeenCalledExactlyOnceWith("task", {
    coding_agent: "claude", language: "en", context_digest: "digest", version: "v1",
  });
  expect(onRefresh).toHaveBeenCalledTimes(1);
  expect(screen.getByRole("status").textContent).toContain("original process");
});

it("discards a late preview after reconnecting to another engine", async () => {
  const {previewReview} = setup();
  let release!: (data: ReviewPreview) => void;
  previewReview.mockReturnValue(new Promise(resolve => { release = resolve; }));
  fireEvent.click(screen.getByText("Preview review data"));
  act(() => { useWorkspaceStore.setState({client: {} as MemCanvasApiClient}); });
  await act(async () => release(preview));
  expect(screen.queryByText("Review with Claude Code")).toBeNull();
  expect(screen.getByText("Preview review data")).toBeTruthy();
});
