import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { AgentSession, CodingAgentInfo, RepoStatusResponse } from "../../api/types";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useCatalogStore } from "../chat/composer/useCatalogCache";
import { useComposerMediaStore } from "../chat/composer/useComposerMediaStore";
import { ThreadComposer } from "./ThreadComposer";

afterEach(() => {
  cleanup();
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
  openAdvanced();
  const location = screen.getByRole("button", { name: "Execution location" });
  expect(location).toHaveTextContent("Direct");
  fireEvent.click(location);
  fireEvent.click(await screen.findByRole("menuitemradio", { name: "Worktree" }));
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
  openAdvanced();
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
  openAdvanced();
  const menu = screen.getByRole("button", { name: "Transport" });
  expect(menu).toHaveTextContent("App Server");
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

function openAdvanced() {
  expect(screen.queryByRole("button", { name: "Execution location" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Transport" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Agent · Model" }));
  fireEvent.click(screen.getByText("Advanced"));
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
    expect(screen.getAllByRole("button")).toHaveLength(6);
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
