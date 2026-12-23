import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../../api/client";
import type { AgentSession, CodingAgentInfo, RepoStatusResponse } from "../../api/types";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useCatalogStore } from "../chat/composer/useCatalogCache";
import { useComposerMediaStore } from "../chat/composer/useComposerMediaStore";
import { ThreadComposer } from "./ThreadComposer";

afterEach(() => {
  cleanup();
  localStorage.clear();
  useModalStore.setState(useModalStore.getInitialState(), true);
  useCatalogStore.getState().reset();
  useComposerMediaStore.getState().resetAll();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
  useAgentThreadsStore.setState(useAgentThreadsStore.getInitialState(), true);
});

const session: AgentSession = {
  id: "s",
  canvas_id: "c",
  executor: "codex",
  title: "Review",
  model: "",
  archived: false,
  turn_count: 0,
  bound_node_ids: ["node"],
  updated_at: "today",
};

it("dispatches a bound node to a worktree without changing read-only permission", async () => {
  const launch = vi.fn();
  useWorkspaceStore.setState({
    locale: "en",
    repoStatus: { is_git_repo: true } as RepoStatusResponse,
    codingAgents: [
      {
        id: "codex",
        available: true,
        name: "Codex",
        supported_permissions: ["ask", "read-only"],
      } as CodingAgentInfo,
    ],
  });
  useAgentThreadsStore.setState({
    launch,
    sessionsById: { s: session },
    draftsBySession: { s: "Review changes" },
    composerBySession: { s: { permission: "read-only" } },
  });
  render(<ThreadComposer session={session} />);
  openRuntime();
  const location = screen.getByRole("group", { name: "Execution location" });
  expect(location).toHaveTextContent("Auto");
  fireEvent.click(await screen.findByRole("button", { name: "Isolated worktree" }));
  expect(screen.queryByRole("button", { name: "Done" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Run" }));
  expect(launch).toHaveBeenCalledWith(
    "c",
    "coding",
    expect.objectContaining({
      session_id: "s",
      execution_location: "worktree",
      permission_mode: "read-only",
      focused_node_id: "node",
    }),
  );
});

it("hides the execution location outside Git repositories", () => {
  useWorkspaceStore.setState({ locale: "en", repoStatus: null });
  render(<ThreadComposer session={session} />);
  openRuntime();
  expect(screen.queryByRole("group", { name: "Execution location" })).toBeNull();
});

it("defaults Codex to App Server and permits explicit exec without changing permission", async () => {
  const launch = vi.fn();
  useWorkspaceStore.setState({
    locale: "en",
    repoStatus: { is_git_repo: true } as RepoStatusResponse,
    codingAgents: [
      {
        id: "codex",
        name: "Codex",
        available: true,
        supports_app_server: true,
        supported_permissions: ["read-only", "ask", "auto"],
      } as CodingAgentInfo,
    ],
  });
  useAgentThreadsStore.setState({
    launch,
    sessionsById: { s: session },
    draftsBySession: { s: "Check" },
  });
  render(<ThreadComposer session={session} />);
  openRuntime();
  const menu = screen.getByRole("group", { name: "Transport" });
  expect(within(menu).getByRole("button", { name: "Auto" })).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(await screen.findByRole("button", { name: "App Server" }));
  fireEvent.click(await screen.findByRole("button", { name: "Isolated worktree" }));
  fireEvent.click(screen.getByRole("button", { name: "Reset to auto" }));
  expect(within(menu).getByRole("button", { name: "Auto" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("group", { name: "Execution location" })).toHaveTextContent("Auto");
  fireEvent.click(await screen.findByRole("button", { name: "exec" }));
  expect(screen.queryByRole("button", { name: "Done" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Run" }));
  expect(launch).toHaveBeenCalledWith(
    "c",
    "coding",
    expect.objectContaining({
      transport: "stream-json",
      permission_mode: "read-only",
      coding_agent: "codex",
    }),
  );
});

function openRuntime() {
  expect(screen.queryByRole("group", { name: "Execution location" })).toBeNull();
  expect(screen.queryByRole("group", { name: "Transport" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /^Select model/ }));
  fireEvent.click(screen.getByText("Session runtime settings…"));
}

it.each([
  [false, "read-only", "direct"],
  [true, "read-only", "direct"],
  [true, "ask", "worktree"],
] as const)(
  "selects the location and protocol automatically (parallel=%s, %s)",
  (parallel, permission, location) => {
    const launch = vi.fn();
    useWorkspaceStore.setState({
      locale: "en",
      repoStatus: { is_git_repo: true } as RepoStatusResponse,
      codingAgents: [
        {
          id: "codex",
          available: true,
          name: "Codex",
          supports_app_server: true,
          supports_model_override: true,
          supported_permissions: ["read-only", "ask"],
        } as CodingAgentInfo,
      ],
    });
    useAgentThreadsStore.setState({
      launch,
      sessionsById: { s: session },
      draftsBySession: { s: "Check" },
      composerBySession: { s: { permission } },
    });
    render(<ThreadComposer session={session} parallel={parallel} />);
    expect(screen.queryByRole("button", { name: "More options" })).toBeNull();
    expect(screen.queryByRole("textbox", { name: "Model" })).toBeNull();
    expect(screen.getByRole("button", { name: "Permission" })).toHaveAttribute("data-policy", permission);
    expect(screen.getByRole("button", { name: "Toggle workspace mode" })).toHaveTextContent(
      location === "worktree" ? "Worktree" : "Local",
    );
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(launch).toHaveBeenCalledWith(
      "c",
      "coding",
      expect.objectContaining({
        transport: "app-server",
        permission_mode: permission,
        execution_location: location,
      }),
    );
  },
);

it("hides the context ring when legacy results have no token or budget data", () => {
  useWorkspaceStore.setState({ locale: "en" });
  useAgentThreadsStore.setState({
    runsById: {
      legacy: { sessionId: session.id, status: "completed", result: { final_answer: "done" } },
    } as unknown as ReturnType<typeof useAgentThreadsStore.getState>["runsById"],
  });
  render(<ThreadComposer session={session} />);
  expect(screen.queryByRole("img", { name: "Context usage unavailable" })).toBeNull();
});

it("retains the unavailable executor and opens local settings for the browsed agent", () => {
  useWorkspaceStore.setState({
    locale: "en",
    codingAgents: [
      { id: "codex", name: "Codex CLI", available: false },
      { id: "claude", name: "Claude Code", available: true },
      { id: "gemini", name: "Gemini CLI", available: false },
    ] as CodingAgentInfo[],
  });
  render(<ThreadComposer session={session} />);
  const picker = screen.getByRole("button", { name: /^Select model, Codex CLI/ });
  expect(picker).toHaveTextContent("Codex unavailable");
  fireEvent.click(picker);
  expect(screen.getByRole("button", { name: "Codex CLI" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.queryByRole("button", { name: "Gemini CLI" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Claude Code" }));
  fireEvent.click(screen.getByRole("button", { name: "Manage local agents…" }));
  expect(useModalStore.getState()).toMatchObject({
    settingsModalOpen: true, settingsModalTab: "coding", settingsItem: "claude",
  });
  expect(picker).toHaveAttribute("aria-expanded", "false");
});

it.each(["acp", "stream-json"])("runs agy outside Git using %s", async transport => {
  const launch = vi.fn();
  const agy = { ...session, executor: "agy" as const, model: "pro", reasoning_effort: "high" };
  useWorkspaceStore.setState({
    locale: "en", repoStatus: null,
    codingAgents: [{
      id: "agy", name: "Antigravity", available: true, supports_acp: true, supports_stream_json: true,
      acp_supported_permissions: ["read-only", "ask", "auto"], acp_supports_model_override: true,
      supported_permissions: ["read-only", "ask", "auto"], supports_model_override: true,
    }] as CodingAgentInfo[],
  });
  useAgentThreadsStore.setState({ launch, sessionsById: { s: agy }, draftsBySession: { s: "Check" } });
  render(<ThreadComposer session={agy} />);
  openRuntime();
  const stream = screen.getByRole("button", { name: "stream-json" });
  if (transport === "stream-json") fireEvent.click(stream);
  fireEvent.click(screen.getByRole("button", { name: "Run" }));
  await waitFor(() => expect(launch).toHaveBeenCalledWith("c", "coding", expect.objectContaining({
    coding_agent: "agy", model: "pro", reasoning_effort: "high", transport,
    execution_location: "direct", permission_mode: "read-only",
  })));
});

it("unlocks ask and auto permissions on a bound non-Git folder while keeping direct execution", async () => {
  const launch = vi.fn();
  const agy = { ...session, executor: "agy" as const };
  useWorkspaceStore.setState({
    locale: "en",
    repoStatus: { bound: true, is_git_repo: false, repo_root: "/tmp/testapp" } as RepoStatusResponse,
    codingAgents: [{
      id: "agy", name: "Antigravity", available: true, supports_acp: true,
      acp_supported_permissions: ["read-only", "ask", "auto"], acp_supports_model_override: true,
    }] as CodingAgentInfo[],
  });
  useAgentThreadsStore.setState({ launch, sessionsById: { s: agy }, draftsBySession: { s: "Build" } });
  render(<ThreadComposer session={agy} />);
  expect(screen.getByLabelText("Copy project path")).toHaveTextContent("testapp");
  expect(screen.queryByRole("button", { name: "Toggle workspace mode" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Permission" }));
  fireEvent.click(screen.getByRole("menuitemradio", { name: "ask" }));
  fireEvent.click(screen.getByRole("button", { name: "Run" }));
  await waitFor(() => expect(launch).toHaveBeenCalledWith("c", "coding", expect.objectContaining({
    coding_agent: "agy", execution_location: "direct", permission_mode: "ask",
  })));
});

it("offers ACP for a running Antigravity session without inventing effort levels", async () => {
  useWorkspaceStore.setState({
    locale: "en",
    repoStatus: { is_git_repo: true } as RepoStatusResponse,
    codingAgents: [{
      id: "agy", name: "Antigravity", available: true, supports_acp: true,
      acp_supported_permissions: ["ask"], acp_supports_model_override: true,
    }] as CodingAgentInfo[],
  });
  useAgentThreadsStore.setState({ activeRunBySession: { s: "run" } });
  render(<ThreadComposer session={{ ...session, executor: "agy", model: "agy/high" }} />);
  expect(screen.getByRole("button", { name: /^Select model, Antigravity/ })).toHaveTextContent("agy/high");
  expect(screen.queryByRole("button", { name: "Reasoning" })).toBeNull();
  openRuntime();
  expect(await screen.findByText("Applies next turn")).toBeVisible();
  fireEvent.click(await screen.findByRole("button", { name: "ACP" }));
  expect(useAgentThreadsStore.getState().composerBySession.s.transport).toBe("acp");
});

it("refreshes local branches with repo status and keeps the picker open on conflict", async () => {
  const getGitBranches = vi.fn().mockResolvedValue({
    current: "main", branches: ["main", "topic"], dirty: true, dirty_count: 2,
  });
  const checkoutGitBranch = vi.fn().mockRejectedValue(new Error("Conflicting changes"));
  const repoStatus = { repo_root: "/tmp/repo", branch: "main", is_git_repo: true } as RepoStatusResponse;
  useWorkspaceStore.setState({
    locale: "en", repoStatus,
    client: { getGitBranches, checkoutGitBranch, listQueuedTurns: async () => [] } as unknown as MemCanvasApiClient,
  });
  const { container } = render(<ThreadComposer session={session} />);
  fireEvent.click(screen.getByLabelText("Switch branch main"));
  expect(await screen.findByText("topic")).toBeEnabled();
  expect(container.querySelector(".mc-branches")).toBeNull();
  expect(screen.getByRole("button", { name: "main" })).toBeDisabled();
  expect(screen.getByText(/2 changed files/)).toBeVisible();
  expect(getGitBranches).toHaveBeenCalledWith("c");
  getGitBranches.mockResolvedValue({ current: "main", branches: ["main", "other"] });
  act(() => useWorkspaceStore.setState({ repoStatus: { ...repoStatus } }));
  fireEvent.click(await screen.findByText("other"));
  expect(checkoutGitBranch).toHaveBeenCalledWith({ branch: "other", canvas_id: "c" });
  expect(await screen.findByRole("alert")).toHaveTextContent("Conflicting changes");
  act(() => useAgentThreadsStore.setState({ activeRunBySession: { s: "run" } }));
  await waitFor(() => expect(screen.getByText("other")).toBeDisabled());
  expect(screen.getByText("Wait until the run finishes")).toBeVisible();
});

it("removes only an active mode prefix and leaves the rest of the draft intact", () => {
  useWorkspaceStore.setState({ locale: "en" });
  render(<ThreadComposer session={session} />);
  const field = screen.getByLabelText("Message");
  expect(screen.queryByText("Plan")).toBeNull();
  fireEvent.paste(field, { clipboardData: { getData: () => "/plan fix tests" } });
  fireEvent.click(screen.getByText("Plan"));
  expect(field).toHaveTextContent("fix tests");
  expect(screen.queryByText("Plan")).toBeNull();
});

it("copies the full repository path and shows a success toast", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  const previous = Object.getOwnPropertyDescriptor(navigator, "clipboard");
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
  try {
    const pushToast = vi.fn();
    useWorkspaceStore.setState({
      locale: "en", pushToast,
      repoStatus: { repo_root: "/tmp/project/repo", is_git_repo: true } as RepoStatusResponse,
    });
    render(<ThreadComposer session={session} />);
    fireEvent.click(screen.getByLabelText("Copy project path"));
    expect(writeText).toHaveBeenCalledWith("/tmp/project/repo");
    await waitFor(() => expect(pushToast).toHaveBeenCalledWith("Project path copied", "success"));
  } finally {
    if (previous) Object.defineProperty(navigator, "clipboard", previous);
    else Reflect.deleteProperty(navigator, "clipboard");
  }
});

it("loads the last agent for builtin sessions and sends a concrete, supported model and effort", async () => {
  const launch = vi.fn();
  const updateSession = vi.fn();
  const updateCodingPreferences = vi.fn().mockRejectedValue(Error("offline"));
  const builtin = { ...session, executor: "builtin" as const };
  useWorkspaceStore.setState({
    locale: "en", lastUsedAgent: "claude", lastUsedModels: { claude: "sonnet", codex: "astra" },
    lastUsedEfforts: { claude: "max" },
    codingAgents: [{
      id: "claude", name: "Claude", available: true, supports_model_override: true,
      supports_stream_json: true, supported_permissions: ["read-only"],
    }] as CodingAgentInfo[],
    client: {
      listQueuedTurns: async () => [], updateCodingPreferences,
      getCodingCatalog: async () => [{
        agent_id: "claude", available: true, status: "ready", source: "live", supports_custom_model: false,
        models: [
          { id: "opus", label: "Opus", efforts: [], is_default: true },
          { id: "sonnet", label: "Sonnet", efforts: ["low", "medium"], default_effort: "medium" },
        ],
      }],
    } as unknown as MemCanvasApiClient,
  });
  useAgentThreadsStore.setState({ updateSession, launch, sessionsById: { s: builtin }, draftsBySession: { s: "Go" } });
  render(<ThreadComposer session={builtin} />);
  const trigger = screen.getByRole("button", { name: /^Select model, Claude/ });
  expect(trigger).toHaveTextContent("sonnet");
  await waitFor(() => expect(trigger).toHaveTextContent("Sonnet · Medium"));
  expect(trigger).not.toHaveAccessibleName(/CLI default|follow CLI/i);
  fireEvent.click(screen.getByRole("button", { name: "Run" }));
  await waitFor(() => expect(launch).toHaveBeenCalledOnce());
  expect(launch.mock.calls[0][2]).toMatchObject({ coding_agent: "claude", model: "sonnet", reasoning_effort: "medium" });
  expect(updateCodingPreferences).toHaveBeenCalledWith({
    last_used_agent: "claude", last_used_models: { claude: "sonnet" }, last_used_efforts: { claude: "medium" },
  });
  expect(JSON.parse(localStorage.getItem("mc:lastModelChoice:v1")!)).toMatchObject({
    lastUsedAgent: "claude", lastUsedModels: { codex: "astra", claude: "sonnet" }, lastUsedEfforts: { claude: "medium" },
  });
});

it("tracks the pointer continuously but only writes the held stop on release", async () => {
  const { EffortSlider } = await import("../chat/composer/EffortSlider");
  const save = vi.fn();
  const stops = ["low", "medium", "high"].map(value => ({ value, label: value }));
  render(<EffortSlider zh={false} stops={stops} value="medium" onValueChange={save} />);
  const slider = screen.getByRole("slider");
  vi.spyOn(slider, "getBoundingClientRect").mockReturnValue({ left: 20, width: 222 } as DOMRect);
  const pointer = (type: string, clientX: number, pointerId = 1) => {
    const event = new MouseEvent(type, { bubbles: true, clientX, button: 0 });
    fireEvent(slider, Object.assign(event, { pointerId }));
  };
  pointer("pointerdown", 131);
  pointer("pointermove", 211);
  expect(slider).toHaveAttribute("aria-valuetext", "high");
  expect(slider.querySelector<HTMLElement>("[data-effort-thumb]")?.style.left).toBe("calc(0.9 * (100% - 22px))");
  pointer("pointerup", 211, 2);
  pointer("pointercancel", 211);
  expect(save).not.toHaveBeenCalled();
  expect(slider).toHaveAttribute("aria-valuetext", "medium");
  pointer("pointerdown", 31);
  pointer("pointerup", 31);
  expect(save).toHaveBeenCalledWith("low");
  pointer("pointerdown", 131);
  pointer("pointermove", 400);
  pointer("pointerup", 400);
  expect(save).toHaveBeenLastCalledWith("high");
  expect(save).toHaveBeenCalledTimes(2);
});
