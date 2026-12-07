import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { MemCanvasApiClient } from "../../api/client";
import type { CanvasModel, InitFromRepoResponse, RepoStatusResponse, WorkspaceInfo } from "../../api/types";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { WorkspaceModal } from "./WorkspaceModal";

const repoDir = "/projects/audio-player";
const workspace: WorkspaceInfo = { workspace_dir: "/work", name: "Work", workspaces_root: "/workspaces", canvas_count: 0, capsule_count: 0 };
const boundWorkspace = {
  ...workspace,
  repo_root: repoDir,
  repo: {
    root: repoDir,
    default_branch: "main",
    default_execution_mode: "direct",
    preferred_coding_agent: "claude",
    auto_sync_drift_after_code_run: true,
    ignored_globs: [],
  },
  bound: true,
  is_git_repo: true,
} as const;
const repoStatus: RepoStatusResponse = {
  bound: true,
  repo: { ...boundWorkspace.repo, ignored_globs: [] },
  repo_root: repoDir,
  is_git_repo: true,
  branch: "feature/player",
  head_sha: "head",
  dirty_files: [{ path: "README.md", status: " M" }],
  stale_code_ref_count: 2,
  missing_code_ref_count: 0,
};
const canvas: CanvasModel = {
  id: "player",
  title: "Player Architecture",
  description: "",
  working_rev: 1,
  latest_version: 0,
  owner_scope: "human",
  created_at: "",
  updated_at: "",
};

