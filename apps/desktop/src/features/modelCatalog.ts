import type { AccountAgent, AgentModelCatalogEntry } from "../api/types";

export const loginCommands: Record<AccountAgent, string> = {
  codex: "codex login",
  claude: "claude auth login",
  agy: "agy login",
  gemini: "gemini",
};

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

function findModel(entry: AgentModelCatalogEntry, id: string) {
  const match =
    entry.models.find((m) => m.id === id) ??
    entry.models.find((m) => m.is_default && m.resolved_model === id) ??
    entry.models.find((m) => m.resolved_model === id);
  if (match || entry.agent_id !== "agy") return match;
  return entry.models.find(
    (m) =>
      m.label === id ||
      m.efforts.some((level) => id === m.id + ":" + level || id === m.id + "-" + level),
  );
}

export function resolveModel(entry: AgentModelCatalogEntry | undefined, model?: string | null) {
  if (!entry?.models.length) return undefined;
  if (model) return findModel(entry, model);
  const id = entry.configured_model;
  if (id && id !== "default") {
    const match = findModel(entry, id);
    if (match) return match;
  }
  return entry.models.find((m) => m.is_default) ?? (entry.agent_id === "agy" ? entry.models[0] : undefined);
}

export function rememberedModel(entry: AgentModelCatalogEntry | undefined, id?: string) {
  const model = id?.trim();
  if (!model) return "";
  return !entry || entry.status === "loading" || entry.supports_custom_model || resolveModel(entry, model)
    ? model : "";
}
