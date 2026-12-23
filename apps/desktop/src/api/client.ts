import type { BotTemplate, BotSuggestionsResponse, LookAroundResponse, PatrolMode, SuggestionAction, SuggestionActionResponse } from "./types";
import type { TidyApply, TidyPreview, TidyResult, TidyRun, TidyUndo, SalvageList, SalvageDismissal, RestoreResult } from "./types";
import type { HostMcpRegistryView, HostMcpCreate, HostMcpPatch, HostMcpMutation, SessionMcpStatus } from "./types";
import type { ServerConnection } from "../platform/bridge";
import { workspaceApi } from "./workspaceApi";
import { gitApi } from "./gitApi";
import { canvasApi } from "./canvasApi";
import { memoryApi } from "./memoryApi";
import { taskApi } from "./taskApi";
import { sessionApi } from "./sessionApi";
import { Transport } from "./transport";

export { ApiError, downloadBlob } from "./transport";

export interface MemCanvasApiClient extends ReturnType<typeof workspaceApi>,
  ReturnType<typeof gitApi>,
  ReturnType<typeof canvasApi>,
  ReturnType<typeof memoryApi>,
  ReturnType<typeof taskApi>,
  ReturnType<typeof sessionApi> {}
export class MemCanvasApiClient {
  forProject(id?: string) { return new MemCanvasApiClient(this.connection, id); }
  getHostMcpServers() { return this.http.request<HostMcpRegistryView>("/api/mcp-servers"); }
  toggleBuiltinMcp(enabled: boolean) {
    return this.http.request<HostMcpMutation>("/api/mcp-servers/builtin/memcanvas", {
      method: "PUT", body: JSON.stringify({ enabled }),
    });
  }
  addHostMcpServer(body: HostMcpCreate) {
    return this.http.request<HostMcpMutation>("/api/mcp-servers", { method: "POST", body: JSON.stringify(body) });
  }
  patchHostMcpServer(name: string, body: HostMcpPatch) {
    return this.http.request<HostMcpMutation>("/api/mcp-servers/" + encodeURIComponent(name), {
      method: "PATCH", body: JSON.stringify(body),
    });
  }
  deleteHostMcpServer(name: string) {
    return this.http.request<HostMcpMutation>("/api/mcp-servers/" + encodeURIComponent(name), { method: "DELETE" });
  }
  getSessionMcpStatus(id: string) {
    return this.http.request<SessionMcpStatus>("/api/agent/sessions/" + encodeURIComponent(id) + "/mcp-status");
  }
  private botPath(cid: string, bid: string) {
    return `/api/canvases/${encodeURIComponent(cid)}/bots/${encodeURIComponent(bid)}`;
  }
  listBotSuggestions(cid: string, bid: string) {
    return this.http.request<BotSuggestionsResponse>(this.botPath(cid, bid) + "/suggestions");
  }
  runBotLookAround(cid: string, bid: string, mode: PatrolMode) {
    return this.http.request<LookAroundResponse>(this.botPath(cid, bid) + "/look-around", {
      method: "POST", body: JSON.stringify({ mode }),
    });
  }
  actOnBotSuggestion(cid: string, bid: string, id: string, action: SuggestionAction["action"]) {
    const path = this.botPath(cid, bid) + "/suggestions/" + encodeURIComponent(id) + "/action";
    return this.http.request<SuggestionActionResponse>(path, {
      method: "POST", body: JSON.stringify({ action }),
    });
  }
  private memoryPath(cid: string) { return `/api/canvases/${encodeURIComponent(cid)}/memory`; }
  previewMemoryTidy(cid: string) {
    return this.http.request<TidyPreview>(this.memoryPath(cid) + "/tidy/preview", { method: "POST" });
  }
  applyMemoryTidy(cid: string, body: TidyApply) {
    return this.http.request<TidyResult>(this.memoryPath(cid) + "/tidy/apply", {
      method: "POST", body: JSON.stringify(body),
    });
  }
  latestMemoryTidy(cid: string) {
    return this.http.request<TidyRun | null>(this.memoryPath(cid) + "/tidy/latest");
  }
  undoMemoryTidy(cid: string, id: string) {
    return this.http.request<TidyUndo>(this.memoryPath(cid) + "/tidy/" + encodeURIComponent(id) + "/undo", { method: "POST" });
  }
  listMemorySalvage(cid: string) {
    return this.http.request<SalvageList>(this.memoryPath(cid) + "/salvage");
  }
  restoreMemorySalvage(cid: string, hash: string) {
    return this.http.request<RestoreResult>(this.memoryPath(cid) + "/salvage/" + encodeURIComponent(hash) + "/restore", { method: "POST" });
  }
  dismissMemorySalvage(cid: string, hash: string) {
    return this.http.request<SalvageDismissal>(this.memoryPath(cid) + "/salvage/" + encodeURIComponent(hash) + "/dismiss", { method: "POST" });
  }
  listBotTemplates() { return this.http.request<BotTemplate[]>("/api/bot-templates"); }
  listComposerSkills(canvasId: string) { return this.getSkills(canvasId); }
  get projectId() { return this.http.projectId; }
  private readonly http: Transport;
  constructor(private readonly connection: ServerConnection, projectId?: string) {
    const http = this.http = new Transport(connection, projectId);
    Object.assign(this, workspaceApi(http), gitApi(http), canvasApi(http), memoryApi(http), taskApi(http), sessionApi(http));
  }
}
