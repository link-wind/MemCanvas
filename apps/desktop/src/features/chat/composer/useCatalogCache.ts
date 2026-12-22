import { useCallback, useEffect, useState } from "react";
import { create } from "zustand";
import type { MemCanvasApiClient } from "../../../api/client";
import type { AgentModelCatalogEntry, CodingAgentId } from "../../../api/types";

const EMPTY_ENTRIES: AgentModelCatalogEntry[] = [];
const inflightByClient = new WeakMap<MemCanvasApiClient, Promise<AgentModelCatalogEntry[]>>();

interface CatalogStore {
  client: MemCanvasApiClient | null;
  entries: AgentModelCatalogEntry[];
  loaded: boolean;
  setEntries: (client: MemCanvasApiClient, entries: AgentModelCatalogEntry[], merge?: boolean) => void;
  reset: () => void;
}

export const useCatalogStore = create<CatalogStore>((set) => ({
  client: null,
  entries: EMPTY_ENTRIES,
  loaded: false,
  setEntries(client, incoming, merge = false) {
    set((state) => {
      if (!merge || state.client !== client || !state.entries.length) {
        return { client, entries: incoming, loaded: true };
      }
      const map = new Map(state.entries.map((item) => [item.agent_id, item]));
      for (const item of incoming) map.set(item.agent_id, item);
      return { client, entries: Array.from(map.values()), loaded: true };
    });
  },
  reset() {
    set({ client: null, entries: EMPTY_ENTRIES, loaded: false });
  },
}));

export function useCodingCatalog(client: MemCanvasApiClient | null, active: boolean) {
  const cachedClient = useCatalogStore((s) => s.client);
  const entries = useCatalogStore((s) => (s.client === client ? s.entries : EMPTY_ENTRIES));
  const loaded = useCatalogStore((s) => s.client === client && s.loaded);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);

  const load = useCallback(
    async (refreshAgent?: CodingAgentId) => {
      if (!client?.getCodingCatalog) return;
      setLoading(true);
      setFailed(false);
      try {
        let promise: Promise<AgentModelCatalogEntry[]>;
        if (refreshAgent) {
          promise = client.refreshCodingCatalog(refreshAgent);
        } else {
          const existing = inflightByClient.get(client);
          if (existing) {
            promise = existing;
          } else {
            promise = client.getCodingCatalog();
            inflightByClient.set(client, promise);
            void promise.finally(() => {
              if (inflightByClient.get(client) === promise) inflightByClient.delete(client);
            });
          }
        }
        const res = await promise;
        useCatalogStore.getState().setEntries(client, res, Boolean(refreshAgent));
      } catch {
        setFailed(true);
      } finally {
        setLoading(false);
      }
    },
    [client],
  );

  useEffect(() => {
    if (!client?.getCodingCatalog) return;
    if (!loaded && (active || cachedClient !== client)) {
      void load();
    }
  }, [client, active, loaded, cachedClient, load]);

  return { catalog: entries, loading, failed, refresh: load };
}
