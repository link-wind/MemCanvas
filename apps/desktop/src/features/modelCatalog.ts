import type { AgentModelCatalogEntry } from "../api/types";

// An older server can return curated guesses under "fallback".
export function normalizeCatalog(entry: AgentModelCatalogEntry): AgentModelCatalogEntry {
  if (entry.source === "live" || entry.source === "cached") return entry;
  return {
    ...entry,
    status: entry.status ?? "unavailable",
    source: "unavailable",
    models: [],
  };
}

export function resolveModel(entry: AgentModelCatalogEntry | undefined, model?: string | null) {
  if (!entry?.models.length) return undefined;
  if (model) return entry.models.find((m) => m.id === model);
  const id = entry.configured_model;
  if (id && id !== "default") {
    const match =
      entry.models.find((m) => m.id === id) ??
      entry.models.find((m) => m.is_default && m.resolved_model === id) ??
      entry.models.find((m) => m.resolved_model === id);
    if (match) return match;
  }
  return entry.models.find((m) => m.is_default);
}
