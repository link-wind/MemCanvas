import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { MemCanvasApiClient } from "../../api/client";
import type { CanvasModel, CapsuleModel, NodeModel } from "../../api/types";
import { LeftSidebar } from "../../components/LeftSidebar";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { CapsuleDiffModal } from "./CapsuleDiffModal";

afterEach(() => {
  cleanup();
  useModalStore.setState(useModalStore.getInitialState(), true);
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
  useCanvasStore.setState(useCanvasStore.getInitialState(), true);
});

it("compares the mounted version with the latest using historical node and caveat titles", async () => {
  const parent: CanvasModel = {
    id: "parent", title: "Parent", description: "", working_rev: 1, latest_version: 0,
    owner_scope: "human", created_at: "", updated_at: "",
  };
  const source = { ...parent, id: "source", title: "Source canvas", latest_version: 3 };
  const node = (id: string, title: string): NodeModel => ({
    id, title, canvas_id: source.id, kind: "module", content: "", source_ref: null,
    status: "active", metadata: {},
  });
  const capsule = (version: number, nodeId: string, caveats: string[]): CapsuleModel => ({
    id: `cap-${version}`, source_canvas_id: source.id, source_version: version,
    contract: {
      purpose: "Review dependency boundaries", key_claims: [], caveats_and_assumptions: [],
      open_questions: [], exported_node_ids: [nodeId],
    },
    lint_warnings: [], system_caveat_refs: caveats, node_stats: {}, created_at: "",
  });
  const previousNode = node("old-id", "Legacy parser");
  const latestNode = node("new-id", "Streaming parser");
  const first = capsule(1, previousNode.id, ["source@v1:shared", "source@v1:legacy"]);
  const second = capsule(2, previousNode.id, []);
  const third = capsule(3, latestNode.id, ["source@v3:shared", "source@v3:limit"]);
  type CapsuleDetails = Awaited<ReturnType<MemCanvasApiClient["getCapsule"]>>;
  const getCapsule = vi.fn<MemCanvasApiClient["getCapsule"]>().mockImplementation(async (id): Promise<CapsuleDetails> =>
    id === first.id
      ? {
          capsule: first, snapshot: { nodes: [previousNode] },
          caveat_titles: { "source@v1:shared": "Keep input spans", "source@v1:legacy": "Legacy limit" },
        }
      : {
          capsule: third, snapshot: { nodes: [latestNode] },
          caveat_titles: { "source@v3:shared": "Keep input spans", "source@v3:limit": "New limit" },
        }
  );
  useWorkspaceStore.setState({
    client: { getCapsule } as unknown as MemCanvasApiClient,
    canvases: [parent, source], capsules: [first, second, third], locale: "en",
  });
  useCanvasStore.setState({
    activeCanvasId: parent.id,
    detail: {
      canvas: parent,
      nodes: [{
        ...node("mounted", "Mounted source"), canvas_id: parent.id, kind: "capsule",
        metadata: { source_canvas_id: source.id, source_version: 1, capsule_id: first.id },
      }],
      edges: [], view_states: [],
      imports: [{ target_canvas_id: parent.id, target_node_id: "mounted", capsule_id: first.id }],
      imported_capsules: { [first.id]: first },
    },
  });
  render(<><LeftSidebar /><CapsuleDiffModal /></>);
  fireEvent.click(screen.getByRole("button", { name: "Diff" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(await dialog.findByText("v1 → v3")).toBeVisible();
  expect(getCapsule.mock.calls).toEqual([[first.id], [third.id]]);
  expect(dialog.getByText("Removed · Legacy parser")).toBeVisible();
  expect(dialog.getByText("Added · Streaming parser")).toBeVisible();
  expect(dialog.getByText("Removed · Legacy limit")).toBeVisible();
  expect(dialog.getByText("Added · New limit")).toBeVisible();
  expect(dialog.getAllByText("Keep input spans")).toHaveLength(2);
});
