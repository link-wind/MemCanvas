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

export function isMacTauri(): boolean {
  return (
    isTauriRuntime() &&
    typeof navigator !== "undefined" &&
    /Mac/i.test(navigator.platform || navigator.userAgent)
  );
}

async function sidecarConnection(command: "get_server_connection" | "restart_sidecar"): Promise<ServerConnection> {
  const { invoke } = await import("@tauri-apps/api/core");
  const conn = await invoke<{ base_url: string; token: string | null }>(command);
  return { baseUrl: conn.base_url.replace(/\/$/, ""), token: conn.token, mode: "tauri" };
}

export async function restartSidecar(): Promise<ServerConnection> {
  return isTauriRuntime() ? sidecarConnection("restart_sidecar") : getServerConnection();
}

export async function getServerConnection(): Promise<ServerConnection> {
  if (isTauriRuntime()) return sidecarConnection("get_server_connection");
  const envUrl = import.meta.env.VITE_SERVER_URL as string | undefined;
  let defaultUrl = "http://127.0.0.1:8765";
  if (typeof window !== "undefined") {
    const port = window.location.port;
    // When served directly by FastAPI / Docker (not Vite dev server), use same origin.
    if (port !== "1420" && port !== "5173" && window.location.origin.startsWith("http")) {
      defaultUrl = window.location.origin;
    }
  }
  return {
    baseUrl: (envUrl || defaultUrl).replace(/\/$/, ""),
    token: (import.meta.env.VITE_AUTH_TOKEN as string | undefined) || null,
    mode: "web",
  };
}

export async function pickWorkspaceFolder(
  title = "选择 MemCanvas 本地工作空间文件夹"
): Promise<string | null> {
  if (isTauriRuntime()) {
    const { open } = await import("@tauri-apps/plugin-dialog");
    const selected = await open({
      directory: true,
      multiple: false,
      title,
    });
    return typeof selected === "string" ? selected : null;
  }
  return null;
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

export async function openExternalUrl(url: string): Promise<void> {
  if (!/^https?:\/\//i.test(url.trim())) return;
  if (isTauriRuntime()) {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("open_external_url", { url: url.trim() });
    return;
  }
  window.open(url.trim(), "_blank", "noopener,noreferrer");
}

export async function findLocalWorkspace(folder: string, workspacesRoot?: string): Promise<string | null> {
  if (!isTauriRuntime()) return null;
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<string | null>("find_local_workspace", { folder, workspacesRoot });
}

async function openWorkspacePdf(workspaceDir: string, path: string): Promise<void> {
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("open_workspace_pdf", { workspaceDir, path });
}

export async function openProjectPdf(workspaceDir: string, path: string, fetchPdf: () => Promise<Blob>): Promise<void> {
  if (isTauriRuntime() && workspaceDir) {
    await openWorkspacePdf(workspaceDir, path);
    return;
  }
  const tab = window.open("", "_blank");
  if (!tab) throw new Error("Allow pop-ups to open the PDF.");
  tab.opener = null;
  try {
    const url = URL.createObjectURL(await fetchPdf());
    tab.location.replace(url);
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch (error) {
    tab.close();
    throw error;
  }
}
