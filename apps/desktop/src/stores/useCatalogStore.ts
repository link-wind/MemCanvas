import { useEffect } from "react";
import { create } from "zustand";
import type { MemCanvasApiClient } from "../api/client";
import type { AgentModelCatalogEntry as Entry, CodingAgentId } from "../api/types";
import { normalizeCatalog } from "../features/modelCatalog";
import { runtimeSync } from "../runtime/runtimeSync";
import { useWorkspaceStore } from "./useWorkspaceStore";

const EMPTY: Entry[] = [];
type Client = MemCanvasApiClient;
type Options = { agent?: CodingAgentId; waitMs?: number };
type Context = {
  client: Client;
  owner: Client | null;
  workspace: string;
  project: string | undefined;
  generation: number;
  retired: Set<number>;
  requests: Map<string, Promise<void>>;
};

function workspaceIdentity(s: ReturnType<typeof useWorkspaceStore.getState>) {
  return JSON.stringify([s.workspace?.workspace_dir, s.workspace?.repo_root, s.workspace?.project_id]);
}

function matches(ctx: Context | null, client: Client | null, workspace: string) {
  return !!ctx && ctx.client === client && ctx.owner === useWorkspaceStore.getState().client &&
    ctx.workspace === workspace &&
    ctx.project === client?.projectId && ctx.generation === runtimeSync.generation;
}

interface CatalogState {
  context: Context | null;
  entries: Entry[];
  loaded: boolean;
  failed: boolean;
  busy: number;
  reset(): void;
  bind(client: Client): Context;
  merge(ctx: Context, rows: Entry[], full?: boolean): void;
}

const initial = { context: null, entries: EMPTY, loaded: false, failed: false, busy: 0 };
export const useCatalogStore = create<CatalogState>((set, get) => ({
  ...initial,
  reset: () => set(initial),
  bind(client) {
    const workspace = workspaceIdentity(useWorkspaceStore.getState());
    const old = get().context;
    if (old && matches(old, client, workspace)) return old;
    const context: Context = {
      client, owner: useWorkspaceStore.getState().client, workspace,
      project: client.projectId, generation: runtimeSync.generation,
      retired: new Set(), requests: new Map(),
    };
    set({ ...initial, context });
    return context;
  },
  merge(ctx, rows, full = false) {
    if (!current(ctx)) return;
    let { entries, loaded } = get();
    for (const row of rows) {
      const epoch = row.catalog_epoch;
      if (ctx.retired.has(epoch)) continue;
      const old = entries[0]?.catalog_epoch;
      if (old != null && epoch != null && old !== epoch) {
        ctx.retired.add(old);
        entries = EMPTY;
        loaded = false;
      }
      const i = entries.findIndex((v) => v.agent_id === row.agent_id);
      const previous = entries[i];
      if (previous && row.revision < previous.revision) continue;
      if (previous && row.revision != null && previous.revision === row.revision &&
          previous.updated_at === row.updated_at) continue;
      const next = normalizeCatalog(row);
      entries = i < 0 ? [...entries, next] : entries.map((v, j) => j === i ? next : v);
    }
    set({ entries, loaded: loaded || full, failed: false });
  },
}));

function current(ctx: Context) {
  return useCatalogStore.getState().context === ctx &&
    matches(ctx, ctx.client, workspaceIdentity(useWorkspaceStore.getState()));
}

function request(ctx: Context, options: Options, refresh = false, fresh = false) {
  if (!current(ctx)) return Promise.resolve();
  const { client, requests } = ctx;
  const key = JSON.stringify([refresh, options.agent, options.waitMs ?? 0]);
  const pending = requests.get(key);
  if (!fresh && pending) return pending;
  useCatalogStore.setState((s) => ({ busy: s.busy + 1, failed: false }));
  const epoch = useCatalogStore.getState().entries[0]?.catalog_epoch;
  const result = Promise.resolve().then(async () => {
    if (!current(ctx)) return;
    const rows = refresh ? await client.refreshCodingCatalog(options.agent)
      : await client.getCodingCatalog(options);
    const store = useCatalogStore.getState();
    const active = store.entries[0]?.catalog_epoch;
    if (active !== epoch && rows.some(row => row.catalog_epoch !== active)) return;
    store.merge(ctx, rows, !options.agent);
  }).catch(() => {
    if (current(ctx)) useCatalogStore.setState({ failed: true });
  }).finally(() => {
    if (requests.get(key) === result) requests.delete(key);
    if (current(ctx)) useCatalogStore.setState((s) => ({ busy: s.busy - 1 }));
  });
  requests.set(key, result);
  return result;
}

// Always issue a new GET on socket opening. An older in-flight GET may have
// captured "loading" before the socket subscribed to the ready event.
export function hydrateCatalog(client: Client) {
  if (typeof client.getCodingCatalog === "function") {
    void request(useCatalogStore.getState().bind(client), { waitMs: 0 }, false, true);
  }
}

function useContext(client: Client | null) {
  const workspace = useWorkspaceStore(workspaceIdentity);
  const project = client?.projectId;
  const context = useCatalogStore((s) => s.context);
  const ctx = matches(context, client, workspace) ? context : null;
  const loaded = useCatalogStore((s) => s.loaded);
  useEffect(() => {
    const active = useWorkspaceStore.getState();
    if (!client?.getCodingCatalog || client.projectId !== project || (active.client && active.client !== client) ||
        workspaceIdentity(active) !== workspace) return;
    const bound = useCatalogStore.getState().bind(client);
    if (!useCatalogStore.getState().loaded) void request(bound, {});
  }, [client, workspace, project, ctx, loaded]);
  return ctx;
}

export function useAgentCatalogEntry(agent: CodingAgentId) {
  const client = useWorkspaceStore((s) => s.client);
  const ctx = useContext(client);
  return useCatalogStore((s) => ctx ? s.entries.find((row) => row.agent_id === agent) : undefined);
}

export function useCodingCatalog(client: Client | null, options: Options = {}) {
  const ctx = useContext(client);
  const catalog = useCatalogStore((s) => ctx ? s.entries : EMPTY);
  const loading = useCatalogStore((s) => !!ctx && s.busy > 0);
  const failed = useCatalogStore((s) => !!ctx && s.failed);
  const { agent, waitMs } = options;
  const waiting = catalog.find(row => row.agent_id === agent)?.status === "loading";
  useEffect(() => {
    if (ctx && agent && waitMs && waiting) void request(ctx, { agent, waitMs });
  }, [ctx, agent, waitMs, waiting]);
  return {
    catalog, loading, failed,
    refresh: (agent?: CodingAgentId) => ctx ? request(ctx, { agent }, true) : Promise.resolve(),
    reload: () => ctx ? request(ctx, {}) : Promise.resolve(),
  };
}