describe("Open Project", () => {
  const client = {
    bindRepo: vi.fn(),
    importRepo: vi.fn(),
    openWorkspace: vi.fn(),
    getRepoStatus: vi.fn(),
    initFromRepo: vi.fn(),
    getWorkspace: vi.fn(),
    listCanvases: vi.fn(),
    listCapsules: vi.fn(),
    listArtifacts: vi.fn(),
    getCanvasDetail: vi.fn(),
    listCanvasEvents: vi.fn(),
    lintCanvas: vi.fn(),
    listModels: vi.fn(),
    streamAgent: vi.fn(),
  };

  afterEach(cleanup);

  beforeEach(() => {
    vi.resetAllMocks();
    for (const list of [
      client.listCapsules, client.listArtifacts, client.listCanvasEvents,
    ]) list.mockResolvedValue([]);
    client.getRepoStatus.mockResolvedValue(repoStatus);
    client.lintCanvas.mockResolvedValue(null);
    client.listModels.mockResolvedValue({ models: [] });
    client.streamAgent.mockResolvedValue(undefined);
    useCanvasStore.setState(useCanvasStore.getInitialState(), true);
    useInspectorStore.setState(useInspectorStore.getInitialState(), true);
    useWorkspaceStore.setState({
      ...useWorkspaceStore.getInitialState(),
      workspace,
      client: client as unknown as MemCanvasApiClient,
      pushToast: vi.fn(),
      locale: "en",
    });
    useModalStore.setState(useModalStore.getInitialState(), true);
    useModalStore.getState().openWorkspaceModal(true);
  });

  it("binds a folder and initializes a canvas with the chosen options", async () => {
    client.bindRepo.mockResolvedValue(boundWorkspace);
    client.initFromRepo.mockResolvedValue({
      canvas_id: canvas.id,
      seeded_node_ids: ["module", "decision"],
    } satisfies Pick<InitFromRepoResponse, "canvas_id" | "seeded_node_ids">);
    client.getWorkspace.mockResolvedValue({ ...boundWorkspace, canvas_count: 1 });
    client.listCanvases.mockResolvedValue([canvas]);
    client.getCanvasDetail.mockResolvedValue({
      canvas, nodes: [], edges: [], imports: [], imported_capsules: {}, view_states: [],
    });
    render(<WorkspaceModal />);

    const directory = screen.getByRole("textbox", { name: "Local project folder" });
    fireEvent.change(directory, { target: { value: `  ${repoDir}  ` } });
    fireEvent.click(screen.getByRole("button", { name: "Bind folder to current project" }));

    expect(await screen.findByText(repoDir)).toBeInTheDocument();
    expect(client.bindRepo).toHaveBeenCalledWith({ repo_root: repoDir });

    const writeGuides = screen.getByRole("checkbox", { name: /Write agent guides/ });
    expect(writeGuides).not.toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Scan mode" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Scan existing project" }));
    fireEvent.change(screen.getByLabelText("Canvas title (optional)"), { target: { value: canvas.title } });
    fireEvent.click(writeGuides);
    fireEvent.click(screen.getByRole("button", { name: "Initialize Canvas" }));

    await waitFor(() => expect(useModalStore.getState().workspaceModalOpen).toBe(false));
    expect(client.initFromRepo).toHaveBeenCalledWith({
      title: canvas.title,
      mode: "existing",
      write_agent_guides: true,
    });
    expect(useWorkspaceStore.getState().canvases).toEqual([canvas]);
    expect(useCanvasStore.getState().detail?.canvas).toEqual(canvas);
    expect(useWorkspaceStore.getState().pushToast).toHaveBeenCalledWith(
      "Project canvas is ready", "success"
    );
  });

  it("unbinds the repository and removes initialization actions", async () => {
    useWorkspaceStore.setState({ workspace: { ...workspace, repo_root: repoDir }, repoStatus });
    client.bindRepo.mockResolvedValue({ ...workspace, repo_root: null, repo: null, bound: false, is_git_repo: false });
    client.getRepoStatus.mockResolvedValue({
      ...repoStatus,
      bound: false,
      repo: null,
      repo_root: null,
      branch: "",
      dirty_files: [],
    });
    render(<WorkspaceModal />);

    fireEvent.click(screen.getByRole("button", { name: "Unbind" }));

    await waitFor(() => {
      expect(screen.queryByRole("button", { name: "Initialize Canvas" })).not.toBeInTheDocument();
      expect(screen.getByRole("textbox", { name: "Local project folder" })).toHaveValue("");
    });
    expect(client.bindRepo).toHaveBeenCalledWith({ repo_root: null });
  });

  it("updates the repo tab and the active canvas lint after an external binding event", async () => {
    const lint = { canvas_id: canvas.id, stale_artifact_node_ids: ["parser"] };
    useCanvasStore.setState({ activeCanvasId: canvas.id });
    client.getWorkspace.mockResolvedValue(boundWorkspace);
    client.listCanvases.mockResolvedValue([canvas]);
    client.lintCanvas.mockResolvedValue(lint);
    render(<WorkspaceModal />);

    useCanvasStore.getState().handleServerEvent({ event_type: "workspace.repo_updated" });

    expect(await screen.findByText(repoDir)).toBeInTheDocument();
    expect(client.getRepoStatus).toHaveBeenCalledWith(canvas.id);
    expect(useCanvasStore.getState().lintResult).toEqual(lint);
    expect(screen.getByRole("button", { name: "Initialize Canvas" })).toBeInTheDocument();
  });

  it("imports an existing project into .memcanvas/ and auto-runs AI analysis when a provider is configured", async () => {
    const importedWs: WorkspaceInfo = {
      workspace_dir: `${repoDir}/.memcanvas`,
      name: "audio-player",
      canvas_count: 1,
      capsule_count: 0,
      repo_root: repoDir,
    };
    client.importRepo.mockResolvedValue({
      ...importedWs,
      init: {
        canvas_id: canvas.id,
        canvas,
        working_rev: 1,
        effective_mode: "existing",
        repo_root: repoDir,
        seeded_node_ids: ["root", "src_api", "src_auth"],
        written_guides: [],
        suggested_onboarding_prompt: "Deep onboard audio-player modules.",
      },
    });
    client.getWorkspace.mockResolvedValue(importedWs);
    client.listCanvases.mockResolvedValue([canvas]);
    client.getCanvasDetail.mockResolvedValue({
      canvas, nodes: [], edges: [], imports: [], imported_capsules: {}, view_states: [],
    });
    useWorkspaceStore.setState({
      providers: [
        {
          name: "anthropic",
          adapter: "anthropic",
          base_url: "https://api.anthropic.com",
          configured: true,
          source: "builtin",
          has_override_key: true,
        },
      ],
      selectedProvider: "anthropic",
      models: [
        {
          id: "claude-sonnet-4-5",
          display_name: "Claude Sonnet 4.5",
          tool_call: true,
          reasoning: true,
          reasoning_levels: [],
        },
      ],
    });

    useModalStore.getState().openWorkspaceModal();
    const { container } = render(<WorkspaceModal />);

    // Guard against WebKit/WKWebView collapsing `flex: 1 1 0%` dialog bodies to 0px height.
    const dialogBody = container.querySelector("dialog.mc-dialog > div.overflow-y-auto");
    expect(dialogBody).not.toBeNull();
    expect(dialogBody?.className).toContain("flex-auto");
    expect(dialogBody?.className).toContain("min-h-0");
    expect(dialogBody?.className).not.toMatch(/\bflex-1\b/);

    fireEvent.change(screen.getByLabelText("Local project folder"), { target: { value: repoDir } });
    fireEvent.click(screen.getByRole("button", { name: "Open Project" }));

    await waitFor(() => expect(useModalStore.getState().workspaceModalOpen).toBe(false));
    expect(client.importRepo).toHaveBeenCalledWith({
      repo_root: repoDir,
      workspace_strategy: "in_repo",
      mode: "auto",
      write_agent_guides: false,
    });
    expect(useCanvasStore.getState().detail?.canvas).toEqual(canvas);
    await waitFor(() => expect(client.streamAgent).toHaveBeenCalledTimes(1));
    expect(client.streamAgent).toHaveBeenCalledWith(
      canvas.id,
      expect.objectContaining({
        prompt: "Deep onboard audio-player modules.",
        provider: "anthropic",
        model: "claude-sonnet-4-5",
        permission_mode: "ask",
        max_steps: 32,
      }),
      expect.any(Function),
      expect.any(AbortSignal),
    );
  });

  it("guides user to configure AI and falls back to prefilled prompt when no provider key is set", async () => {
    const importedWs: WorkspaceInfo = {
      workspace_dir: `${repoDir}/.memcanvas`,
      name: "audio-player",
      canvas_count: 1,
      capsule_count: 0,
      repo_root: repoDir,
    };
    client.importRepo.mockResolvedValue({
      ...importedWs,
      init: {
        canvas_id: canvas.id,
        canvas,
        working_rev: 1,
        effective_mode: "existing",
        repo_root: repoDir,
        seeded_node_ids: ["root", "src_api"],
        written_guides: [],
        suggested_onboarding_prompt: "Deep onboard audio-player modules.",
      },
    });
    client.getWorkspace.mockResolvedValue(importedWs);
    client.listCanvases.mockResolvedValue([canvas]);
    client.getCanvasDetail.mockResolvedValue({
      canvas, nodes: [], edges: [], imports: [], imported_capsules: {}, view_states: [],
    });

    useModalStore.getState().openWorkspaceModal();
    render(<WorkspaceModal />);

    fireEvent.click(screen.getByText("Advanced", { selector: "summary" }));
    expect(screen.getByRole("button", { name: "Configure models" })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Local project folder"), { target: { value: repoDir } });
    fireEvent.click(screen.getByRole("button", { name: "Open Project" }));

    await waitFor(() => expect(useModalStore.getState().workspaceModalOpen).toBe(false));
    expect(client.streamAgent).not.toHaveBeenCalled();
    expect(useInspectorStore.getState().agentPrompt).toBe("Deep onboard audio-player modules.");
    expect(useWorkspaceStore.getState().rightSidebarOpen).toBe(true);
  });

  it("reopens an existing project without importing or scanning it again", async () => {
    const existing = { ...workspace, workspace_dir: `${repoDir}/.memcanvas`, name: "Audio Player" };
    useWorkspaceStore.setState({ workspace: { ...workspace, known_workspaces: [existing] } });
    client.openWorkspace.mockResolvedValue(existing);
    client.getWorkspace.mockResolvedValue(existing);
    client.listCanvases.mockResolvedValue([canvas]);
    client.getCanvasDetail.mockResolvedValue({ canvas, nodes: [], edges: [] });
    render(<WorkspaceModal />);

    fireEvent.change(screen.getByLabelText("Local project folder"), { target: { value: repoDir } });
    fireEvent.click(screen.getByRole("button", { name: "Open Project" }));
    await waitFor(() => expect(useModalStore.getState().workspaceModalOpen).toBe(false));
    expect(client.openWorkspace).toHaveBeenCalledWith(existing.workspace_dir);
    expect(client.importRepo).not.toHaveBeenCalled();
  });

  it("creates a blank project without a source folder", async () => {
    const created = { ...workspace, workspace_dir: "/workspaces/Ideas", name: "Ideas" };
    client.openWorkspace.mockResolvedValue(created);
    client.getWorkspace.mockResolvedValue(created);
    client.listCanvases.mockResolvedValue([]);
    render(<WorkspaceModal />);

    fireEvent.click(screen.getByText("New Blank Project", { selector: "summary" }));
    fireEvent.change(screen.getByLabelText("Project name"), { target: { value: "Ideas" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(useModalStore.getState().workspaceModalOpen).toBe(false));
    expect(client.openWorkspace).toHaveBeenCalledWith(created.workspace_dir);
    expect(client.importRepo).not.toHaveBeenCalled();
  });
});
