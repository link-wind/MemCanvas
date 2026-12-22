import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../../api/client";
import type { MemoryHit, MemoryReceipt } from "../../api/types";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { InlineTurnDiff } from "./InlineTurnDiff";
import { MemoryReceiptRow } from "./MemoryReceiptRow";

const hit: MemoryHit = {
  canvas_id: "project",
  node_id: "boot",
  title: "启动策略",
  version: 3,
  kind: "decision",
  source_refs: ["boot.py#L5"],
  drifted: true,
  drifted_files: ["boot.py"],
};
const candidate: MemoryReceipt = {
  id: "candidate",
  canvas_id: "project",
  title: "启动约定",
  content: "首屏不等待 Git",
  kind: "decision",
  status: "pending",
  current_working_rev: 5,
  target_hash: null,
  test_summary: "10 passed",
  source_commit_sha: "acdc123",
  snapshot_version: null,
  accepted_node_id: null,
  source_refs: ["boot.py"],
};

afterEach(() => {
  cleanup();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
});

it("restores expanded hit details and jumps to the exact source canvas", () => {
  const jump = vi.fn();
  const row = <MemoryReceiptRow hits={[hit]} rowId="turn" zh onJump={jump} />;
  const first = render(row);
  fireEvent.click(screen.getByText("◈ 参考了 1 条项目记忆"));
  expect(useWorkspaceStore.getState()).toMatchObject({ memoryViewMode: "list", memoryHighlight: "boot" });
  fireEvent.click(screen.getByLabelText("引用详情"));
  first.unmount();
  render(row);
  expect(screen.getByText("代码漂移 · v3 · boot.py")).toBeVisible();
  expect(screen.getByText("boot.py#L5")).toBeVisible();
  fireEvent.click(screen.getByText("启动策略"));
  expect(jump).toHaveBeenCalledWith("boot", "project");
});

it.each(["accept", "reject"])(
  "locks review during %s and renders only the resulting receipt",
  async (decision) => {
    const jump = vi.fn();
    let resolve!: (value: unknown) => void;
    const reviewMemoryCandidate = vi.fn(
      () =>
        new Promise((done) => {
          resolve = done;
        }),
    );
    useWorkspaceStore.setState({ client: { reviewMemoryCandidate } as unknown as MemCanvasApiClient });
    render(<MemoryReceiptRow candidate={candidate} zh onJump={jump} />);
    fireEvent.click(screen.getByText(/建议记住/));
    expect(screen.getByText("boot.py · 10 passed · acdc123")).toBeVisible();
    fireEvent.click(screen.getByText(decision === "accept" ? "采纳" : "忽略"));
    expect(screen.getByText("采纳")).toBeDisabled();
    expect(screen.getByText("忽略")).toBeDisabled();
    expect(reviewMemoryCandidate).toHaveBeenCalledWith("project", "candidate", {
      decision,
      expected_rev: 5,
      expected_target_hash: null,
    });
    await act(async () =>
      resolve({
        candidate:
          decision === "accept"
            ? { ...candidate, status: "accepted", snapshot_version: 4, accepted_node_id: "new" }
            : { ...candidate, status: "rejected" },
        working_rev: 6,
      }),
    );
    expect(screen.queryByText(/建议记住/)).toBeNull();
    if (decision === "accept") {
      fireEvent.click(screen.getByText(/已记住 · v4/));
      expect(jump).toHaveBeenCalledWith("new", "project");
    } else expect(screen.queryByRole("button")).toBeNull();
  },
);

it("restores the rollup and just the previously opened file on remount", async () => {
  const getTurnDiff = vi.fn().mockResolvedValue({ diff: "@@ -0,0 +1 @@\n+added" });
  useWorkspaceStore.setState({ client: { getTurnDiff } as unknown as MemCanvasApiClient });
  const files = ["boot.py", "main.py"].map((path) => ({ path, additions: 1, deletions: 0 }));
  const row = <InlineTurnDiff files={files} runId="r" zh />;
  const first = render(row);
  fireEvent.click(screen.getByText("2 个文件变更"));
  fireEvent.click(screen.getByText("boot.py"));
  await screen.findByText("added");
  first.unmount();
  render(row);
  expect(await screen.findByText("added")).toBeVisible();
  expect(screen.getByText("main.py").closest("button")).toHaveAttribute("aria-expanded", "false");
});
