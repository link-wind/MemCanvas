import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { MemCanvasApiClient } from "../../api/client";
import type { CanvasDetailResponse, DriftItem, DriftReport, RepoStatusResponse } from "../../api/types";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { DriftSyncPanel } from "./DriftSyncPanel";

const canvasId = "project";
const repoRoot = "/projects/example";

const stale: DriftItem = {
  node_id: "parser",
  node_title: "Parser",
  attachment_id: "ref-parser",
  title: "Parser source",
  uri: "src/parser.ts",
  status: "stale",
  expected_sha256: "before",
  current_sha256: "after",
  line_start: 1,
  line_end: 20,
};

const missing: DriftItem = {
  ...stale,
  node_id: "reader",
  node_title: "Reader",
  attachment_id: "ref-reader",
  title: "Reader source",
  uri: "src/reader.ts",
  status: "missing",
  current_sha256: null,
};

const report: DriftReport = {
  canvas_id: canvasId,
  working_rev: 7,
  repo_bound: true,
  has_drift: true,
  stale_items: [stale],
  missing_items: [missing],
  untracked_items: [],
  impact: {
    source_node_ids: ["parser", "reader"],
    affected_node_ids: ["service", "gateway"],
    affected_edge_ids: ["edge-1", "edge-2"],
    affected_canvas_ids: ["parent"],
  },
  tracked_dirty_files: [{ path: stale.uri, status: " M" }],
  untracked_repo_changes: [{ path: "src/new-module.ts", status: "??" }],
  diff_stat: "Unstaged\n src/parser.ts | 2 +-",
  suggested_sync_prompt: "Propose changes to the affected modules and ask for approval.",
};

const status: RepoStatusResponse = {
  bound: true,
  repo: null,
  repo_root: repoRoot,
  is_git_repo: true,
  branch: "main",
  head_sha: "head",
  dirty_files: [...report.tracked_dirty_files, ...report.untracked_repo_changes],
  stale_code_ref_count: 1,
  missing_code_ref_count: 1,
};

const detail: CanvasDetailResponse = {
  canvas: {
    id: canvasId,
    title: "Project",
    working_rev: 7,
    latest_version: 0,
    description: "",
    owner_scope: "human",
    created_at: "",
    updated_at: "",
  },
  nodes: ["parser", "reader", "service", "gateway"].map((id) => ({
    id,
    canvas_id: canvasId,
    kind: "module",
    title: id,
    content: "",
    source_ref: null,
    status: "active",
    metadata: {},
  })),
  edges: [],
  imports: [],
  imported_capsules: {},
  view_states: [],
};

