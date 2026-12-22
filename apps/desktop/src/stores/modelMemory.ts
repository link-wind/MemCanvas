import type { MemCanvasApiClient } from "../api/client";
import type { CodingAgentId, CodingPreferences, WorkspaceInfo } from "../api/types";
import type { WorkspaceState } from "./workspaceState";

const key = "mc:lastModelChoice:v1";
const agents: CodingAgentId[] = ["codex", "claude", "gemini", "agy", "custom", "dsh"];

export interface ModelMemory {
  lastUsedAgent: CodingAgentId | null;
  lastUsedModels: Record<string, string>;
  lastUsedEfforts: Record<string, string>;
}

export interface ModelChoice {
  executor: CodingAgentId;
  model?: string;
  reasoning_effort?: string | null;
}

function scope(workspace?: WorkspaceInfo | null) {
  return workspace && JSON.stringify([workspace.workspace_dir, workspace.project_id]);
}

function entries(values?: Record<string, string>) {
  return Object.fromEntries(agents.flatMap(agent => {
    const value = values?.[agent];
    return typeof value === "string" && value.trim() ? [[agent, value.trim()]] : [];
  }));
}

export function readMemory(workspace?: WorkspaceInfo): ModelMemory {
  try {
    const data = JSON.parse(localStorage.getItem(key) || "{}");
    if (!workspace || !data.scope || data.scope === scope(workspace)) {
      return {
        lastUsedAgent: agents.includes(data.lastUsedAgent) ? data.lastUsedAgent : null,
        lastUsedModels: entries(data.lastUsedModels),
        lastUsedEfforts: entries(data.lastUsedEfforts),
      };
    }
  } catch { /* Storage can be unavailable or corrupt. */ }
  return { lastUsedAgent: null, lastUsedModels: {}, lastUsedEfforts: {} };
}

function cache(memory: ModelMemory, workspace: WorkspaceInfo | null) {
  try { localStorage.setItem(key, JSON.stringify({ ...memory, scope: scope(workspace) })); }
  catch { /* Keep in-memory choices in private browsing. */ }
  return memory;
}

export async function loadPreferences(client: MemCanvasApiClient) {
  try { return await client.getCodingPreferences(); }
  catch { return undefined; }
}

export function mergeMemory(
  workspace: WorkspaceInfo, prefs?: CodingPreferences, before?: WorkspaceState, current?: WorkspaceState,
) {
  const local = current && scope(current.workspace) === scope(workspace) ? current : readMemory(workspace);
  // A selection made while GET was in flight wins over that snapshot.
  const newer = local === current && before?.lastUsedModels !== current.lastUsedModels;
  const merge = (saved: Record<string, string>, remote?: Record<string, string>) =>
    newer ? { ...entries(remote), ...saved } : { ...saved, ...entries(remote) };
  return {
    ...cache({
      lastUsedAgent: (newer && local.lastUsedAgent) || prefs?.last_used_agent || local.lastUsedAgent,
      lastUsedModels: merge(local.lastUsedModels, prefs?.last_used_models),
      lastUsedEfforts: merge(local.lastUsedEfforts, prefs?.last_used_efforts),
    }, workspace),
    ...(prefs?.preferred_coding_agent && { preferredCodingAgent: prefs.preferred_coding_agent }),
  };
}

export function rememberChoice(state: WorkspaceState, choice: ModelChoice) {
  const agent = choice.executor;
  const model = choice.model?.trim();
  const effort = choice.reasoning_effort?.trim();
  const models = model ? { [agent]: model } : {};
  const efforts = effort ? { [agent]: effort } : {};
  const memory = cache({
    lastUsedAgent: agent,
    lastUsedModels: { ...state.lastUsedModels, ...models },
    lastUsedEfforts: { ...state.lastUsedEfforts, ...efforts },
  }, state.workspace);
  const persist = async () => {
    await state.client?.updateCodingPreferences({
      last_used_agent: agent,
      ...(model && { last_used_models: models }),
      ...(effort && { last_used_efforts: efforts }),
    });
  };
  void persist().catch(() => { /* Local choices remain available offline. */ });
  return memory;
}
