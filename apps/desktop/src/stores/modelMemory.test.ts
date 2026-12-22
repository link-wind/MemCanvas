import { afterEach, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../api/client";
import { readMemory } from "./modelMemory";
import { useWorkspaceStore } from "./useWorkspaceStore";

const state = useWorkspaceStore.getState;
const key = "mc:lastModelChoice:v1";
const workspace = { workspace_dir: "/abc", project_id: "A", name: "A", canvas_count: 0, capsule_count: 0 };

afterEach(() => {
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
  localStorage.clear();
});

it("recovers a synchronous cache without leaking models to a second project", () => {
  localStorage.setItem(key, "{");
  expect(readMemory().lastUsedAgent).toBeNull();
  useWorkspaceStore.setState({ workspace, client: null });
  state().rememberModelChoice({ executor: "codex", model: " gpt ", reasoning_effort: "high" });
  state().rememberModelChoice({ executor: "codex", model: " ", reasoning_effort: null });
  const memory = { lastUsedAgent: "codex", lastUsedModels: { codex: "gpt" }, lastUsedEfforts: { codex: "high" } };
  expect(state()).toMatchObject(memory);
  expect(readMemory()).toEqual(memory);
  expect(readMemory({ ...workspace, project_id: "B" }).lastUsedModels).toEqual({});
});

it("merges per-agent preferences and protects a newer choice from an older GET", async () => {
  const getCodingPreferences = vi.fn().mockResolvedValue({
    last_used_agent: "claude", last_used_models: { claude: "opus" }, last_used_efforts: { claude: "max" },
  });
  const client = {
    getCodingPreferences, getWorkspace: async () => workspace, listCanvases: async () => [],
    listCapsules: async () => [], listArtifacts: async () => [],
    updateCodingPreferences() { throw Error("offline"); },
  } as unknown as MemCanvasApiClient;
  localStorage.setItem(key, JSON.stringify({ lastUsedAgent: "codex", lastUsedModels: { codex: "gpt" } }));
  useWorkspaceStore.setState({ client, refreshCodingAgents: vi.fn(), refreshRepoStatus: vi.fn() });
  await state().refreshWorkspaceLists(client);
  expect(state()).toMatchObject({ lastUsedAgent: "claude", lastUsedModels: { claude: "opus", codex: "gpt" } });
  const pending = state().refreshWorkspaceLists(client);
  state().rememberModelChoice({ executor: "claude", model: "sonnet", reasoning_effort: "low" });
  await pending;
  expect(readMemory()).toMatchObject({
    lastUsedAgent: "claude", lastUsedModels: { claude: "sonnet", codex: "gpt" }, lastUsedEfforts: { claude: "low" },
  });
});
