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
  get projectId() { return this.http.projectId; }
  private readonly http: Transport;
  constructor(private readonly connection: ServerConnection, projectId?: string) {
    const http = this.http = new Transport(connection, projectId);
    Object.assign(this, workspaceApi(http), gitApi(http), canvasApi(http), memoryApi(http), taskApi(http), sessionApi(http));
  }
}
