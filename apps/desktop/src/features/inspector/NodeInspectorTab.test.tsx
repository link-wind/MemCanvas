import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, type MemCanvasApiClient } from "../../api/client";
import type { CanvasDetailResponse, NodeModel } from "../../api/types";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { NodeInspectorTab } from "./NodeInspectorTab";

const detail: CanvasDetailResponse = {
  canvas: {
    id: "architecture", title: "Architecture", description: "", working_rev: 3, latest_version: 0,
    owner_scope: "human", created_at: "", updated_at: "",
  },
  nodes: ["A", "B"].map((title) => ({
    id: title, canvas_id: "architecture", kind: "module", title,
    content: `${title} original`, status: "active", source_ref: null, metadata: {},
  })),
  imports: [], imported_capsules: {}, edges: [], view_states: [],
};
const api = {
  upsertNode: vi.fn<MemCanvasApiClient["upsertNode"]>(),
  getCanvasDetail: vi.fn<MemCanvasApiClient["getCanvasDetail"]>(),
  lintCanvas: vi.fn().mockResolvedValue(null),
};

beforeEach(() => {
  vi.clearAllMocks();
  useWorkspaceStore.setState({ client: api as unknown as MemCanvasApiClient, locale: "en" });
  useCanvasStore.setState({ activeCanvasId: detail.canvas.id, detail, selectedNodeId: "A", replaySnapshot: null, loadingReplay: false });
});
afterEach(() => cleanup());

it("flushes on node switch and serializes edits without stealing the new selection", async () => {
  let finishFirstSave!: (result: { node: NodeModel; working_rev: number }) => void;
  api.upsertNode.mockReturnValueOnce(new Promise((resolve) => { finishFirstSave = resolve; }));
  const updated = { ...detail.nodes[0], title: "A changed", content: "A second edit" };
  api.upsertNode.mockResolvedValueOnce({ node: updated, working_rev: 5 });

  render(<NodeInspectorTab />);
  fireEvent.change(screen.getByLabelText("Title"), { target: { value: "A changed" } });
  act(() => useCanvasStore.getState().setSelectedNodeId("B"));
  expect(screen.getByLabelText("Title")).toHaveValue("B");
  expect(api.upsertNode).toHaveBeenCalledExactlyOnceWith("architecture", expect.objectContaining({
    expected_rev: 3, node_id: "A", title: "A changed", content: "A original",
  }));
  act(() => useCanvasStore.getState().setSelectedNodeId("A"));
  expect(screen.getByLabelText("Title")).toHaveValue("A changed");
  fireEvent.change(screen.getByLabelText("Content"), { target: { value: "A second edit" } });
  act(() => useCanvasStore.getState().setSelectedNodeId("B"));
  expect(api.upsertNode).toHaveBeenCalledTimes(1);

  await act(async () => finishFirstSave({
    node: { ...detail.nodes[0], title: "A changed" }, working_rev: 4,
  }));
  expect(api.upsertNode).toHaveBeenNthCalledWith(2, "architecture", expect.objectContaining({
    expected_rev: 4, node_id: "A", title: "A changed", content: "A second edit",
  }));
  expect(screen.getByLabelText("Title")).toHaveValue("B");
  expect(screen.getByLabelText("Content")).toHaveValue("B original");
  expect(useCanvasStore.getState().selectedNodeId).toBe("B");
});

it("keeps a conflicted draft across remount and retries only its dirty fields on the latest revision", async () => {
  const external = { ...detail.nodes[0], title: "External title" };
  api.upsertNode.mockRejectedValueOnce(new ApiError("Revision conflict", 409));
  api.getCanvasDetail.mockResolvedValue({
    ...detail, canvas: { ...detail.canvas, working_rev: 5 }, nodes: [external, detail.nodes[1]],
  });
  api.upsertNode.mockResolvedValueOnce({ node: { ...external, content: "My draft" }, working_rev: 6 });
  const first = render(<NodeInspectorTab />);
  fireEvent.change(screen.getByLabelText("Content"), { target: { value: "My draft" } });
  first.unmount();
  render(<NodeInspectorTab />);

  expect(await screen.findByRole("alert")).toHaveTextContent("Your draft is kept");
  expect(screen.getByLabelText("Content")).toHaveValue("My draft");
  expect(screen.getByRole("button", { name: "Reload saved version" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Retry save" }));
  await waitFor(() => expect(api.upsertNode).toHaveBeenNthCalledWith(2, "architecture", expect.objectContaining({
    expected_rev: 5, node_id: "A", title: "External title", content: "My draft",
  })));
  expect(await screen.findByText("Saved")).toBeVisible();
  expect(screen.getByLabelText("Title")).toHaveValue("External title");
});

it("keeps snapshot replay strictly read-only with zero write API calls", async () => {
  const detachNodeArtifact = vi.fn();
  useWorkspaceStore.setState({
    client: { ...api, detachNodeArtifact, artifactRawUrl: vi.fn((uri: string) => uri) } as unknown as MemCanvasApiClient,
    locale: "en",
  });
  const snapNode: NodeModel = {
    ...detail.nodes[0],
    title: "Historical A",
    source_ref: "doc#v1",
    attachments: [{ id: "att1", type: "url", title: "Spec", uri: "https://example.com" }],
  };
  useCanvasStore.setState({
    activeCanvasId: detail.canvas.id,
    detail,
    selectedNodeId: "A",
    replaySnapshot: {
      canvas_id: detail.canvas.id,
      version: 1,
      parent_version: null,
      commit_msg: "M0",
      created_at: "",
      nodes: [snapNode],
      edges: [],
      diff: { added_node_ids: [], modified_node_ids: [], removed_node_ids: [] },
    },
  });

  const view = render(<NodeInspectorTab />);
  expect(screen.getByLabelText("Title")).toHaveAttribute("readonly");
  expect(screen.getByDisplayValue("doc#v1")).toHaveAttribute("readonly");
  expect(screen.queryByRole("button", { name: /detach attachment/i })).toBeNull();
  expect(screen.getByRole("button", { name: /return to head to edit/i })).toBeVisible();

  // Attempt direct store mutations during replay — all must no-op cleanly
  await expect(useCanvasStore.getState().upsertNode({ kind: "module", title: "Blocked", content: "" })).resolves.toBeNull();
  await expect(useCanvasStore.getState().detachNodeArtifact("A", "att1")).resolves.toBe(false);
  await expect(useCanvasStore.getState().archiveNode("A")).resolves.toBe(false);
  await expect(
    useCanvasStore.getState().saveNodeFields(
      { workspaceDir: null, canvasId: detail.canvas.id, nodeId: "A" },
      { node: snapNode, revision: 3 },
      { title: "Mutated" }
    )
  ).rejects.toThrow(/read-only/i);

  view.unmount();
  expect(api.upsertNode).not.toHaveBeenCalled();
  expect(detachNodeArtifact).not.toHaveBeenCalled();
});
