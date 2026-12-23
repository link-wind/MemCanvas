import { createElement as h, Fragment } from "react";
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../api/client";
import type { AgentModelCatalogEntry as Entry, ServerEvent, WorkspaceInfo } from "../api/types";
import { workspaceApi } from "../api/workspaceApi";
import { BotDefaultsFields } from "../features/bots/BotDefaultsFields";
import { ModelEffortSwitcher } from "../features/chat/composer/ModelEffortSwitcher";
import { usePickerFocusReturn } from "../features/chat/composer/usePickerFocusReturn";
import { AgentAccounts } from "../features/settings/AgentAccounts";
import { RuntimeSync } from "../runtime/runtimeSync";
import { useWorkspaceRuntime } from "../runtime/useWorkspaceRuntime";
import { useAgentThreadsStore } from "./useAgentThreadsStore";
import { useCanvasStore } from "./useCanvasStore";
import { hydrateCatalog, useAgentCatalogEntry, useCatalogStore, useCodingCatalog } from "./useCatalogStore";
import { useWorkspaceStore } from "./useWorkspaceStore";

const store = useCatalogStore.getState;

function row(revision = 1, epoch = 7): Entry {
  return {
    agent_id: "codex", available: true, supports_custom_model: true, updated_at: null,
    error: null, source: "live", status: "ready", revision, catalog_epoch: epoch,
    models: [{ id: "selected", label: "Listing " + revision, is_default: true, efforts: [], default_effort: null }],
  };
}

function setup(projectId = "A", options = {}) {
  const client = {
    projectId, getCodingCatalog: vi.fn().mockResolvedValue([row()]),
    refreshCodingCatalog: vi.fn().mockResolvedValue([row(2)]),
    getAgentAccount: vi.fn().mockResolvedValue({ status: "signed_in" }),
    listCodingAgents: vi.fn().mockResolvedValue({ account_agents: ["codex"] }), ...options,
  } as unknown as MemCanvasApiClient;
  useWorkspaceStore.setState({
    client, workspace: { workspace_dir: "ws", project_id: projectId } as WorkspaceInfo,
    preferredCodingAgent: "codex",
  });
  return client;
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  store().reset();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
  useAgentThreadsStore.setState(useAgentThreadsStore.getInitialState(), true);
  useCanvasStore.setState(useCanvasStore.getInitialState(), true);
});

it("binds late HTTP completions to client, workspace, project, and connection generation", async () => {
  let finish!: (rows: Entry[]) => void;
  const client = setup("A", { getCodingCatalog: () => new Promise<Entry[]>(resolve => { finish = resolve; }) });
  hydrateCatalog(client);
  await vi.waitFor(() => expect(finish).toBeDefined());
  const before = store().context!;
  store().merge(before, [row(8)]);
  Object.assign(client, { projectId: "B" });
  const next = store().bind(client);
  expect(store().entries).toEqual([]);
  store().merge(next, [row(2)]);
  await act(async () => finish([row(99)]));
  expect(store().entries).toEqual([row(2)]);
  useWorkspaceStore.setState({ workspace: { workspace_dir: "other" } as WorkspaceInfo });
  const third = store().bind(client);
  expect(store().entries).toEqual([]);
  store().merge(next, [row(3)]);
  expect(store().entries).toEqual([]);
  const replacement = setup("B");
  store().merge(third, [row(5)]);
  expect(store().entries).toEqual([]);
  const fourth = store().bind(replacement);
  expect(store().context).toBe(fourth);
  expect(store().entries).toEqual([]);
});

it("merges per-agent revisions, retires old epochs and hides legacy fallback rows", () => {
  const ctx = store().bind(setup());
  const previous = row(8);
  store().merge(ctx, [previous, { ...row(1), agent_id: "claude" }]);
  store().merge(ctx, [row(7), { ...row(2), agent_id: "claude" }]);
  expect(store().entries[0]).toBe(previous);
  expect(store().entries[1].revision).toBe(2);
  store().merge(ctx, [row(1, 9)]);
  store().merge(ctx, [row(99)]);
  expect(store().entries).toEqual([row(1, 9)]);
  store().merge(ctx, [{ ...row(2, 9), source: "fallback" as Entry["source"] }]);
  expect(store().entries[0]).toMatchObject({ source: "unavailable", models: [] });
});

