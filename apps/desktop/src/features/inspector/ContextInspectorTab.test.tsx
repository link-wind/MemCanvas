import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { MemCanvasApiClient } from "../../api/client";
import type { CanvasDetailResponse, CompiledContextResponse } from "../../api/types";
import { TopBar } from "../../components/TopBar";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { ContextInspectorTab } from "./ContextInspectorTab";

const MOCK_DETAIL: CanvasDetailResponse = {
  canvas: {
    id: "cvs_arch",
    title: "System Architecture",
    description: "",
    working_rev: 3,
    latest_version: 1,
    owner_scope: "human",
    created_at: "2026-12-13T00:00:00Z",
    updated_at: "2026-12-13T00:00:00Z",
  },
  nodes: [
    {
      id: "n_dec",
      canvas_id: "cvs_arch",
      kind: "decision",
      title: "Use SQLite WAL",
      content: "Local-first storage.",
      source_ref: null,
      status: "active",
      progress: "verified",
      attachments: [],
      metadata: {},
    },
    {
      id: "n_art",
      canvas_id: "cvs_arch",
      kind: "artifact",
      title: "Long Benchmark Dump",
      content: "Verbose telemetry output.",
      source_ref: null,
      status: "active",
      progress: "verified",
      attachments: [],
      metadata: {},
    },
    {
      id: "capnode_1",
      canvas_id: "cvs_arch",
      kind: "capsule",
      title: "[Capsule] DB @v1",
      content: "Purpose: DB",
      source_ref: "db@v1",
      status: "active",
      progress: "verified",
      attachments: [],
      metadata: { capsule_id: "cap_db" },
    },
    {
      id: "capnode_2",
      canvas_id: "cvs_arch",
      kind: "capsule",
      title: "[Capsule] Workers @v1",
      content: "Purpose: Workers",
      source_ref: "wk@v1",
      status: "active",
      progress: "verified",
      attachments: [],
      metadata: { capsule_id: "cap_wk" },
    },
  ],
  edges: [],
  view_states: [],
  imports: [],
  imported_capsules: {},
};

const MOCK_COMPILED: CompiledContextResponse = {
  canvas_id: "cvs_arch",
  token_budget: 2400,
  estimated_tokens: 640,
  text: "# Canvas: System Architecture\n\n## Nodes\n- [DECISION] cvs_arch@HEAD:n_dec — Use SQLite WAL",
  included_refs: ["cvs_arch@HEAD:n_dec"],
  omitted_refs: ["cvs_arch@HEAD:n_art"],
  expansion_hints: [
    {
      capsule_id: "cap_db",
      capsule_node_id: "capnode_1",
      matched_terms: ["sqlite"],
      candidate_node_ids: ["n_inner"],
      reason: "matches terms [sqlite]",
    },
  ],
  warnings: [],
  report: {
    routed_canvases: [
      {
        canvas_id: "cvs_arch",
        title: "System Architecture",
        score: 1.0,
        allocated_budget: 2400,
        reason: "explicit_canvas_id",
      },
    ],
    buckets: [
      { bucket: "header_and_conflicts", tokens: 60, item_count: 1, floor_tokens: 60 },
      { bucket: "pinned", tokens: 0, item_count: 0, floor_tokens: 400 },
      { bucket: "caveats_and_conflicts", tokens: 120, item_count: 1, floor_tokens: 300 },
      { bucket: "decisions_and_modules", tokens: 320, item_count: 1, floor_tokens: 300 },
      { bucket: "capsules", tokens: 0, item_count: 0, floor_tokens: 180 },
      { bucket: "evidence_and_artifacts", tokens: 0, item_count: 0, floor_tokens: 0 },
      { bucket: "relations_and_hints", tokens: 140, item_count: 1, floor_tokens: 140 },
    ],
    node_decisions: [
      {
        node_ref: "cvs_arch@HEAD:n_dec",
        node_id: "n_dec",
        title: "Use SQLite WAL",
        kind: "decision",
        bucket: "decisions_and_modules",
        tokens: 320,
        score: 0.91,
        decision: "included",
        reason: "decision_floor_protected",
      },
      {
        node_ref: "cvs_arch@HEAD:n_art",
        node_id: "n_art",
        title: "Long Benchmark Dump",
        kind: "artifact",
        bucket: "evidence_and_artifacts",
        tokens: 1900,
        score: 0.42,
        decision: "omitted",
        reason: "token_budget_exceeded",
      },
    ],
    composition_findings: [
      {
        tier: "L2",
        code: "CONSTRAINT_KEY_CONFLICT",
        severity: "error",
        message: "Conflicting storage.write_concurrency across cap_db and cap_wk.",
        capsule_ids: ["cap_db", "cap_wk"],
        node_ids: ["capnode_1", "capnode_2"],
        details: {},
      },
    ],
    cache_hit: true,
  },
};

