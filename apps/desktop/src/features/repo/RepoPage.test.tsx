import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MemCanvasApiClient } from "../../api/client";
import type { CanvasDetailResponse, RepoFile } from "../../api/types";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useRepoStore } from "../../stores/useRepoStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { RepoPage } from "./RepoPage";

afterEach(() => {
  cleanup();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
  useCanvasStore.setState(useCanvasStore.getInitialState(), true);
  vi.restoreAllMocks();
});

it("hides Git controls for plain folders and mounts reversed Shift selections with immediate backlinks", async () => {
  const client = new MemCanvasApiClient({ baseUrl: "http://localhost", token: "", mode: "web" });
  const file: RepoFile = {
    path: "a.py",
    uri: "/root/a.py",
    content: "A\nB\nC\n",
    node_ids: [],
    nodes: [],
    drift_status: "ok",
  };
  const linked = { ...file, node_ids: ["n"], nodes: [{ node_id: "n", title: "Module", canvas_id: "c" }] };
  vi.spyOn(client, "getGitStatus").mockResolvedValue({
    bound: true,
    is_git_repo: false,
    branch: "",
    clean: false,
    ahead: 0,
    behind: 0,
    staged: [],
    unstaged: [],
    untracked: [],
  });
  vi.spyOn(client, "getRepoFiles")
    .mockResolvedValueOnce({ bound: true, files: [file] })
    .mockResolvedValue({ bound: true, files: [linked] });
  vi.spyOn(client, "getRepoFile").mockResolvedValueOnce(file).mockResolvedValue(linked);
  useWorkspaceStore.setState({ client, locale: "en" });
  const attach = vi.fn().mockResolvedValue({ sha256: "hash" });
  useCanvasStore.setState({
    activeCanvasId: "c",
    selectedNodeId: "n",
    attachNodeArtifact: attach,
    detail: {
      canvas: { id: "c" },
      nodes: [{ id: "n", title: "Module", status: "active" }],
    } as CanvasDetailResponse,
  });
  render(<RepoPage />);
  fireEvent.click(await screen.findByRole("button", { name: "a.py" }));
  fireEvent.click(await screen.findByRole("button", { name: "Line 3" }));
  fireEvent.click(screen.getByRole("button", { name: "Line 1" }), { shiftKey: true });
  expect(screen.queryByRole("tab", { name: "Git changes" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Diff" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Attach lines" }));
  expect(attach).toHaveBeenCalledWith("n", {
    type: "code_ref",
    title: "a.py",
    uri: "/root/a.py",
    line_start: 1,
    line_end: 3,
  });
  await waitFor(() => expect(useRepoStore.getState().files[0].node_ids).toEqual(["n"]));
  expect(screen.getByText("Linked nodes · 1")).toBeVisible();
});