it("advances only the socket cursor and filters other projects", () => {
  const sync = new RuntimeSync();
  const receive = vi.fn();
  const stop = sync.onCatalog(receive);
  const msg = { event_type: "catalog.updated", payload: { entry: row() }, rev: 8 };
  sync.apply({ ...msg, project_id: null }, "B");
  sync.apply({ ...msg, rev: 9, project_id: "B" }, "B");
  sync.apply({ ...msg, rev: 10, project_id: "A" }, "B");
  sync.apply({ ...msg, rev: 11, project_id: "A" });
  expect(sync.sinceRev).toBe(11);
  expect(sync.appliedRev("canvas")).toBe(0);
  expect(sync.acceptSnapshot("canvas", "task", 5)).toBe(true);
  expect(receive).toHaveBeenCalledTimes(2);
  stop();
  sync.apply({ ...msg, rev: 12 });
  expect(receive).toHaveBeenCalledTimes(2);
});

it("re-reads on WS open and reset, rejecting the previous connection's HTTP and WS callbacks", async () => {
  let receive!: (event: ServerEvent) => void;
  let status!: (connected: boolean) => void;
  let complete!: (rows: Entry[]) => void;
  const get = vi.fn().mockReturnValueOnce(new Promise<Entry[]>(r => { complete = r; }))
    .mockResolvedValueOnce([row(2, 10)]);
  const client = setup("A", {
    connectEvents: (event: typeof receive, connected: typeof status) => {
      receive = event;
      status = connected;
      return vi.fn();
    }, getCodingCatalog: get,
  });
  useWorkspaceStore.setState({ connectionState: "ready", refreshWorkspaceLists: vi.fn().mockResolvedValue([]) });
  useCanvasStore.setState({ activeCanvasId: null, refreshActiveCanvas: vi.fn().mockResolvedValue(null) });
  useAgentThreadsStore.setState({ refreshInbox: vi.fn().mockResolvedValue(null) });
  const hook = renderHook(useWorkspaceRuntime);
  await act(async () => status(true));
  expect(get).toHaveBeenCalledWith({ waitMs: 0 });
  const old = store().context!;
  act(() => receive({ event_type: "catalog.updated", rev: 3, payload: { entry: row(4) } }));
  expect(store().entries).toEqual([row(4)]);
  await act(async () => receive({ event_type: "sync.reset", rev: 5 }));
  expect(get).toHaveBeenCalledTimes(2);
  await act(async () => complete([row(9)]));
  expect(store().context?.generation).toBeGreaterThan(old.generation);
  expect(store().context?.client).toBe(client);
  expect(store().entries).toEqual([row(2, 10)]);
  hook.unmount();
  receive({ event_type: "catalog.updated", rev: 6, payload: { entry: row(10) } });
  expect(store().entries).toEqual([]);
});

it("waits once for a loading agent, preserves the query and ignores unrelated agent renders", async () => {
  const request = vi.fn().mockResolvedValue([]);
  await workspaceApi({ request } as unknown as Parameters<typeof workspaceApi>[0])
    .getCodingCatalog({ agent: "codex", waitMs: 2500 });
  expect(request.mock.calls[0][0]).toBe("/api/coding-agents/catalog?wait_ms=2500&agent=codex");
  const get = vi.fn().mockResolvedValueOnce([{ ...row(), status: "loading" }])
    .mockResolvedValueOnce([row(2)]);
  const client = setup("A", { getCodingCatalog: get });
  const menu = renderHook(() => useCodingCatalog(client, { agent: "codex", waitMs: 2500 }));
  await waitFor(() => expect(menu.result.current.catalog).toEqual([row(2)]));
  expect(get).toHaveBeenCalledTimes(2);
  expect(get).toHaveBeenLastCalledWith({ agent: "codex", waitMs: 2500 });
  let renders = 0;
  renderHook(() => { renders++; return useAgentCatalogEntry("codex"); });
  const before = renders;
  act(() => store().merge(store().context!, [{ ...row(3), agent_id: "claude" }]));
  expect(renders).toBe(before);
});

