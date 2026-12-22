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
  expect(screen.queryByRole("button", { name: /New blank canvas/i })).not.toBeInTheDocument();
  await act(async () => failStartup(new Error("Handshake failed")));
  expect(screen.getByRole("alert")).toHaveTextContent("Handshake failed");
  fireEvent.click(screen.getByRole("button", { name: "Retry / Restart Engine" }));
  // Wait for the lazy desk module before checking the reconnected workspace.
  await act(async () => vi.dynamicImportSettled());
  expect(await screen.findByRole("button", { name: /New blank canvas/i })).toBeVisible();
  await waitFor(() => expect(sockets[0]?.url).toBe("ws://127.0.0.1:10001/ws/events?token=initial"));
  act(() => sockets[0].onopen?.());

  initialAlive = false;
  act(() => sockets[0].onclose?.());
  await waitFor(() => expect(sockets[1]?.url).toBe("ws://127.0.0.1:10002/ws/events?token=fresh"));
  act(() => sockets[1].onopen?.());
  expect(freshOpened).toBe(true);
  expect(useWorkspaceStore.getState()).toMatchObject({ workspace: info, wsConnected: true, connectionState: "ready" });
});

it("lets users navigate from Bot home while initial Git status is pending", async () => {
  vi.mocked(getServerConnection).mockResolvedValueOnce({
    baseUrl: "http://127.0.0.1:10003", token: "test", mode: "tauri",
  });
  let resolveStatus!: (response: Response) => void;
  const pendingStatus = new Promise<Response>((resolve) => { resolveStatus = resolve; });
  const fetchStatus = vi.fn(() => pendingStatus);
  vi.stubGlobal("fetch", async (url: string) => {
    const { pathname } = new URL(url);
    if (pathname === "/api/workspace") {
      return Response.json({ workspace_dir: "/project", name: "Project", canvas_count: 0, capsule_count: 0 });
    }
    if (pathname === "/api/workspace/repo-status") return fetchStatus();
    if (pathname === "/api/coding-agents") return Response.json({ agents: [] });
    return Response.json([]);
  });
  vi.stubGlobal("WebSocket", class { close() {} });
  useWorkspaceStore.setState({ locale: "en" });

  const status = { bound: false, is_git_repo: false, dirty_files: [] };
  render(<App />);
  try {
    await waitFor(() => expect(fetchStatus).toHaveBeenCalledOnce());
    const back = await screen.findByRole("button", { name: "Back to canvas" });
    expect(useWorkspaceStore.getState()).toMatchObject({
      connectionState: "ready",
      activePage: "bots",
      repoStatus: null,
    });
    fireEvent.click(back);
    expect(screen.getByRole("button", { name: "Canvas" })).toHaveAttribute("aria-current", "page");
  } finally {
    await act(async () => { resolveStatus(Response.json(status)); });
  }
  await waitFor(() => expect(useWorkspaceStore.getState().repoStatus).toEqual(status));
  expect(fetchStatus).toHaveBeenCalledOnce();
});

it.each([200, 500])("scopes one background Git request to the initial canvas (detail HTTP %i) and ignores late results", async (code) => {
  vi.mocked(getServerConnection).mockResolvedValueOnce({
    baseUrl: "http://127.0.0.1:10004", token: "test", mode: "tauri",
  });
  const workspace = { workspace_dir: "/first", name: "First", canvas_count: 1, capsule_count: 0 };
  const canvas = { id: "c_start", title: "Start" };
  let release!: (response: Response) => void;
  const pending = new Promise<Response>((resolve) => { release = resolve; });
  const queries: string[] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    const { pathname, search } = new URL(url);
    if (pathname === "/api/workspace") return Response.json(workspace);
    if (pathname === "/api/canvases") return Response.json([canvas]);
    if (pathname === "/api/canvases/c_start") return Response.json({ canvas }, { status: code });
    if (pathname === "/api/workspace/repo-status") {
      queries.push(search);
      return pending;
    }
    if (pathname === "/api/coding-agents") return Response.json({ agents: [] });
    return Response.json([]);
  });
  const refresh = vi.fn(useWorkspaceStore.getState().refreshRepoStatus);
  useWorkspaceStore.setState({ refreshRepoStatus: refresh });
  const boot = useWorkspaceStore.getState().bootstrap();
  try {
    await waitFor(() => expect(useWorkspaceStore.getState().connectionState).toBe("ready"));
    expect(queries).toEqual(["?canvas_id=c_start"]);
    useWorkspaceStore.setState({ workspace: { ...workspace, workspace_dir: "/second" } });
  } finally {
    release(Response.json({ bound: true, is_git_repo: true, dirty_files: [] }));
    await boot;
    await Promise.all(refresh.mock.results.map((call) => call.value));
  }
  expect(useWorkspaceStore.getState().repoStatus).toBeNull();
});

