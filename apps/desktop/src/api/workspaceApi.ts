import type {
  AgentModelCatalogEntry, CodingAgentId, Project, BindRepoRequest, CanvasMarkdownExport, AccountAgent, AgentAccount, CodingAgentsResponse,
  ProviderInstance, CreateInstance, CodingPreferences, ImportRepoRequest, ImportRepoResponse, RestoreWorkspaceOptions,
  RestoreWorkspaceResponse, WorkspaceInfo, WorkspaceMemory, WorkspaceTreeResponse,
} from "./types";
import { type Transport, downloadBlob } from "./transport";

export function workspaceApi(http: Transport) {
  function getWorkspace(signal?: AbortSignal): Promise<WorkspaceInfo> {
    return http.request("/api/workspace", { signal });
  }

  async function checkConnection(timeoutMs: number): Promise<WorkspaceInfo> {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), timeoutMs);
    try {
      const info = await getWorkspace(controller.signal);
      http.projectId = info.project_id;
      if (info.project_id && info.canvas_count === 0) {
        await switchProject(info.project_id);
        return getWorkspace(controller.signal);
      }
      return info;
    } finally {
      window.clearTimeout(timer);
    }
  }

  function listProjects(): Promise<Project[]> { return http.request("/api/projects"); }
  function registerProject(root_path: string): Promise<Project> {
    return http.request("/api/projects", { method: "POST", body: JSON.stringify({ root_path }) });
  }
  function switchProject(id: string): Promise<Project> {
    return http.request("/api/projects/" + encodeURIComponent(id) + "/switch", { method: "POST" });
  }
  async function replaceWorkspace<T extends WorkspaceInfo>(path: string, init: RequestInit) {
    const info = await http.request<T>(path, init);
    http.projectId = info.project_id;
    return info;
  }

  function getWorkspaceTree(includeSearch = false): Promise<WorkspaceTreeResponse> {
    return http.request(`/api/workspace/tree${includeSearch ? "?include_search=true" : ""}`);
  }

  function workspaceActivity(): Promise<Record<string, string>> {
    return http.request("/api/workspace/activity");
  }

  function openWorkspace(workspaceDir: string, confirmed_activity?: string[]): Promise<WorkspaceInfo> {
    return replaceWorkspace<WorkspaceInfo>("/api/workspace/open", {
      method: "POST",
      body: JSON.stringify({ workspace_dir: workspaceDir, confirmed_activity }),
    });
  }

  function bindRepo(
    body: BindRepoRequest
  ): Promise<WorkspaceInfo & ({ bound: true; is_git_repo: boolean } | { bound: false })> {
    return http.request("/api/workspace/bind-repo", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  function importRepo(body: ImportRepoRequest): Promise<ImportRepoResponse> {
    return replaceWorkspace<ImportRepoResponse>("/api/workspace/import-repo", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  function getAgentAccount(agent: AccountAgent): Promise<AgentAccount> {
    return http.request("/api/coding-agents/" + agent + "/account", { cache: "no-store" });
  }

  function listCodingAgents(): Promise<CodingAgentsResponse> {
    return http.request("/api/coding-agents");
  }

  const base = "/api/coding-agents/instances";
  const path = (id: string) => base + "/" + encodeURIComponent(id);
  const listInstances = () => http.request<ProviderInstance[]>(base, { cache: "no-store" });
  const createInstance = (data: CreateInstance) =>
    http.request<ProviderInstance>(base, { method: "POST", body: JSON.stringify(data) });
  const renameInstance = (id: string, label: string) =>
    http.request<ProviderInstance>(path(id), { method: "PATCH", body: JSON.stringify({ label }) });
  const deleteInstance = async (id: string) => {
    await http.fetchResponse(path(id), { method: "DELETE" });
  };
  const instanceAccount = (id: string) => http.request<AgentAccount>(path(id) + "/account", { cache: "no-store" });
  const loginInstance = (id: string) => http.request<{ url: string }>(path(id) + "/login", { method: "POST" });

  function getCodingCatalog(options: { waitMs?: number; agent?: CodingAgentId; instance?: string } = {}) {
    const params = new URLSearchParams();
    if (options.waitMs != null) params.set("wait_ms", String(options.waitMs));
    if (options.agent) params.set("agent", options.agent);
    if (options.instance) params.set("provider_instance_id", options.instance);
    const query = params.size ? "?" + params : "";
    return http.request<AgentModelCatalogEntry[]>("/api/coding-agents/catalog" + query, { cache: "no-store" });
  }

  function refreshCodingCatalog(agent?: CodingAgentId, instance?: string) {
    const params = new URLSearchParams();
    if (agent) params.set("agent", agent);
    if (instance) params.set("provider_instance_id", instance);
    const query = params.size ? "?" + params : "";
    return http.request<AgentModelCatalogEntry[]>("/api/coding-agents/catalog/refresh" + query, { method: "POST" });
  }

  function getWorkspaceMemory(): Promise<WorkspaceMemory> {
    return http.request("/api/workspace/memory");
  }

  function updateWorkspaceMemory(content: string): Promise<Omit<WorkspaceMemory, "exists"> & { bytes: number }> {
    return http.request("/api/workspace/memory", { method: "PUT", body: JSON.stringify({ content }) });
  }

  function getCodingPreferences(): Promise<CodingPreferences> {
    return http.request("/api/workspace/coding-preferences");
  }

  function updateCodingPreferences(body: Partial<CodingPreferences>): Promise<CodingPreferences> {
    return http.request("/api/workspace/coding-preferences", { method: "PUT", body: JSON.stringify(body) });
  }

  function exportCanvas(canvasId: string): Promise<CanvasMarkdownExport> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/export?format=markdown&download=false`);
  }

  async function downloadWorkspaceBackup(): Promise<void> {
    const response = await http.fetchResponse("/api/workspace/backup");
    const filename = response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/i)?.[1];
    downloadBlob(await response.blob(), filename ?? "memcanvas_backup.zip");
  }

  function restoreWorkspaceBackup(file: File, options: RestoreWorkspaceOptions = {}): Promise<RestoreWorkspaceResponse> {
    const body = new FormData();
    body.append("file", file);
    if (options.target_name) body.append("target_name", options.target_name);
    if (options.overwrite_current) body.append("overwrite_current", "true");
    return replaceWorkspace<RestoreWorkspaceResponse>("/api/workspace/restore", { method: "POST", body });
  }

  return {
    listProjects, registerProject, switchProject, getWorkspace, checkConnection, getWorkspaceTree, workspaceActivity, openWorkspace, bindRepo,
    listInstances, createInstance, renameInstance, deleteInstance, instanceAccount, loginInstance,
    importRepo, getAgentAccount, listCodingAgents, getCodingCatalog, refreshCodingCatalog, getWorkspaceMemory, updateWorkspaceMemory,
    getCodingPreferences, updateCodingPreferences, exportCanvas, downloadWorkspaceBackup,
    restoreWorkspaceBackup,
  };
}
