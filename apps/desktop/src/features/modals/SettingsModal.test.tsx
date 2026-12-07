import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MemCanvasApiClient } from "../../api/client";
import type { CanvasModel, CodingPreferences, ProviderInfo, SaveSkillRequest, SkillTemplateModel, WorkspaceInfo } from "../../api/types";
import { getSecret, getServerConnection, isTauriRuntime, setSecret } from "../../platform/bridge";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { SettingsModal } from "./SettingsModal";

vi.mock("../../platform/bridge", () => ({
  getSecret: vi.fn(),
  getServerConnection: vi.fn(),
  isTauriRuntime: vi.fn(),
  setSecret: vi.fn(),
}));

const workspace: WorkspaceInfo = { workspace_dir: "/project", name: "Project", canvas_count: 1, capsule_count: 0 };
const provider: ProviderInfo = {
  name: "openai", base_url: "https://example.com/v1", configured: false, source: "builtin", has_override_key: false,
};
const builtinSkill: SkillTemplateModel = {
  id: "plan", name: "Plan", description: "Built-in playbook", prompt_guidance: "Plan the task", source: "builtin",
};
const preferences: CodingPreferences = {
  preferred_coding_agent: "claude", default_execution_mode: "direct",
  auto_sync_drift_after_code_run: true, cli_overrides: {},
};
const root: CanvasModel = {
  id: "root", title: "Root canvas", description: "", working_rev: 1, latest_version: 0,
  owner_scope: "human", created_at: "", updated_at: "",
};
const connection = { baseUrl: "http://localhost:8765", token: "session-token", mode: "tauri" } as const;