describe("ContextInspectorTab & TopBar composition diagnostics", () => {
  beforeEach(() => {
    const compileCanvasContext = vi.fn().mockResolvedValue(MOCK_COMPILED);
    const validateCanvasComposition = vi.fn().mockResolvedValue({
      canvas_id: "cvs_arch",
      semantic_review_enabled: true,
      finding_count: 1,
      findings: [
        {
          tier: "L3",
          code: "SEMANTIC_CONTRACT_CONFLICT",
          severity: "warning",
          message: "Implicit concurrency conflict detected by L3 review.",
          capsule_ids: ["cap_db", "cap_wk"],
          node_ids: ["capnode_1", "capnode_2"],
          details: {},
        },
      ],
    });
    const fakeClient = {
      compileCanvasContext,
      validateCanvasComposition,
    } as unknown as MemCanvasApiClient;

    useWorkspaceStore.setState({
      client: fakeClient,
      locale: "en",
      rightSidebarOpen: true,
      connectionState: "ready",
      wsConnected: true,
      workspace: {
        name: "demo",
        workspace_dir: "/tmp/demo",
        canvas_count: 1,
        capsule_count: 2,
        known_workspaces: [],
        hierarchy_edges: [],
      },
    });
    useCanvasStore.setState({
      activeCanvasId: "cvs_arch",
      detail: MOCK_DETAIL,
      activeCompileHighlight: null,
      lintResult: {
        canvas_id: "cvs_arch",
        active_node_count: 4,
        active_edge_count: 0,
        risk_edge_count: 0,
        grounded_evidence_count: 0,
        stale_artifact_node_ids: [],
        ready_to_pack: false,
        node_ids: ["n_dec", "n_art", "capnode_1", "capnode_2"],
        finding_count: 3,
        findings: [
          {
            code: "DIAMOND_VERSION_SKEW",
            severity: "warning",
            node_id: "capnode_1",
            message: "Diamond skew v1 vs v2",
          },
          {
            code: "CONSTRAINT_KEY_CONFLICT",
            severity: "error",
            node_id: "capnode_2",
            message: "Conflicting storage.write_concurrency",
          },
          {
            code: "UNSATISFIED_ASSUMPTION",
            severity: "warning",
            node_id: "capnode_2",
            message: "Missing lock_service assumption",
          },
        ],
      },
    });
    useInspectorStore.setState({
      rightPanelMode: "context",
      compileQuery: "sqlite",
      compileBudget: 2400,
      compileResult: null,
      compileCanvasId: null,
      compileWorkingRev: null,
      compileLoading: false,
      compileError: null,
      l3Findings: [],
    });
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("shows a readable capsule title in expansion hints", async () => {
    render(<ContextInspectorTab />);

    fireEvent.click(await screen.findByRole("tab", { name: "Capsules (1)" }));
    expect(screen.getByText("DB @v1", { exact: true })).toBeInTheDocument();
    expect(screen.queryByText("cap_db", { exact: true })).not.toBeInTheDocument();
  });

  it("auto-compiles, sets canvas highlight overlay, supports inline pinning, shows stale notice, and cleans up on unmount", async () => {
    const togglePin = vi.fn().mockResolvedValue(undefined);
    useCanvasStore.setState({ toggleNodePinToContext: togglePin });
    const { unmount } = render(<ContextInspectorTab />);

    await waitFor(() => {
      expect(screen.getByText("Use SQLite WAL")).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: "Copy for AI" })).toBeInTheDocument();
    expect(screen.getByText("Long Benchmark Dump")).toBeInTheDocument();
    expect(screen.getByText(/L2 · CONSTRAINT_KEY_CONFLICT/)).toBeInTheDocument();

    // Direct inline Pin action pins an omitted node and triggers refresh
    fireEvent.click(screen.getByRole("button", { name: "Pin Long Benchmark Dump to AI context" }));
    await waitFor(() => {
      expect(togglePin).toHaveBeenCalledWith("n_art");
    });

    // Canvas overlay highlight populated with included/omitted/hint node IDs
    expect(useCanvasStore.getState().activeCompileHighlight).toEqual({
      canvasId: "cvs_arch",
      includedIds: ["n_dec"],
      omittedIds: ["n_art"],
      hintCapsuleNodeIds: ["capnode_1"],
    });

    // Advancing canvas working_rev flags the preview as stale
    useCanvasStore.setState({
      detail: {
        ...MOCK_DETAIL,
        canvas: { ...MOCK_DETAIL.canvas, working_rev: 4 },
      },
    });
    expect(await screen.findByText(/Canvas updated to rev 4; preview is stale/)).toBeInTheDocument();

    // Opt-in L3 semantic review surfaces L3 findings via human-readable button
    fireEvent.click(screen.getByRole("button", { name: "Check Hidden Conflicts" }));
    expect(await screen.findByText(/L3 · SEMANTIC_CONTRACT_CONFLICT/)).toBeInTheDocument();

    // Unmounting ContextInspectorTab automatically clears canvas highlight overlay
    unmount();
    expect(useCanvasStore.getState().activeCompileHighlight).toBeNull();
  });

  it("renders localized labels for cross-capsule composition findings inside TopBar Shield popover", () => {
    useWorkspaceStore.setState({ activePage: "canvas" });
    render(<TopBar />);
    const diagBtn = screen.getByRole("button", { name: /Canvas diagnostics/i });
    fireEvent.click(diagBtn);

    expect(screen.getByText("Diamond version skew")).toBeInTheDocument();
    expect(screen.getByText("Constraint conflict")).toBeInTheDocument();
    expect(screen.getByText("Unsatisfied assumption")).toBeInTheDocument();
  });
});