it("updates Composer and Bot defaults directly from Settings refresh with a single initial GET", async () => {
  const api = setup();
  function Composer() {
    return h(ModelEffortSwitcher, {
      sessionId: "session", executor: "codex", model: "selected", reasoning_effort: null,
      zh: false, running: false, changing: false, location: "direct",
      supportsModel: true, save: vi.fn(), picker: usePickerFocusReturn(),
    });
  }
  render(h(Fragment, null, h(Composer), h(BotDefaultsFields, {
    value: { default_agent: "codex", default_model: "selected", default_effort: null },
    onChange: vi.fn(), zh: false,
  }), h(AgentAccounts, { api, t: (_, en) => en, configure: vi.fn() })));
  await waitFor(() => expect(screen.getByRole("button", { name: /^Select model,/ }).title).toContain("Listing 1"));
  expect(screen.getAllByText("Listing 1")).toHaveLength(2);
  const input = screen.getByLabelText("Custom model ID");
  input.focus();
  fireEvent.click(await screen.findByRole("button", { name: "Refresh catalog" }));
  await waitFor(() => expect(screen.getByRole("button", { name: /^Select model,/ }).title).toContain("Listing 2"));
  expect(screen.getAllByText("Listing 2")).toHaveLength(2);
  expect(input).toHaveFocus();
  expect(input).toHaveValue("selected");
  expect(api.getCodingCatalog).toHaveBeenCalledTimes(1);
});

it("does not reuse a GET started before socket open or replace a newer WS row", async () => {
  let resolve!: (entries: Entry[]) => void;
  const get = vi.fn().mockReturnValueOnce(new Promise<Entry[]>(r => { resolve = r; }))
    .mockResolvedValueOnce([row(2)]);
  const client = setup("A", { getCodingCatalog: get });
  const hook = renderHook(() => useCodingCatalog(client));
  await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
  await act(async () => hydrateCatalog(client));
  expect(get).toHaveBeenCalledTimes(2);
  expect(hook.result.current.catalog).toEqual([row(2)]);
  act(() => store().merge(store().context!, [row(3)]));
  await act(async () => resolve([{ ...row(1), status: "loading" }]));
  expect(hook.result.current.catalog).toEqual([row(3)]);
  expect(hook.result.current.loading).toBe(false);
});

it("keeps simultaneous account revisions apart and switches the session without changing the model", async () => {
  const profiles = [
    { id: "codex", driver_id: "codex", is_default: true, label: "Codex" },
    { id: "codex:work", driver_id: "codex", is_default: false, label: "Work" },
  ];
  const client = setup("A", { listInstances: vi.fn().mockResolvedValue(profiles) });
  const ctx = store().bind(client);
  store().merge(ctx, [row(9), { ...row(3), provider_instance_id: "codex:work" }]);
  expect(store().entries.map(e => e.revision)).toEqual([9, 3]);
  const save = vi.fn().mockResolvedValue(true);
  function Composer() {
    return h(ModelEffortSwitcher, {
      sessionId: "session", executor: "codex", model: "selected", reasoning_effort: "high",
      zh: false, running: false, changing: false, location: "direct",
      supportsModel: true, save, picker: usePickerFocusReturn(),
    });
  }
  render(h(Composer));
  fireEvent.click(await screen.findByRole("button", { name: /Select model, Codex, Default/ }));
  fireEvent.click(await screen.findByRole("button", { name: "Work" }));
  expect(save).toHaveBeenCalledWith({
    provider_instance_id: "codex:work", executor: "codex", model: "selected", reasoning_effort: "high",
  });
});

it("opens sign-in only on explicit action and offers a link when the browser is blocked", async () => {
  const url = "https://accounts.example.test/oauth?state=fixture";
  const open = vi.spyOn(window, "open").mockReturnValue(null);
  const api = setup("A", {
    listInstances: vi.fn().mockResolvedValue([
      { id: "codex", driver_id: "codex", is_default: true, label: "Codex" },
    ]),
    loginInstance: vi.fn().mockResolvedValue({ url }),
  });
  render(h(AgentAccounts, { api, t: (_, en) => en, configure: vi.fn() }));
  const login = await screen.findByRole("button", { name: "Sign in" });
  expect(api.loginInstance).not.toHaveBeenCalled();
  fireEvent.click(login);
  await waitFor(() => expect(open).toHaveBeenCalledWith(url, "_blank", "noopener,noreferrer"));
  expect(api.loginInstance).toHaveBeenCalledWith("codex");
  expect(screen.getByRole("button", { name: "Copy link" })).toBeVisible();
  expect(document.body.textContent).not.toContain(url);
});
