import { afterEach, expect, it, vi } from "vitest";
import { ApiError, MemCanvasApiClient } from "../api/client";
import type { CanvasModel, RepoFile } from "../api/types";
import { useRepoStore } from "./useRepoStore";
import { useWorkspaceStore } from "./useWorkspaceStore";

const repo = useRepoStore.getState;
const createClient = () => new MemCanvasApiClient({ baseUrl: "http://localhost", token: "", mode: "web" });
const workspace = { workspace_dir: "A", name: "A", canvas_count: 0, capsule_count: 0 };
afterEach(() => {
  repo().reset();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
  vi.restoreAllMocks();
  localStorage.clear();
});

it.each(["client", "workspace", "selection"])(
  "discards stale responses after changing %s",
  async (change) => {
    const client = createClient();
    useWorkspaceStore.setState({ workspace, client });
    let finish!: (f: RepoFile) => void;
    vi.spyOn(client, "getRepoFile").mockReturnValue(
      new Promise((resolve) => {
        finish = resolve;
      }),
    );
    const request = useWorkspaceStore.getState().openRepoFile("old");
    if (change === "client") useWorkspaceStore.setState({ client: createClient() });
    if (change === "workspace")
      useWorkspaceStore.setState({ workspace: { ...workspace, workspace_dir: "B" } });
    if (change === "selection") {
      vi.spyOn(client, "getGitDiff").mockResolvedValue({ diff: "new", is_git_repo: true, truncated: false });
      await useWorkspaceStore.getState().openRepoDiff("new");
    }
    finish({ path: "old", content: "old", uri: "/old", node_ids: [], nodes: [], drift_status: "ok" });
    await request;
    expect(repo().file).toBeUndefined();
    if (change === "selection") expect(repo().diff?.diff).toBe("new");
  },
);

it("defaults to Bot Home, supports reversible Canvas fallback, and restores pages separately for each workspace", async () => {
  const client = createClient();
  useWorkspaceStore.setState({ client, refreshRepoStatus: vi.fn(), refreshCodingAgents: vi.fn() });
  const info = vi.spyOn(client, "getWorkspace").mockResolvedValue(workspace);
  vi.spyOn(client, "listCanvases").mockResolvedValue([]);
  vi.spyOn(client, "listCapsules").mockResolvedValue([]);
  vi.spyOn(client, "listArtifacts").mockResolvedValue([]);
  const state = useWorkspaceStore.getState;
  await state().refreshWorkspaceLists();
  expect(state().activePage).toBe("bots");
  state().openAgentsSession("s");
  info.mockResolvedValueOnce({ ...workspace, workspace_dir: "B" });
  await state().refreshWorkspaceLists();
  expect(state().activePage).toBe("bots");
  await state().refreshWorkspaceLists();
  expect(state().activePage).toBe("agents");

  // Reversible fallback to Canvas for newly opened workspaces
  state().setDefaultEntryPage("canvas");
  info.mockResolvedValueOnce({ ...workspace, workspace_dir: "C" });
  await state().refreshWorkspaceLists();
  expect(state().activePage).toBe("canvas");

  // Explicit deep links always override default entry
  state().setDefaultEntryPage("bots");
  state().focusCanvasNode("n_legacy");
  expect(state().activePage).toBe("canvas");
});

it.each(["agents", "files", "canvas"])("restores %s inside the desk until explicitly closed", async page => {
  const client = createClient();
  const state = useWorkspaceStore.getState;
  useWorkspaceStore.setState({ client, refreshRepoStatus: vi.fn(), refreshCodingAgents: vi.fn(),
    activeSessionId: "old", pendingDeskSession: { id: "old", canvasId: "other" } });
  const info = vi.spyOn(client, "getWorkspace").mockResolvedValue(workspace);
  vi.spyOn(client, "listCanvases").mockResolvedValue([{ id: "c" } as CanvasModel]);
  vi.spyOn(client, "listCapsules").mockResolvedValue([]);
  vi.spyOn(client, "listArtifacts").mockResolvedValue([]);
  localStorage.setItem("mc:page:A", page);
  await state().refreshWorkspaceLists();
  expect(state()).toMatchObject({
    activePage: "bots", activeSessionId: null, pendingDeskSession: null,
    sessionDirectoryOpen: page === "agents", deskTool: page === "agents" ? null : page,
  });
  if (page === "agents") state().setSessionDirectoryOpen(false);
  else state().showDeskTool(null);
  expect(localStorage.getItem("mc:page:A")).toBe("bots");

  state().setDefaultEntryPage("canvas");
  localStorage.setItem("mc:page:B", page);
  info.mockResolvedValueOnce({ ...workspace, workspace_dir: "B" });
  await state().refreshWorkspaceLists();
  expect(state()).toMatchObject({ activePage: page, deskTool: null, sessionDirectoryOpen: false });
});

