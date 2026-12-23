import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MemCanvasApiClient } from "../../api/client";
import type { CanvasModel, CodingPreferences, WorkspaceInfo } from "../../api/types";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { SettingsPage } from "./SettingsPage";

vi.mock("../../platform/bridge", () => ({
  getSecret: vi.fn(),
  getServerConnection: vi.fn(),
  isTauriRuntime: vi.fn(),
  setSecret: vi.fn(),
}));

const workspace: WorkspaceInfo = { workspace_dir: "/project", name: "Project", canvas_count: 1, capsule_count: 0 };
const preferences: CodingPreferences = {
  preferred_coding_agent: "claude",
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

describe("SettingsPage", () => {
  const api = {
    getAgentAccount: vi.fn(),
    getHostMcpServers: vi.fn(),
    getWorkspaceMemory: vi.fn(),
    updateWorkspaceMemory: vi.fn(),
    getCodingPreferences: vi.fn(),
    updateCodingPreferences: vi.fn(),
    listCodingAgents: vi.fn(),
    exportCanvas: vi.fn(),
    downloadWorkspaceBackup: vi.fn(),
    restoreWorkspaceBackup: vi.fn(),
    getWorkspace: vi.fn(),
    listCanvases: vi.fn(),
    listCapsules: vi.fn(),
    listArtifacts: vi.fn(),
    getRepoStatus: vi.fn(),
    getCanvasDetail: vi.fn(),
    listCanvasEvents: vi.fn(),
    lintCanvas: vi.fn(),
  };
  const pushToast = vi.fn();

  beforeEach(async () => {
    vi.resetAllMocks();
    for (const list of [api.listCapsules, api.listArtifacts, api.listCanvasEvents]) {
      list.mockResolvedValue([]);
    }
    api.listCodingAgents.mockResolvedValue({ agents: [], ...preferences });
    api.getRepoStatus.mockResolvedValue(null);
    api.getHostMcpServers.mockResolvedValue({ builtin_memcanvas_enabled: true, servers: [], shadowed_by_agent: {} });
    api.lintCanvas.mockResolvedValue(null);
    useWorkspaceStore.setState({
      ...useWorkspaceStore.getInitialState(),
      client: api as unknown as MemCanvasApiClient,
      workspace, locale: "en", pushToast,
    });
    await useCanvasStore.getState().reset();
    useModalStore.setState(useModalStore.getInitialState(), true);
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("opens a specific agent without searching private paths or offering a provider form", async () => {
    api.getCodingPreferences.mockResolvedValue({ ...preferences, cli_overrides: {codex:"/private/bin/codex"} });
    useModalStore.getState().openSettingsModal("coding", "codex");
    render(<SettingsPage />);
    await waitFor(() => expect(screen.getByLabelText("Codex")).toHaveFocus());
    expect(screen.queryByLabelText("New API key")).toBeNull();
    const search = screen.getByRole("searchbox");
    for (const value of ["/private/bin", "magpie", "api key"]) {
      fireEvent.change(search, { target: { value } });
      expect(screen.getByText("No matching settings")).toBeVisible();
      expect(screen.queryAllByRole("option")).toHaveLength(0);
    }
    expect(api.updateCodingPreferences).not.toHaveBeenCalled();
  });

  it("shows Antigravity login and the default protocol in local settings and accounts", async () => {
    api.listCodingAgents.mockResolvedValue({ agents: [], ...preferences, account_agents: ["agy"] });
    api.getCodingPreferences.mockResolvedValue(preferences);
    api.getAgentAccount.mockResolvedValue({ status: "signed_out" });
    useModalStore.getState().openSettingsModal("coding", "agy");
    render(<SettingsPage />);
    expect((await screen.findByText("agy login")).parentElement).toHaveTextContent(
      "Sign in from a terminal agy login · Chats use ACP by default",
    );
    fireEvent.click(screen.getByRole("tab", { name: "AI provider accounts" }));
    fireEvent.click(await screen.findByRole("button", { name: /Antigravity.*Signed out/ }));
    expect(api.getAgentAccount).toHaveBeenCalledWith("agy");
    expect(within(document.getElementById("account-agy")!).getByText("agy login")).toBeVisible();
  });

  it("reads accounts only on demand, keeps an unknown quota empty and separates the two searches", async () => {
    api.getAgentAccount.mockImplementation(async (id: string) => {
      if (id === "claude") throw new Error("private diagnostic");
      return { status: "signed_in", email: "test@example.test" };
    });
    useModalStore.getState().openSettingsModal();
    render(<SettingsPage />);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(api.getAgentAccount).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("tab", { name: "AI provider accounts" }));
    expect(await screen.findByText("test@example.test")).toBeVisible();
    expect(api.getAgentAccount).toHaveBeenCalledTimes(2);
    expect(screen.getByText("Status unavailable")).toBeVisible();
    expect(screen.queryByText("private diagnostic")).toBeNull();
    expect(screen.getByText("Usage unavailable")).toBeVisible();
    expect(screen.queryByRole("meter")).toBeNull();
    const search = screen.getByRole("searchbox", { name: "Search settings" });
    fireEvent.change(search, {target: {value: "test@example.test"}});
    expect(screen.getByText("No matching settings")).toBeVisible();
    fireEvent.keyDown(search, { key: "Escape" });
    fireEvent.keyDown(search, { key: "Escape", isComposing: true });
    expect(useModalStore.getState().settingsModalOpen).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Back to app" }));
    expect(useModalStore.getState().settingsModalOpen).toBe(false);
  });

  it("changes the next landing page without closing the active conversation", () => {
    useWorkspaceStore.setState({ activePage: "bots", defaultEntryPage: "bots" });
    useModalStore.getState().openSettingsModal();
    render(<SettingsPage />);
    fireEvent.click(screen.getByRole("button", { name: "Default landing page" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Standalone canvas" }));
    expect(useWorkspaceStore.getState().activePage).toBe("bots");
    expect(useWorkspaceStore.getState().defaultEntryPage).toBe("canvas");
    expect(localStorage.getItem("mc:defaultEntry")).toBe("canvas");
    localStorage.removeItem("mc:defaultEntry");
  });

  it("saves MEMORY.md from the project settings pane", async () => {
    api.getWorkspaceMemory.mockResolvedValue({ content: "# Existing", exists: true });
    api.updateWorkspaceMemory.mockResolvedValue({ content: "# Updated", path: "/project/MEMORY.md", bytes: 9 });
    useModalStore.getState().openSettingsModal("memory");
    render(<SettingsPage />);
    await screen.findByDisplayValue("# Existing");
    change("MEMORY.md", "# Updated");
    fireEvent.click(screen.getByRole("button", { name: "Save memory" }));
    expect(await screen.findByText("Saved 9 bytes")).toBeInTheDocument();
    expect(api.updateWorkspaceMemory).toHaveBeenCalledWith("# Updated");

    expect(screen.getByRole("tab", { name: "Project Memory" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getAllByRole("tab")).toHaveLength(6);

  });

  it("saves defaults and probes the configured coding executables again", async () => {
    useWorkspaceStore.setState({
      codingAgents: [{
        id: "claude", name: "Claude Code", available: true, executable: "claude", version: null,
        supports_stream_json: true, supports_resume: true, supports_acp: false, description: "",
        supported_permissions: ["read-only", "ask", "auto"], supports_read_only: true,
        supports_model_override: true, supports_dangerous_auto: true, acp_supported_permissions: [],
        acp_supports_model_override: false, permission_notes: null,
      }],
      preferredCodingAgent: "claude",
    });
    api.getCodingPreferences.mockResolvedValue(preferences);
    api.updateCodingPreferences.mockImplementation(async (draft: CodingPreferences) => draft);
    api.listCodingAgents.mockResolvedValue({
      agents: [{ id: "codex", available: true, version: "codex 1.0" }],
      preferred_coding_agent: "codex",
    });
    useModalStore.getState().openSettingsModal("advanced");
    render(<SettingsPage />);
    fireEvent.click(screen.getByRole("tab", {name: "Local agents"}));
    await screen.findByLabelText("Codex");
    change("Codex", " /opt/bin/codex ");
    fireEvent.click(screen.getByRole("button", { name: "Default agent" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Codex" }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Detect drift automatically/ }));
    change("Codex", " /opt/bin/codex ");
    fireEvent.click(screen.getByRole("button", { name: "Save agent preferences" }));

    expect(await screen.findByText("codex 1.0")).toBeInTheDocument();
    expect(api.updateCodingPreferences).toHaveBeenCalledWith({
      preferred_coding_agent: "codex",
      auto_sync_drift_after_code_run: false, cli_overrides: { codex: "/opt/bin/codex" },
    });
    expect(api.listCodingAgents).toHaveBeenCalledTimes(1);
    expect(useInspectorStore.getState()).toMatchObject({
      selectedCodingAgent: "codex",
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
    useModalStore.getState().openSettingsModal("advanced");
    render(<SettingsPage />);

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