it("opens the desk while canvas checks are pending and ignores their results after navigation", async () => {
  vi.mocked(getServerConnection).mockResolvedValueOnce({
    baseUrl: "http://127.0.0.1:10005", token: "test", mode: "tauri",
  });
  const workspace = { workspace_dir: "/desk", name: "Desk", canvas_count: 1, capsule_count: 0 };
  const readProject = vi.fn(() => Response.json(workspace));
  let finish!: (r: Response) => void;
  const lint = new Promise<Response>(resolve => { finish = resolve; });
  const canvas = { id: "first", title: "First" };
  vi.stubGlobal("fetch", async (url: string) => {
    const { pathname } = new URL(url);
    if (pathname === "/api/workspace") return readProject();
    if (pathname === "/api/canvases") return Response.json([canvas]);
    if (pathname === "/api/canvases/first") return Response.json({ canvas });
    if (pathname === "/api/canvases/first/lint") return lint;
    if (pathname === "/api/coding-agents") return Response.json({ agents: [] });
    return Response.json([]);
  });
  const store = useCanvasStore.getState;
  const select = vi.fn(store().selectCanvas);
  useCanvasStore.setState({ selectCanvas: select });
  const boot = useWorkspaceStore.getState().bootstrap();
  try {
    await waitFor(() => expect(useWorkspaceStore.getState().connectionState).toBe("ready"));
    expect(readProject).toHaveBeenCalledOnce();
    expect(store()).toMatchObject({ activeCanvasId: "first", loadingCanvas: true, detail: null });
    await store().selectCanvas(null);
  } finally {
    finish(Response.json({ stale_artifact_node_ids: ["old"] }));
    await boot;
    await Promise.all(select.mock.results.map(r => r.value));
  }
  expect(store()).toMatchObject({ activeCanvasId: null, detail: null, lintResult: null });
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

it("keeps canvas history and Escape scoped to the visible page", async () => {
  useWorkspaceStore.setState({ locale: "en", connectionState: "ready", bootstrap: vi.fn() });
  const undo = vi.fn(), redo = vi.fn(), cancelLinkMode = vi.fn();
  useCanvasStore.setState({ canUndo: true, canRedo: true, linkSourceNodeId: "n", undo, redo, cancelLinkMode });
  render(<App />);
  const shortcuts = () => {
    fireEvent.keyDown(window, { key: "z", ctrlKey: true });
    fireEvent.keyDown(window, { key: "z", metaKey: true, shiftKey: true });
    fireEvent.keyDown(window, { key: "Escape" });
  };
  // Default landing page is Bot Home — Canvas shortcuts must not fire here
  const backToCanvas = await screen.findByRole("button", { name: "Back to canvas" });
  shortcuts();
  expect(undo).not.toHaveBeenCalled();
  expect(redo).not.toHaveBeenCalled();
  expect(cancelLinkMode).not.toHaveBeenCalled();
  fireEvent.click(backToCanvas);
  const canvas = screen.getByRole("button", { name: "Canvas" });
  expect(canvas).toHaveAttribute("aria-current", "page");
  for (const name of ["Agents", "Files & Git"]) {
    fireEvent.click(screen.getByRole("button", { name }));
    shortcuts();
    expect(undo).not.toHaveBeenCalled();
    expect(redo).not.toHaveBeenCalled();
    expect(cancelLinkMode).not.toHaveBeenCalled();
  }
  fireEvent.click(canvas);
  shortcuts();
  expect(undo).toHaveBeenCalledOnce();
  expect(redo).toHaveBeenCalledOnce();
  expect(cancelLinkMode).toHaveBeenCalledOnce();
});