it("keeps a matching preflight denial during refresh and drops stale decisions", async () => {
  const client = createClient();
  useWorkspaceStore.setState({ client, workspace });
  const item = {
    id: "wt", canvas_id: "c", session_id: "s", run_id: "r", status: "ready" as const,
    branch_name: "topic", target_branch: "main", worktree_path: "/tmp/wt", head_sha: "source", dirty: true,
  };
  const root = {
    bound: true, is_git_repo: true, branch: "main", head_sha: "target", clean: true, ahead: 0, behind: 0,
    staged: [], unstaged: [], untracked: [],
  };
  vi.spyOn(client, "getGitStatus").mockImplementation(async id => id
    ? { ...root, head_sha: item.head_sha, branch: item.branch_name, clean: !item.dirty }
    : { ...root });
  vi.spyOn(client, "listCheckouts").mockImplementation(async () => [{ ...item }]);
  vi.spyOn(client, "getRepoFiles").mockResolvedValue({ bound: true, files: [] });
  const denied = {
    checkout_id: item.id, branch_name: item.branch_name, target_branch: root.branch, base_sha: "base",
    source_sha: item.head_sha, target_sha: root.head_sha, candidate_verified: false, diverged: false,
    clean_merge_preview: false, can_fast_forward: false, next_steps: [],
    reasons: [{ code: "dirty_worktree", message: "Worktree has uncommitted changes." }],
  };
  const allowed = { ...denied, can_fast_forward: true, reasons: [] };
  useRepoStore.setState({ checkoutId: item.id });
  const refresh = repo().refresh();
  useRepoStore.setState({ preflight: denied });
  await refresh;
  expect(repo().preflight).toEqual(denied);
  item.dirty = false;
  await repo().refresh();
  expect(repo().preflight).toBeUndefined();
  useRepoStore.setState({ preflight: allowed });
  await repo().refresh();
  expect(repo().preflight).toEqual(allowed);
  root.clean = false;
  await repo().refresh();
  expect(repo().preflight).toBeUndefined();
  root.clean = true;
  root.head_sha = "updated";
  useRepoStore.setState({ preflight: allowed });
  await repo().refresh();
  expect(repo().preflight).toBeUndefined();
});

it("keeps source and diff scoped, reports merge errors and requires explicit forced discard", async () => {
  const client = createClient();
  const refreshRepoStatus = vi.fn();
  useWorkspaceStore.setState({ client, workspace, refreshRepoStatus });
  const checkout = {
    id: "wt",
    canvas_id: "c",
    session_id: "s",
    run_id: "r",
    status: "ready" as const,
    branch_name: "memcanvas/wt",
    target_branch: "main",
    worktree_path: "/workspace/checkouts/wt",
  };
  vi.spyOn(client, "getGitStatus").mockResolvedValue({
    bound: true,
    is_git_repo: true,
    branch: "main",
    ahead: 0,
    behind: 0,
    clean: true,
    staged: [],
    unstaged: [],
    untracked: [],
  });
  vi.spyOn(client, "getRepoFiles").mockResolvedValue({ bound: true, files: [] });
  const list = vi.spyOn(client, "listCheckouts").mockResolvedValue([checkout]);
  const diff = { diff: "+candidate", truncated: false, is_git_repo: true };
  const full = vi.spyOn(client, "getCheckoutDiff").mockResolvedValue(diff);
  const single = vi.spyOn(client, "getGitDiff").mockResolvedValue(diff);
  const source = vi.spyOn(client, "getRepoFile").mockResolvedValue({
    path: "source",
    content: "candidate",
    uri: "/wt/source",
    nodes: [],
    node_ids: [],
    drift_status: "stale",
  });
  await repo().refresh();
  expect(repo().checkouts).toEqual([checkout]);
  repo().selectCheckout("wt");
  await repo().openDiff();
  expect(full).toHaveBeenCalledWith("wt");
  expect(repo().diff).toEqual(diff);
  await repo().openFile("source");
  expect(source).toHaveBeenCalledWith("source", undefined, "wt");
  await repo().openDiff("source");
  expect(single).toHaveBeenCalledWith("source", false, "wt");
  vi.spyOn(client, "preflightCheckout").mockResolvedValue({
    ...checkout, checkout_id: "wt", base_sha: "base", source_sha: "src", target_sha: "target",
    candidate_verified: false, diverged: false, clean_merge_preview: true,
    can_fast_forward: true, reasons: [], next_steps: [],
  });
  const merge = vi
    .spyOn(client, "mergeCheckout")
    .mockRejectedValueOnce(new ApiError("Commit or stash", 409, { reason: "dirty_target", files: ["src"] }))
    .mockResolvedValue({ status: "merged", drift_report: { error: "Drift read failed" } });
  await repo().changeCheckout("merge");
  expect(repo().error).toContain("Commit or stash · src");
  expect(repo().diff).toEqual(diff);
  list.mockResolvedValue([{ ...checkout, status: "merged" }]);
  await repo().changeCheckout("merge");
  expect(merge).toHaveBeenCalledWith("wt", { expected_source_sha: "src", expected_target_sha: "target" });
  expect(repo().checkouts[0].status).toBe("merged");
  expect(refreshRepoStatus).toHaveBeenCalled();
  const discard = vi
    .spyOn(client, "discardCheckout")
    .mockRejectedValueOnce(new ApiError("dirty", 409, { reason: "dirty_worktree", files: ["local"] }))
    .mockResolvedValue({ status: "discarded" });
  await repo().changeCheckout("discard");
  expect(discard).toHaveBeenCalledExactlyOnceWith("wt", false);
  expect(repo().discardFiles).toEqual(["local"]);
  expect(repo().checkoutId).toBe("wt");
  list.mockResolvedValue([]);
  await repo().changeCheckout("discard", true);
  expect(discard).toHaveBeenLastCalledWith("wt", true);
  expect(repo().checkoutId).toBeUndefined();
  expect(repo().diff).toBeUndefined();
  await vi.waitFor(() => expect(repo().checkouts).toEqual([]));
});
