/**
 * Platform bridge isolating native Tauri v2 APIs from standard browser dev mode.
 * 98% of the frontend communicates purely via localhost REST + WebSocket.
 */

export interface ServerConnection {
  baseUrl: string;
  token: string | null;
  mode: "tauri" | "web";
}

declare global {
  interface Window {
    __TAURI_INTERNALS__?: unknown;
  }
}

export function isTauriRuntime(): boolean {
  return typeof window !== "undefined" && Boolean(window.__TAURI_INTERNALS__);
}

export async function getServerConnection(): Promise<ServerConnection> {
  if (isTauriRuntime()) {
    const { invoke } = await import("@tauri-apps/api/core");
    const conn = await invoke<{ base_url: string; token: string | null }>(
      "get_server_connection"
    );
    return {
      baseUrl: conn.base_url.replace(/\/$/, ""),
      token: conn.token,
      mode: "tauri",
    };
  }
  const envUrl = import.meta.env.VITE_SERVER_URL as string | undefined;
  return {
    baseUrl: (envUrl || "http://127.0.0.1:8765").replace(/\/$/, ""),
    token: (import.meta.env.VITE_AUTH_TOKEN as string | undefined) || null,
    mode: "web",
  };
}

export async function pickWorkspaceFolder(): Promise<string | null> {
  if (isTauriRuntime()) {
    const { open } = await import("@tauri-apps/plugin-dialog");
    const selected = await open({
      directory: true,
      multiple: false,
      title: "选择 MemCanvas 本地工作空间文件夹",
    });
    return typeof selected === "string" ? selected : null;
  }
  const manual = window.prompt("请输入本地工作空间文件夹路径：");
  return manual ? manual.trim() : null;
}

export async function getSecret(key: string): Promise<string | null> {
  if (!isTauriRuntime()) return null;
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<string | null>("get_secret", { key });
}

export async function setSecret(key: string, value: string): Promise<void> {
  if (!isTauriRuntime()) return;
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("set_secret", { key, value });
}
