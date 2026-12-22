import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { AgentSession, CodingAgentInfo, RepoStatusResponse } from "../../api/types";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useCatalogStore } from "../chat/composer/useCatalogCache";
import { useComposerMediaStore } from "../chat/composer/useComposerMediaStore";
import { ThreadComposer } from "./ThreadComposer";

afterEach(() => {
  cleanup();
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
  const location = screen.getByRole("button", { name: "Execution location" });
  expect(location).toHaveTextContent("Auto");
  fireEvent.click(location);
  fireEvent.click(await screen.findByRole("menuitemradio", { name: "Isolated worktree" }));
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
  expect(screen.queryByRole("button", { name: "Execution location" })).toBeNull();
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
  const menu = screen.getByRole("button", { name: "Transport" });
  expect(menu).toHaveTextContent("Auto");
  fireEvent.click(menu);
  fireEvent.click(await screen.findByRole("menuitemradio", { name: "App Server" }));
  fireEvent.click(screen.getByRole("button", { name: "Execution location" }));
  fireEvent.click(await screen.findByRole("menuitemradio", { name: "Isolated worktree" }));
  fireEvent.click(screen.getByRole("button", { name: "Reset to auto" }));
  expect(menu).toHaveTextContent("Auto");
  expect(screen.getByRole("button", { name: "Execution location" })).toHaveTextContent("Auto");
  fireEvent.click(menu);
  fireEvent.click(await screen.findByRole("menuitemradio", { name: "exec" }));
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
  expect(screen.queryByRole("button", { name: "Execution location" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Transport" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "More options" }));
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
    expect(screen.getAllByRole("button")).toHaveLength(7);
    expect(screen.queryByRole("textbox", { name: "Model" })).toBeNull();
    expect(screen.getByRole("button", { name: "Permission" })).toHaveTextContent(permission);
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
  expect(screen.getByText("Applies next turn")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Transport" }));
  fireEvent.click(await screen.findByRole("menuitemradio", { name: "ACP" }));
  expect(useAgentThreadsStore.getState().composerBySession.s.transport).toBe("acp");
});
