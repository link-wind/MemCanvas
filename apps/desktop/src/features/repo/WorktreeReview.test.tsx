import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useRepoStore } from "../../stores/useRepoStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { GitDiffViewer } from "./CodeViewer";
import { CheckoutSession } from "./CheckoutSession";
import { loadWorktreeLayout, saveWorktreeLayout } from "./WorktreeLayout";

describe("M3A Worktree Review UI", () => {
  beforeEach(() => {
    localStorage.clear();
    useRepoStore.getState().reset();
  });

  afterEach(() => {
    cleanup();
    useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
    vi.restoreAllMocks();
  });

  it.each(["canvas_id", "session_id", "id"])("rejects an unrelated %s on a retried run lookup", async field => {
    const run = { id: "r1", canvas_id: "c1", session_id: "s1", status: "completed", final_answer: "unrelated", [field]: "other" };
    const getAgentRun = vi.fn().mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce({ run });
    useWorkspaceStore.setState({ client: { getAgentRun } as never });
    render(<CheckoutSession zh open={vi.fn()} checkout={{
      id: "wt1", canvas_id: "c1", session_id: "s1", run_id: null, initial_run_id: "r1",
      branch_name: "topic", target_branch: "main", worktree_path: "/tmp/wt1", status: "ready",
    }} />);
    fireEvent.click(await screen.findByRole("button", { name: "重试" }));
    await screen.findByText("无法核对该工作树的执行记录");
    expect(getAgentRun).toHaveBeenLastCalledWith("r1");
    expect(getAgentRun).toHaveBeenCalledTimes(2);
    expect(screen.queryByText("unrelated")).toBeNull();
  });

  it("renders unified & split diff, toggles plain-text fallback, and sends anchored line feedback", async () => {
    const sendCheckoutFeedback = vi.fn().mockResolvedValue({ event: { event_id: "e1" } });
    useWorkspaceStore.setState({
      locale: "zh",
      client: { sendCheckoutFeedback } as never,
      pushToast: vi.fn(),
    });
    useRepoStore.setState({
      checkoutId: "wt_1",
      path: "shared.py",
      checkouts: [
        {
          id: "wt_1",
          canvas_id: "c1",
          session_id: "s1",
          run_id: "r1",
          branch_name: "memcanvas/wt_1",
          target_branch: "main",
          worktree_path: "/tmp/wt_1",
          status: "ready",
          attempt_link: {
            attempt_id: "att_1",
            item_id: "item_1",
            attempt: 1,
            task_id: "task_1",
            draft_revision: 1,
          },
        },
      ],
    });

    const sampleDiff = [
      "diff --git a/shared.py b/shared.py",
      "--- a/shared.py",
      "+++ b/shared.py",
      "@@ -1,2 +1,2 @@",
      "-const oldVal = 1;",
      "+const newVal = 2;",
      " export default newVal;",
    ].join("\n");

    render(
      <GitDiffViewer
        diff={{
          is_git_repo: true,
          checkout_id: "wt_1",
          compare: "branch",
          compare_from: "aaaa1111bbbb2222",
          compare_to: "cccc3333dddd4444",
          file_kind: "text",
          content_fingerprint: "fp_1234567890abcdef1234567890",
          diff: sampleDiff,
          truncated: false,
        }}
      />,
    );

    expect(screen.getByText(/aaaa1111 → cccc3333/)).toBeTruthy();

    // Switch to side-by-side split view and back, toggle plain text fallback
    fireEvent.click(screen.getByRole("button", { name: /左右/ }));
    fireEvent.click(screen.getByRole("button", { name: /纯文本/ }));
    expect(screen.getByRole("button", { name: /离线高亮/ })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /统一/ }));

    // Select added line (+const newVal = 2;) -> line feedback composer appears
    fireEvent.click(screen.getByText(/\+const newVal = 2;/));
    const input = screen.getByLabelText("行级反馈");
    fireEvent.change(input, { target: { value: "请为 newVal 补测" } });
    fireEvent.click(screen.getByRole("button", { name: /发送行级反馈/ }));

    await waitFor(() => expect(sendCheckoutFeedback).toHaveBeenCalledTimes(1));
    expect(sendCheckoutFeedback).toHaveBeenCalledWith(
      "wt_1",
      expect.objectContaining({
        task_id: "task_1",
        attempt_id: "att_1",
        path: "shared.py",
        compare: "branch",
        side: "new",
        line_start: 1,
        line_end: 1,
        expected_fingerprint: "fp_1234567890abcdef1234567890",
        content: "请为 newVal 补测",
      }),
    );
  });

  it("isolates persisted worktree layouts between worktree A, worktree B and main", () => {
    saveWorktreeLayout("/ws", "wt_a", {
      tabs: [{ id: "file:shared.py", kind: "file", title: "shared.py", path: "shared.py" }],
      activePrimaryId: "file:shared.py",
      splitDirection: "row",
      activeSecondaryId: "session:s_a",
      ratio: 0.62,
    });
    saveWorktreeLayout("/ws", "wt_b", {
      tabs: [{ id: "diff:shared.py:branch", kind: "diff", title: "shared.py (diff)", path: "shared.py", compare: "branch" }],
      activePrimaryId: "diff:shared.py:branch",
      splitDirection: "column",
      activeSecondaryId: null,
      ratio: 0.4,
    });

    const a = loadWorktreeLayout("/ws", "wt_a");
    const b = loadWorktreeLayout("/ws", "wt_b");
    const main = loadWorktreeLayout("/ws", undefined);

    expect(a.splitDirection).toBe("row");
    expect(a.ratio).toBeCloseTo(0.62);
    expect(b.splitDirection).toBe("column");
    expect(b.tabs[0].kind).toBe("diff");
    expect(main.tabs).toEqual([]);
  });

  it("renders a 2000-line offline diff cleanly in unified, split, and plain-text fallback modes", () => {
    useWorkspaceStore.setState({ locale: "en", pushToast: vi.fn() });
    const longLines = ["@@ -1,1000 +1,1000 @@"];
    for (let i = 1; i <= 1000; i++) {
      longLines.push(`-const old_${i} = ${i}; // old`);
      longLines.push(`+const new_${i} = ${i + 1}; // new`);
    }
    const start = performance.now();
    render(
      <GitDiffViewer
        diff={{
          is_git_repo: true,
          compare: "branch",
          compare_from: "11111111",
          compare_to: "22222222",
          file_kind: "text",
          diff: longLines.join("\n"),
          truncated: false,
        }}
      />,
    );
    const unifiedMs = performance.now() - start;
    expect(unifiedMs).toBeLessThan(3000);
    fireEvent.click(screen.getByRole("button", { name: /Split/ }));
    fireEvent.click(screen.getByRole("button", { name: /Plain text/ }));
    expect(screen.getByRole("button", { name: /Highlight/ })).toBeTruthy();
  });
});