function change(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

describe("Phase 3 SettingsModal", () => {
  const api = {
    configureProvider: vi.fn(),
    pingProvider: vi.fn(),
    listProviders: vi.fn(),
    listModels: vi.fn(),
    getWorkspaceMemory: vi.fn(),
    updateWorkspaceMemory: vi.fn(),
    listSkills: vi.fn(),
    saveSkill: vi.fn(),
    deleteSkill: vi.fn(),
    getCodingPreferences: vi.fn(),
    updateCodingPreferences: vi.fn(),
    listCodingAgents: vi.fn(),
    exportCanvas: vi.fn(),
    downloadWorkspaceBackup: vi.fn(),
    restoreWorkspaceBackup: vi.fn(),
    getWorkspace: vi.fn(),
    listCanvases: vi.fn(),
    listCapsules: vi.fn(),
    listDocuments: vi.fn(),
    listArtifacts: vi.fn(),
    listWorktrees: vi.fn(),
    getRepoStatus: vi.fn(),
    getCanvasDetail: vi.fn(),
    listCanvasEvents: vi.fn(),
    lintCanvas: vi.fn(),
  };
  const pushToast = vi.fn();

  beforeEach(async () => {
    vi.resetAllMocks();
    for (const list of [api.listCapsules, api.listDocuments, api.listArtifacts, api.listCanvasEvents]) {
      list.mockResolvedValue([]);
    }
    api.listWorktrees.mockResolvedValue({ worktrees: [] });
    api.listProviders.mockResolvedValue({ default_provider: "openai", providers: [provider] });
    api.listModels.mockResolvedValue({ models: [] });
    api.listSkills.mockResolvedValue([builtinSkill]);
    api.listCodingAgents.mockResolvedValue({ agents: [], ...preferences });
    api.getRepoStatus.mockResolvedValue(null);
    api.lintCanvas.mockResolvedValue(null);
    useWorkspaceStore.setState({
      ...useWorkspaceStore.getInitialState(),
      client: api as unknown as MemCanvasApiClient,
      workspace, providers: [provider], selectedProvider: "openai", locale: "en", pushToast,
      skills: [builtinSkill],
    });
    await useCanvasStore.getState().reset();
    useModalStore.setState(useModalStore.getInitialState(), true);
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("adds an endpoint, saves the secret to Keychain, pings, and clears the override", async () => {
    vi.mocked(isTauriRuntime).mockReturnValue(true);
    const custom: ProviderInfo = {
      name: "local", base_url: "http://localhost:8000/v1", source: "custom", configured: true, has_override_key: true,
    };
    api.configureProvider.mockResolvedValue(custom);
    api.listProviders.mockResolvedValue({ default_provider: "openai", providers: [provider, custom] });
    api.pingProvider.mockResolvedValue({ ok: true, latency_ms: 32, model_count: 2 });
    useModalStore.getState().openSettingsModal();
    render(<SettingsModal />);
    fireEvent.click(screen.getByRole("button", { name: "Choose provider" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: /Add custom provider/ }));
    change("Provider name", "local");
    change("API base URL", custom.base_url);
    expect(screen.getByLabelText("New API key")).toHaveAttribute("type", "password");
    change("New API key", "example-key");
    fireEvent.click(screen.getByRole("checkbox", { name: /Save non-secret endpoint/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save provider" }));

    await waitFor(() => expect(screen.getByRole("button", { name: "Choose provider" })).toHaveTextContent("local"));
    expect(api.configureProvider).toHaveBeenCalledWith({
      name: "local", adapter: "openai_compat", base_url: custom.base_url, api_key: "example-key", persist: true,
    });
    expect(setSecret).toHaveBeenCalledWith("provider_api_key:local", "example-key");
    expect(screen.getByLabelText("New API key")).toHaveValue("");

    fireEvent.click(screen.getByRole("button", { name: "Test connection" }));
    expect(await screen.findByText("32 ms · 2 models")).toBeInTheDocument();
    expect(api.pingProvider).toHaveBeenCalledWith({ provider: "local" });

    api.listProviders.mockResolvedValue({
      default_provider: "openai",
      providers: [provider, { ...custom, configured: false, has_override_key: false }],
    });
    fireEvent.click(screen.getByRole("button", { name: "Clear override key" }));
    expect(await screen.findByText("Override key cleared")).toBeInTheDocument();
    expect(api.configureProvider).toHaveBeenLastCalledWith({
      name: "local", adapter: undefined, base_url: undefined, clear_api_key: true, persist: false,
    });
    expect(setSecret).toHaveBeenLastCalledWith("provider_api_key:local", "");
  });

  it("configures a native Anthropic provider adapter with Prompt Caching", async () => {
    vi.mocked(isTauriRuntime).mockReturnValue(false);
    const ant: ProviderInfo = {
      name: "claude-direct",
      adapter: "anthropic",
      base_url: "https://api.anthropic.com/v1",
      source: "custom",
      configured: true,
      has_override_key: true,
    };
    api.configureProvider.mockResolvedValue(ant);
    api.listProviders.mockResolvedValue({ default_provider: "openai", providers: [provider, ant] });
    useModalStore.getState().openSettingsModal();
    render(<SettingsModal />);
    fireEvent.click(screen.getByRole("button", { name: "Choose provider" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: /Add custom provider/ }));
    change("Provider name", "claude-direct");
    fireEvent.click(screen.getByRole("button", { name: "Protocol adapter" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: /Anthropic Native/ }));
    change("API base URL", ant.base_url);
    change("New API key", "sk-ant-demo");
    fireEvent.click(screen.getByRole("button", { name: "Save provider" }));

    await waitFor(() =>
      expect(api.configureProvider).toHaveBeenCalledWith({
        name: "claude-direct",
        adapter: "anthropic",
        base_url: ant.base_url,
        api_key: "sk-ant-demo",
        persist: false,
      })
    );
  });

  it("hydrates missing sidecar overrides at Tauri bootstrap and tolerates Keychain errors", async () => {
    vi.mocked(getServerConnection).mockResolvedValue(connection);
    vi.mocked(isTauriRuntime).mockReturnValue(true);
    vi.mocked(getSecret).mockImplementation(async (key) => {
      if (key.endsWith("locked")) throw new Error("Keychain locked");
      return "stored-key";
    });
    const existing = { ...provider, name: "loaded", has_override_key: true };
    const locked = { ...provider, name: "locked" };
    const updated = { ...provider, configured: true, has_override_key: true };
    let configured = false;
    const fetchMock = vi.fn(async (input: string, init?: RequestInit) => {
      const path = new URL(input).pathname;
      switch (path) {
        case "/api/workspace": return Response.json(workspace);
        case "/api/providers":
          return Response.json({ default_provider: "openai", providers: [configured ? updated : provider, existing, locked] });
        case "/api/providers/config":
          expect(JSON.parse(String(init?.body))).toEqual({ name: "openai", api_key: "stored-key", persist: false });
          configured = true;
          return Response.json(updated);
        case "/api/models":
          expect(configured).toBe(true);
          return Response.json({ models: [{ id: "private-model" }] });
        case "/api/workspace/worktrees": return Response.json({ worktrees: [] });
        case "/api/coding-agents": return Response.json({ agents: [], ...preferences });
        default: return Response.json([]);
      }
    });
    vi.stubGlobal("fetch", fetchMock);
    await useWorkspaceStore.getState().bootstrap();
    await waitFor(() => expect(useWorkspaceStore.getState().models).toEqual([{ id: "private-model" }]));
    expect(useWorkspaceStore.getState().providers[0]).toEqual(updated);
    expect(getSecret).toHaveBeenCalledWith("provider_api_key:openai");
    expect(getSecret).not.toHaveBeenCalledWith("provider_api_key:loaded");
    expect(setSecret).not.toHaveBeenCalled();
    expect(pushToast).not.toHaveBeenCalled();
  });

  it("saves MEMORY.md and creates, edits, and deletes a workspace skill", async () => {
    api.getWorkspaceMemory.mockResolvedValue({ content: "# Existing", exists: true });
    api.updateWorkspaceMemory.mockResolvedValue({ content: "# Updated", path: "/project/MEMORY.md", bytes: 9 });
    let workspaceSkill: SkillTemplateModel | undefined;
    api.listSkills.mockImplementation(async () => workspaceSkill ? [builtinSkill, workspaceSkill] : [builtinSkill]);
    api.saveSkill.mockImplementation(async (draft: SaveSkillRequest) => {
      workspaceSkill = {
        id: "ws:review", name: draft.name, description: draft.description ?? "",
        prompt_guidance: draft.prompt_guidance, source: "workspace",
      };
      return workspaceSkill;
    });
    api.deleteSkill.mockImplementation(async () => {
      workspaceSkill = undefined;
      return { id: "ws:review", deleted: true };
    });
    useModalStore.getState().openSettingsModal("memory");
    render(<SettingsModal />);
    await screen.findByDisplayValue("# Existing");
    change("MEMORY.md", "# Updated");
    fireEvent.click(screen.getByRole("button", { name: "Save memory" }));
    expect(await screen.findByText("Saved 9 bytes")).toBeInTheDocument();
    expect(api.updateWorkspaceMemory).toHaveBeenCalledWith("# Updated");

    fireEvent.click(screen.getByRole("button", { name: "New skill" }));
    change("Skill name", "Review");
    change("Prompt guidance", "Check the diff");
    fireEvent.click(screen.getByRole("button", { name: "Save skill" }));
    expect(await screen.findByText("Review")).toBeInTheDocument();
    expect(useWorkspaceStore.getState().skills.map((skill) => skill.id)).toEqual(["plan", "ws:review"]);

    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    change("Skill name", "Review edited");
    fireEvent.click(screen.getByRole("button", { name: "Save skill" }));
    expect(await screen.findByText("Review edited")).toBeInTheDocument();
    expect(api.saveSkill).toHaveBeenLastCalledWith(expect.objectContaining({ slug: "review" }));

    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(screen.queryByText("Review edited")).not.toBeInTheDocument());
    expect(api.deleteSkill).toHaveBeenCalledWith("ws:review");
    expect(useWorkspaceStore.getState().skills).toEqual([builtinSkill]);
  });

  it("saves defaults and probes the configured coding executables again", async () => {
    useWorkspaceStore.setState({
      codingAgents: [{
        id: "claude", name: "Claude Code", available: true, executable: "claude", version: null,
        supports_stream_json: true, supports_resume: true, supports_acp: false, description: "",
      }],
      preferredCodingAgent: "claude",
    });
    api.getCodingPreferences.mockResolvedValue(preferences);
    api.updateCodingPreferences.mockImplementation(async (draft: CodingPreferences) => draft);
    api.listCodingAgents.mockResolvedValue({
      agents: [{ id: "codex", available: true, version: "codex 1.0" }],
      preferred_coding_agent: "codex", default_execution_mode: "worktree",
    });
    useModalStore.getState().openSettingsModal("coding");
    render(<SettingsModal />);
    fireEvent.click(await screen.findByRole("button", { name: "Preferred coding agent" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Codex" }));
    fireEvent.click(screen.getByRole("tab", { name: "Worktree" }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Detect drift automatically/ }));
    change("Codex", " /opt/bin/codex ");
    fireEvent.click(screen.getByRole("button", { name: "Save coding preferences" }));

    expect(await screen.findByText("codex 1.0")).toBeInTheDocument();
    expect(api.updateCodingPreferences).toHaveBeenCalledWith({
      preferred_coding_agent: "codex", default_execution_mode: "worktree",
      auto_sync_drift_after_code_run: false, cli_overrides: { codex: "/opt/bin/codex" },
    });
    expect(api.listCodingAgents).toHaveBeenCalledTimes(1);
    expect(useWorkspaceStore.getState().defaultExecutionMode).toBe("worktree");
    expect(useInspectorStore.getState()).toMatchObject({
      selectedCodingAgent: "codex", codingExecutionMode: "worktree",
    });
  });

  it("copies and downloads Markdown, backs up, and selects the restored root canvas", async () => {
    const markdown = "# Root\n\n```mermaid\nflowchart LR\n```";
    const clipboard = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText: clipboard } });
    useCanvasStore.setState({ activeCanvasId: root.id });
    api.exportCanvas.mockResolvedValue({ canvas_id: root.id, markdown, filename: "root.md" });
    api.downloadWorkspaceBackup.mockResolvedValue(undefined);
    const restored = {
      ...workspace, name: "Restored", workspace_dir: "/restored", cli_overrides_cleared: true,
      hierarchy_edges: [{ container_canvas_id: root.id, source_canvas_id: "child", source_version: 1 }],
    };
    const detail = { canvas: root, nodes: [], edges: [], view_states: [] };
    api.restoreWorkspaceBackup.mockResolvedValue(restored);
    api.getWorkspace.mockResolvedValue(restored);
    api.listCanvases.mockResolvedValue([{ ...root, id: "child" }, root]);
    api.getCanvasDetail.mockResolvedValue(detail);
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const createUrl = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:markdown");
    const file = new File(["fixture"], "project.zip", { type: "application/zip" });
    useModalStore.getState().openSettingsModal("backup");
    render(<SettingsModal />);

    const copy = screen.getByRole("button", { name: "Copy Markdown" });
    await waitFor(() => expect(copy).toBeEnabled());
    fireEvent.click(copy);
    expect(await screen.findByText("Markdown copied")).toBeInTheDocument();
    expect(clipboard).toHaveBeenCalledWith(markdown);
    fireEvent.click(screen.getByRole("button", { name: "Download .md" }));
    expect(createUrl).toHaveBeenCalledWith(expect.any(Blob));
    expect(click.mock.contexts[0]).toHaveProperty("download", "root.md");
    fireEvent.click(screen.getByRole("button", { name: "Download workspace ZIP" }));
    expect(await screen.findByText("ZIP download started")).toBeInTheDocument();
    expect(api.downloadWorkspaceBackup).toHaveBeenCalledOnce();

    fireEvent.change(screen.getByLabelText("Backup file"), { target: { files: [file] } });
    change("Target workspace name (optional)", "restored");
    fireEvent.click(screen.getByRole("checkbox", { name: "Overwrite current workspace" }));
    expect(screen.getByText(/Restore replaces the current workspace data/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Overwrite current workspace" }));
    fireEvent.submit(screen.getByRole("button", { name: "Restore workspace" }).closest("form")!);

    await waitFor(() => expect(useModalStore.getState().settingsModalOpen).toBe(false));
    expect(api.restoreWorkspaceBackup).toHaveBeenCalledWith(file, { target_name: "restored", overwrite_current: false });
    expect(api.getCanvasDetail).toHaveBeenCalledWith(root.id);
    expect(useCanvasStore.getState().detail).toEqual(detail);
    expect(pushToast).toHaveBeenLastCalledWith("Restored workspace “Restored” · CLI overrides removed", "success");
  });

  it("uses authenticated Blob download and multipart restore without a JSON content type", async () => {
    const transport = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(new Response("zip bytes", {
        headers: { "Content-Type": "application/zip", "Content-Disposition": 'attachment; filename="project.zip"' },
      }))
      .mockResolvedValueOnce(Response.json(workspace));
    vi.stubGlobal("fetch", transport);
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:zip");
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const client = new MemCanvasApiClient(connection);
    await client.downloadWorkspaceBackup();
    expect(click.mock.contexts[0]).toHaveProperty("download", "project.zip");
    const file = new File(["zip bytes"], "project.zip");
    await client.restoreWorkspaceBackup(file, { overwrite_current: true });
    const [, backup] = transport.mock.calls[0];
    const [, restore] = transport.mock.calls[1];
    expect(backup?.headers).toEqual({ Authorization: "Bearer session-token" });
    expect(restore?.headers).toEqual({ Authorization: "Bearer session-token" });
    expect(restore?.body).toBeInstanceOf(FormData);
    const form = restore?.body as FormData;
    expect(form.get("file")).toEqual(file);
    expect(form.get("overwrite_current")).toBe("true");
  });
});