describe("DriftSyncPanel", () => {
  const client = {
    syncDrift: vi.fn(),
    getRepoStatus: vi.fn(),
    getCanvasDetail: vi.fn(),
    lintCanvas: vi.fn(),
  };

  afterEach(cleanup);

  beforeEach(() => {
    vi.resetAllMocks();
    client.syncDrift.mockResolvedValue(report);
    client.getRepoStatus.mockResolvedValue(status);
    useWorkspaceStore.setState({
      ...useWorkspaceStore.getInitialState(),
      client: client as unknown as MemCanvasApiClient,
      workspace: { workspace_dir: "/work", name: "Work", canvas_count: 1, capsule_count: 0, repo_root: repoRoot },
      locale: "en",
      rightSidebarOpen: false,
      pushToast: vi.fn(),
    });
    useCanvasStore.setState({ ...useCanvasStore.getInitialState(), activeCanvasId: canvasId, detail });
    useInspectorStore.setState({
      ...useInspectorStore.getInitialState(),
      permissionMode: "auto",
      rightPanelMode: "auto",
      draftMode: false,
    });
  });

  it("shows changed references, unmounted files, diff stat, and downstream impact", async () => {
    const close = vi.fn();
    render(<DriftSyncPanel canvasId={canvasId} onClose={close} />);

    await screen.findByText("Stale references");
    expect(screen.getByText("Missing references")).toBeInTheDocument();
    expect(screen.getByText(stale.uri)).toBeInTheDocument();
    expect(screen.getByText(missing.uri)).toBeInTheDocument();
    expect(screen.getByText("src/new-module.ts")).toBeInTheDocument();
    expect(screen.getByText("2 affected nodes · 1 affected canvas")).toBeInTheDocument();
    expect(screen.getByText("Diff stat").closest("details")).not.toHaveAttribute("open");

    fireEvent.click(screen.getByRole("button", { name: /Reader.*src\/reader\.ts/ }));
    expect(useCanvasStore.getState().selectedNodeId).toBe("reader");
    expect(useCanvasStore.getState().nodeFocusRequest).toEqual({ nodeId: "reader" });

    fireEvent.click(screen.getByRole("button", { name: "Highlight impact" }));
    expect(useCanvasStore.getState().impactResult).toMatchObject(report.impact);
    expect(close).toHaveBeenCalledTimes(2);
  });

  it("refreshes fingerprints at the analyzed revision and reloads canvas, lint and status", async () => {
    const refreshedReport = { ...report, working_rev: 8, stale_items: [] };
    const refreshedStatus = { ...status, stale_code_ref_count: 0 };
    const lint = { canvas_id: canvasId, stale_artifact_node_ids: [] };
    client.syncDrift
      .mockResolvedValueOnce(report)
      .mockResolvedValueOnce({
        updated_node_ids: ["parser"],
        refreshed_attachment_count: 1,
        skipped_missing: [missing],
        working_rev: 8,
      })
      .mockResolvedValueOnce(refreshedReport);
    client.getRepoStatus.mockResolvedValueOnce(status).mockResolvedValueOnce(refreshedStatus);
    client.getCanvasDetail.mockResolvedValue({ ...detail, canvas: { ...detail.canvas, working_rev: 8 } });
    client.lintCanvas.mockResolvedValue(lint);
    render(<DriftSyncPanel canvasId={canvasId} onClose={vi.fn()} />);

    await screen.findByText(stale.uri);
    const refresh = screen.getByRole("button", { name: "Refresh SHA-256" });
    fireEvent.click(refresh);

    await waitFor(() => {
      expect(screen.queryByText(stale.uri)).not.toBeInTheDocument();
      expect(screen.getByText(missing.uri)).toBeInTheDocument();
      expect(useCanvasStore.getState().detail?.canvas.working_rev).toBe(8);
    });
    expect(client.syncDrift.mock.calls).toEqual([
      [canvasId, { action: "analyze" }],
      [
        canvasId,
        {
          action: "refresh_fingerprints",
          expected_rev: 7,
          expected_hashes: { "parser:ref-parser": "after" },
          mark_verified: true,
        },
      ],
      [canvasId, { action: "analyze" }],
    ]);
    expect(client.getRepoStatus.mock.calls).toEqual([[canvasId], [canvasId]]);
    expect(useCanvasStore.getState().lintResult).toEqual(lint);
    expect(useWorkspaceStore.getState().repoStatus).toEqual(refreshedStatus);
    expect(refresh).toBeDisabled();
  });

  it("warns and re-analyzes when a reviewed file changes before confirmation", async () => {
    const lint = { canvas_id: canvasId, stale_artifact_node_ids: ["parser"] };
    client.syncDrift
      .mockResolvedValueOnce(report)
      .mockResolvedValueOnce({
        updated_node_ids: [],
        refreshed_attachment_count: 0,
        skipped_missing: [],
        hash_mismatches: [{ ...stale, current_sha256: "changed-again" }],
        working_rev: 7,
      })
      .mockResolvedValueOnce({
        ...report,
        stale_items: [{ ...stale, current_sha256: "changed-again" }],
      });
    client.getRepoStatus.mockResolvedValue(status);
    client.getCanvasDetail.mockResolvedValue(detail);
    client.lintCanvas.mockResolvedValue(lint);
    render(<DriftSyncPanel canvasId={canvasId} onClose={vi.fn()} />);

    await screen.findByText(stale.uri);
    fireEvent.click(screen.getByRole("button", { name: "Refresh SHA-256" }));

    await waitFor(() => {
      expect(useWorkspaceStore.getState().pushToast).toHaveBeenCalledWith(
        expect.stringContaining("Files changed after review"),
        "error"
      );
    });
    expect(client.syncDrift.mock.calls[1]).toEqual([
      canvasId,
      {
        action: "refresh_fingerprints",
        expected_rev: 7,
        expected_hashes: { "parser:ref-parser": "after" },
        mark_verified: true,
      },
    ]);
  });

  it.each(["bots", "canvas"] as const)("opens an agent draft in the %s inspector without running it", async (activePage) => {
    useWorkspaceStore.setState({ activePage, deskTool: activePage === "bots" ? "canvas" : null });
    const close = vi.fn();
    render(<DriftSyncPanel canvasId={canvasId} onClose={close} />);
    await screen.findByText("Stale references");
    fireEvent.click(screen.getByRole("button", { name: "Ask Agent to Sync" }));

    expect(useInspectorStore.getState()).toMatchObject({
      agentPrompt: report.suggested_sync_prompt,
      rightPanelMode: "agent",
      permissionMode: "ask",
      draftMode: true,
      agentRunning: false,
    });
    expect(useWorkspaceStore.getState()).toMatchObject({
      activePage,
      deskTool: activePage === "bots" ? "canvas" : null,
      canvasInspectorOpen: activePage === "bots",
      rightSidebarOpen: activePage === "canvas",
    });
    expect(close).toHaveBeenCalledOnce();
  });
});
