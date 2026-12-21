import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { ProjectMemoryPanel } from "./ProjectMemoryPanel";

describe("M3B ProjectMemoryPanel", () => {
  beforeEach(() => {
    useCanvasStore.setState({ focusCanvasNode: vi.fn(), refreshActiveCanvas: vi.fn() } as never);
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("renders module index, runs non-destructive refresh, drafts from selected modules, and reviews candidates", async () => {
    const onDraft = vi.fn();
    const client = {
      getCanvasModules: vi.fn().mockResolvedValue({
        canvas_id: "c1",
        working_rev: 2,
        latest_version: 1,
        repo_bound: true,
        static_refreshed: false,
        missing_info: ["static_index_deferred"],
        modules: [
          {
            id: "n1",
            kind: "module",
            title: "Boot Engine",
            purpose: "Handles sidecar startup",
            provenance: "human_decision",
            status: "active",
            entrypoints: ["src/boot.py"],
            code_refs: [],
            dependencies: [],
            linked_tasks: [],
            layout_pinned: true,
            position: { x: 100, y: 200 },
            content_hash: "h1",
          },
        ],
        inferred_candidates: [],
      }),
      refreshCanvasModules: vi.fn().mockResolvedValue({
        canvas_id: "c1",
        working_rev: 2,
        latest_version: 1,
        repo_bound: true,
        static_refreshed: true,
        missing_info: [],
        modules: [
          {
            id: "n1",
            kind: "module",
            title: "Boot Engine",
            purpose: "Handles sidecar startup",
            provenance: "human_decision",
            status: "active",
            entrypoints: ["src/boot.py"],
            code_refs: [],
            dependencies: [],
            linked_tasks: [],
            layout_pinned: true,
            position: { x: 100, y: 200 },
            content_hash: "h1",
          },
        ],
        inferred_candidates: [
          {
            module_key: "packages",
            title: "packages",
            provenance: "code_analysis",
            status: "candidate",
            file_count: 12,
            entrypoints: ["packages/app.py"],
            note: "Non-destructive",
          },
        ],
      }),
      listMemoryCandidates: vi.fn().mockResolvedValue([
        {
          id: "mc_1",
          canvas_id: "c1",
          task_id: "t1",
          item_id: "i1",
          attempt_id: "a1",
          run_id: "r1",
          kind: "decision",
          title: "Keep onedir",
          content: "291ms cold handshake",
          old_value: null,
          applicable_modules: ["n1"],
          source_run_id: "run_abc1234567",
          source_commit_sha: "abcdef1234567",
          requires_merged_sha: null,
          test_summary: "passed",
          base_working_rev: 2,
          target_node_id: null,
          target_hash: null,
          status: "pending",
          accepted_node_id: null,
          snapshot_version: null,
          current_working_rev: 2,
          created_at: "2026-12-20T00:00:00Z",
          updated_at: "2026-12-20T00:00:00Z",
        },
      ]),
      reviewMemoryCandidate: vi.fn().mockResolvedValue({ status: "accepted" }),
      compareMemoryVersion: vi.fn().mockResolvedValue({
        canvas_id: "c1",
        node_id: "n1",
        read_only: true,
        historical: { source: "canvas_snapshot", version: 1, hash: "old", title: "Boot v1", content: "v1 text" },
        current: { working_rev: 2, hash: "new", title: "Boot v2", content: "v2 text", status: "active" },
        changed: true,
      }),
    };
    useWorkspaceStore.setState({ client: client as never, pushToast: vi.fn() });

    render(<ProjectMemoryPanel canvasId="c1" zh onDraftFromModules={onDraft} />);
    await waitFor(() => expect(screen.getByText("Boot Engine")).toBeTruthy());

    // Select module & draft task from module
    fireEvent.click(screen.getByLabelText("Boot Engine"));
    fireEvent.click(screen.getByRole("button", { name: /从 1 个模块发起草案/ }));
    expect(onDraft).toHaveBeenCalledWith(["n1"]);

    // Incremental static refresh discovers candidates non-destructively
    fireEvent.click(screen.getByRole("button", { name: /增量刷新结构/ }));
    await waitFor(() => expect(screen.getByText("packages")).toBeTruthy());

    // Compare snapshot read-only
    fireEvent.click(screen.getByRole("button", { name: /对比历史版本/ }));
    await waitFor(() => expect(screen.getByTestId("memory-version-compare")).toBeTruthy());
    expect(screen.getByTestId("memory-version-compare").textContent).toContain("v1 text");

    // Review candidate: accept
    fireEvent.click(screen.getByRole("button", { name: /候选/ }));
    await waitFor(() => expect(screen.getByText("Keep onedir")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /采纳/ }));
    await waitFor(() => expect(client.reviewMemoryCandidate).toHaveBeenCalledTimes(1));
  });

  it("supports bidirectional task/module transitions and preserves canvas undo & theme isolation", () => {
    useCanvasStore.setState({
      selectedNodeId: "n1",
      canUndo: true,
    } as never);
    useWorkspaceStore.setState({ activePage: "canvas", themePreference: "light" } as never);

    // Jump from module to Bots draft
    useWorkspaceStore.getState().startDraftFromNodes(["n1"]);
    expect(useWorkspaceStore.getState().activePage).toBe("bots");
    expect(useWorkspaceStore.getState().consumePendingDraftNodes()).toEqual(["n1"]);

    // Toggle theme in collaboration desk and return to canvas
    useWorkspaceStore.getState().toggleThemeQuick();
    useWorkspaceStore.getState().setActivePage("canvas");

    // Canvas selection and undo capability stay intact
    expect(useCanvasStore.getState().selectedNodeId).toBe("n1");
    expect(useCanvasStore.getState().canUndo).toBe(true);
  });
});
