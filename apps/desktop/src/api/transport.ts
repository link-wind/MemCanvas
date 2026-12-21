import type { ServerConnection } from "../platform/bridge";

interface ApiDiagnostic { reason?: string; files?: string[]; message?: string }

export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly details?: ApiDiagnostic) {
    super(message);
  }
}

export class Transport {
  conn: ServerConnection;

  constructor(conn: ServerConnection, public projectId?: string) {
    this.conn = conn;
  }

  async fetchResponse(path: string, init: RequestInit = {}): Promise<Response> {
    const headers: Record<string, string> = {
      ...(typeof init.body === "string" ? { "Content-Type": "application/json" } : {}),
      ...((init.headers as Record<string, string>) || {}),
    };
    if (this.projectId) headers["X-MemCanvas-Project"] = this.projectId;
    if (this.conn.token) {
      headers.Authorization = `Bearer ${this.conn.token}`;
    }
    const res = await fetch(`${this.conn.baseUrl}${path}`, {
      ...init,
      headers,
    });
    if (!res.ok) {
      let details: ApiDiagnostic | undefined;
      let detail = `HTTP ${res.status}`;
      try {
        const body = (await res.json()) as { message?: string; code?: string; detail?: string | ApiDiagnostic; details?: ApiDiagnostic };
        details = body.details ?? (body.detail && typeof body.detail === "object" ? body.detail : undefined);
        detail = body.message
          ? `[${body.code || res.status}] ${body.message}`
          : typeof body.detail === "string" ? body.detail : details?.message ?? detail;
      } catch {
        // ignore parse error
      }
      throw new ApiError(detail, res.status, details);
    }
    return res;
  }

  async request<T>(path: string, init: RequestInit = {}): Promise<T> {
    return (await (await this.fetchResponse(path, init)).json()) as T;
  }

}
export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  try {
    link.click();
  } finally {
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
