import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { App } from "./App";
import { getServerConnection, restartSidecar } from "./platform/bridge";
import { useCanvasStore } from "./stores/useCanvasStore";
import { useWorkspaceStore } from "./stores/useWorkspaceStore";

vi.mock("./platform/bridge", async (importOriginal) => ({
  ...await importOriginal<typeof import("./platform/bridge")>(),
  getServerConnection: vi.fn(),
  restartSidecar: vi.fn(),
  isTauriRuntime: () => true,
}));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
  useCanvasStore.setState(useCanvasStore.getInitialState(), true);
});

it("shows startup states and reconnects the event bus with fresh sidecar credentials after exit", async () => {
  const initial = { baseUrl: "http://127.0.0.1:10001", token: "initial", mode: "tauri" } as const;
  const fresh = { baseUrl: "http://127.0.0.1:10002", token: "fresh", mode: "tauri" } as const;
  let failStartup!: (error: Error) => void;
  vi.mocked(getServerConnection).mockReturnValueOnce(new Promise((_resolve, reject) => {
    failStartup = reject;
  }));
  vi.mocked(restartSidecar).mockResolvedValueOnce(initial).mockResolvedValueOnce(fresh);

  const info = { workspace_dir: "/current-project", name: "Project", canvas_count: 0, capsule_count: 0 };
  let initialAlive = true;
  let freshOpened = false;
  const fetchApi = vi.fn(async (url: string, options?: RequestInit) => {
    const { port, pathname } = new URL(url);
    if (port === "10001" && !initialAlive) throw new Error("Connection refused");
    if (pathname === "/api/workspace/open" && port === "10002") {
      expect(JSON.parse(String(options?.body))).toEqual({ workspace_dir: info.workspace_dir });
      expect(new Headers(options?.headers).get("Authorization")).toBe("Bearer fresh");
      freshOpened = true;
    }
    if (pathname === "/api/workspace" || pathname === "/api/workspace/open") {
      return Response.json(port === "10002" && !freshOpened ? { ...info, workspace_dir: "/default" } : info);
    }
    if (pathname === "/api/coding-agents") return Response.json({ agents: [] });
    if (pathname === "/api/workspace/repo-status") {
      return Response.json({ bound: false, is_git_repo: false, dirty_files: [] });
    }
    if (pathname === "/api/providers") return Response.json({ providers: [], default_provider: "magpie" });
    return Response.json([]);
  });
  vi.stubGlobal("fetch", fetchApi);
  const sockets: TestWebSocket[] = [];
  class TestWebSocket {
    onopen?: () => void;
    onclose?: () => void;
    constructor(readonly url: string) { sockets.push(this); }
    close() { this.onclose?.(); }
  }
  vi.stubGlobal("WebSocket", TestWebSocket);
  useWorkspaceStore.setState({ locale: "en" });

  render(<App />);
  expect(screen.getByText("Connecting to engine…")).toBeVisible();
  expect(screen.queryByRole("button", { name: "New Blank Canvas" })).not.toBeInTheDocument();
  await act(async () => failStartup(new Error("Handshake failed")));
  expect(screen.getByRole("alert")).toHaveTextContent("Handshake failed");
  fireEvent.click(screen.getByRole("button", { name: "Retry / Restart Engine" }));
  expect(await screen.findByRole("button", { name: "New Blank Canvas" })).toBeVisible();
  await waitFor(() => expect(sockets[0]?.url).toBe("ws://127.0.0.1:10001/ws/events?token=initial"));
  act(() => sockets[0].onopen?.());

  initialAlive = false;
  act(() => sockets[0].onclose?.());
  await waitFor(() => expect(sockets[1]?.url).toBe("ws://127.0.0.1:10002/ws/events?token=fresh"));
  act(() => sockets[1].onopen?.());
  expect(freshOpened).toBe(true);
  expect(useWorkspaceStore.getState()).toMatchObject({ workspace: info, wsConnected: true, connectionState: "ready" });
});

it("keeps only one sidebar open when the window is 1024px wide", () => {
  vi.stubGlobal("innerWidth", 1024);
  const store = useWorkspaceStore.getState;
  store().syncSidebarWidth();
  expect(store()).toMatchObject({ leftSidebarOpen: false, rightSidebarOpen: true });
  store().toggleLeftSidebar();
  expect(store()).toMatchObject({ leftSidebarOpen: true, rightSidebarOpen: false });
  store().setRightSidebarOpen(true);
  expect(store()).toMatchObject({ leftSidebarOpen: false, rightSidebarOpen: true });
});

it("throttles window-focus drift refresh for bound Git repositories", async () => {
  let now = 100_000;
  const nowSpy = vi.spyOn(Date, "now").mockImplementation(() => now);
  const refreshRepoStatus = vi.fn().mockResolvedValue(undefined);
  const bootstrap = vi.fn().mockResolvedValue(null);
  useWorkspaceStore.setState({
    locale: "en",
    connectionState: "ready",
    bootstrap,
    refreshRepoStatus,
    repoStatus: {
      bound: true,
      repo: null,
      is_git_repo: true,
      repo_root: "/repo",
      branch: "main",
      head_sha: "abc1234",
      dirty_files: [],
      stale_code_ref_count: 0,
      missing_code_ref_count: 0,
    },
  });
  useCanvasStore.setState({ activeCanvasId: "c_main" });

  render(<App />);

  act(() => {
    window.dispatchEvent(new Event("focus"));
    window.dispatchEvent(new Event("focus"));
  });
  await waitFor(() => expect(refreshRepoStatus).toHaveBeenCalledTimes(1));
  expect(refreshRepoStatus).toHaveBeenLastCalledWith("c_main");

  now += 5_000;
  act(() => {
    window.dispatchEvent(new Event("focus"));
  });
  expect(refreshRepoStatus).toHaveBeenCalledTimes(1);

  now += 10_000;
  act(() => {
    window.dispatchEvent(new Event("focus"));
  });
  await waitFor(() => expect(refreshRepoStatus).toHaveBeenCalledTimes(2));
  nowSpy.mockRestore();
});
