import type {
  ForkRequest, RewindPreview, RewindRequest, RewindResult, ComposerAttachmentRef, QueueReorder, ComposerSkill, ComposerAttachment, QueueCreate, QueueDelivery, QueuedTurnItem, QueuePatch, RunLaunch,
  RuntimeEvent, SendNow, SessionCreate, SteerReceipt,
} from "./schema.generated";
import type {
  AgentStreamEvent, AgentSession, AgentRunDetail, AgentInboxItem, CodingRunRequest,
  PersistedAgentRun,
} from "./types";
import { type Transport } from "./transport";

export function sessionApi(http: Transport) {
  function getSkills(canvasId: string): Promise<ComposerSkill[]> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/skills`);
  }

  function listSessions(canvasId: string, includeArchived = false): Promise<AgentSession[]> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/sessions?include_archived=${includeArchived}`);
  }

  function createSession(canvasId: string, data: Partial<AgentSession> | SessionCreate): Promise<AgentSession> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/sessions`, {
      method: "POST", body: JSON.stringify(data),
    });
  }

  function forkSession(id: string, runId?: string): Promise<AgentSession> {
    return http.request(`/api/agent/sessions/${encodeURIComponent(id)}/fork`, {
      method: "POST", body: JSON.stringify({ run_id: runId } satisfies ForkRequest),
    });
  }

  function previewRewind(id: string, runId: string): Promise<RewindPreview> {
    return http.request(`/api/agent/sessions/${encodeURIComponent(id)}/rewind-preview?run_id=${encodeURIComponent(runId)}`);
  }

  function rewindSession(id: string, runId: string, restoreFiles = false): Promise<RewindResult> {
    return http.request(`/api/agent/sessions/${encodeURIComponent(id)}/rewind`, {
      method: "POST", body: JSON.stringify({ run_id: runId, restore_files: restoreFiles } satisfies RewindRequest),
    });
  }

  function updateSession(id: string, data: Partial<AgentSession>): Promise<AgentSession> {
    return http.request(`/api/agent/sessions/${encodeURIComponent(id)}`, {
      method: "PATCH", body: JSON.stringify(data),
    });
  }

  function launchRun(canvasId: string, kind: "coding", data: CodingRunRequest):
    Promise<RunLaunch> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/${kind}/runs`, {
      method: "POST", body: JSON.stringify(data),
    });
  }

  function getAgentRun(id: string): Promise<AgentRunDetail> {
    return http.request(`/api/agent/runs/${encodeURIComponent(id)}`);
  }

  function getAgentInbox(): Promise<AgentInboxItem[]> {
    return http.request("/api/agent/inbox", { cache: "no-store", signal: AbortSignal.timeout(10_000) });
  }

  function streamRunEvents(id: string, afterSeq: number, onEvent: (ev: AgentStreamEvent) => void, signal?: AbortSignal) {
    return streamRun(`/api/agent/runs/${encodeURIComponent(id)}/events?after_seq=${afterSeq}`,
      undefined, onEvent, signal);
  }

  function streamCodingAgent(
    canvasId: string,
    body: CodingRunRequest,
    onEvent: (ev: AgentStreamEvent) => void,
    signal?: AbortSignal
  ): Promise<void> {
    return streamRun(`/api/canvases/${encodeURIComponent(canvasId)}/coding/stream`, body, onEvent, signal);
  }

  async function streamRun(
    path: string,
    payload: object | undefined,
    onEvent: (ev: AgentStreamEvent) => void,
    signal?: AbortSignal
  ): Promise<void> {
    const res = await http.fetchResponse(path, {
      method: payload ? "POST" : "GET", body: JSON.stringify(payload), signal,
    });
    if (!res.body) throw new Error("Missing event stream");
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const rawLine of lines) {
        const line = rawLine.trim();
        if (!line.startsWith("data:")) continue;
        const jsonStr = line.slice(5).trim();
        if (!jsonStr) continue;
        try {
          onEvent(JSON.parse(jsonStr) as AgentStreamEvent);
        } catch {
          // ignore malformed SSE frame
        }
      }
    }
  }

  function listAgentRuns(canvasId: string, limit = 15, sessionId?: string): Promise<PersistedAgentRun[]> {
    const query = new URLSearchParams({ limit: String(limit) });
    if (sessionId) query.set("session_id", sessionId);
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/agent/runs?${query}`);
  }

  function uploadComposerAttachment(canvasId: string, file: File): Promise<ComposerAttachment> {
    const body = new FormData();
    body.append("file", file, file.name);
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/composer-attachments`, {
      method: "POST", body,
    });
  }

  function deleteComposerAttachment(canvasId: string, attachmentId: string): Promise<{ id: string; deleted: boolean }> {
    return http.request(
      `/api/canvases/${encodeURIComponent(canvasId)}/composer-attachments/${encodeURIComponent(attachmentId)}`,
      { method: "DELETE" },
    );
  }

  function composerAttachmentUrl(canvasId: string, attachmentId: string): string {
    const base = `${http.conn.baseUrl}/api/canvases/${encodeURIComponent(canvasId)}/composer-attachments/${encodeURIComponent(attachmentId)}`;
    return base;
  }

  async function fetchComposerAttachmentBlobUrl(canvasId: string, attachmentId: string): Promise<string> {
    const res = await http.fetchResponse(
      `/api/canvases/${encodeURIComponent(canvasId)}/composer-attachments/${encodeURIComponent(attachmentId)}`,
    );
    return URL.createObjectURL(await res.blob());
  }

  function queuePath(sessionId: string, itemId?: string) {
    const base = `/api/agent/sessions/${encodeURIComponent(sessionId)}/queue`;
    return itemId === undefined ? base : `${base}/${encodeURIComponent(itemId)}`;
  }

  function listQueuedTurns(sessionId: string) {
    return http.request<QueuedTurnItem[]>(queuePath(sessionId), { cache: "no-store" });
  }

  function enqueueTurn(sessionId: string, body: QueueCreate) {
    return http.request<QueuedTurnItem>(queuePath(sessionId), {
      method: "POST", body: JSON.stringify(body),
    });
  }

  function reorderQueuedTurns(sessionId: string, body: QueueReorder) {
    return http.request<QueuedTurnItem[]>(queuePath(sessionId) + "/reorder", {
      method: "POST", body: JSON.stringify(body),
    });
  }

  function editQueuedTurn(sessionId: string, itemId: string, body: QueuePatch) {
    return http.request<QueuedTurnItem>(queuePath(sessionId, itemId), {
      method: "PATCH", body: JSON.stringify(body),
    });
  }

  function deleteQueuedTurn(sessionId: string, itemId: string) {
    return http.request<QueuedTurnItem>(queuePath(sessionId, itemId), { method: "DELETE" });
  }

  function sendQueuedTurnNow(sessionId: string, itemId: string, body: SendNow = {}) {
    return http.request<QueueDelivery>(queuePath(sessionId, itemId) + "/send-now", {
      method: "POST", body: JSON.stringify(body),
    });
  }

  function steerTurn(runId: string, sessionId: string, turnId: string, text: string) {
    return http.request<SteerReceipt>(`/api/agent/runs/${encodeURIComponent(runId)}/steer`, {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, turn_id: turnId, text }),
    });
  }

  function cancelAgentRun(runId: string): Promise<{ run_id: string; cancelled: boolean }> {
    return http.request(`/api/agent/runs/${encodeURIComponent(runId)}/cancel`, {
      method: "POST",
    });
  }

  function approveAgentTool(
    runId: string,
    payload: {
      approval_id: string;
      approved: boolean;
      reason?: string;
      approve_all_in_run?: boolean;
    }
  ): Promise<{
    run_id: string;
    approval_id: string;
    approved: boolean;
    approve_all_in_run?: boolean;
  }> {
    return http.request(`/api/agent/runs/${encodeURIComponent(runId)}/approve`, {
      method: "POST",
      signal: AbortSignal.timeout(30_000),
      body: JSON.stringify(payload),
    });
  }

  function answerAgentQuestion(
    runId: string,
    payload: {
      question_id: string;
      attachments?: ComposerAttachmentRef[];
      answers: Array<{ question: string; selected: string[]; other_text?: string }>;
      skipped?: boolean;
    }
  ): Promise<{ run_id: string; question_id: string; skipped: boolean }> {
    return http.request(`/api/agent/runs/${encodeURIComponent(runId)}/answer`, {
      method: "POST",
      signal: AbortSignal.timeout(30_000),
      body: JSON.stringify(payload),
    });
  }

  function connectEvents(
    onEvent: (ev: RuntimeEvent) => void,
    onStatus: (connected: boolean) => void,
    sinceRev: () => number = () => 0
  ): () => void {
    const wsBase = http.conn.baseUrl.replace(/^http/, "ws");

    let ws: WebSocket | null = null;
    let disposed = false;
    let hasConnectedOnce = false;
    let backoffMs = 1000;
    let reconnectTimer: number | null = null;
    let pingTimer: number | null = null;

    const buildWsUrl = (reconnect: boolean): string => {
      const params: string[] = [];
      if (http.projectId) params.push("project_id=" + encodeURIComponent(http.projectId));
      if (http.conn.token) {
        params.push(`token=${encodeURIComponent(http.conn.token)}`);
      }
      if (reconnect) {
        params.push(`since_rev=${sinceRev()}`);
      }
      return `${wsBase}/ws/events${params.length ? `?${params.join("&")}` : ""}`;
    };

    const clearTimers = () => {
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      if (pingTimer !== null) {
        window.clearInterval(pingTimer);
        pingTimer = null;
      }
    };

    const connect = () => {
      if (disposed) return;
      ws = new WebSocket(buildWsUrl(hasConnectedOnce));

      ws.onopen = () => {
        if (disposed) return;
        hasConnectedOnce = true;
        backoffMs = 1000;
        onStatus(true);
        pingTimer = window.setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send("ping");
          }
        }, 25000);
      };

      ws.onmessage = (evt) => {
        if (disposed) return;
        try {
          const parsed = JSON.parse(String(evt.data)) as RuntimeEvent;
          if (parsed.event_type !== "pong") {
            onEvent(parsed);
          }
        } catch {
          // ignore malformed frame
        }
      };

      ws.onerror = () => {
        if (!disposed) onStatus(false);
      };

      ws.onclose = () => {
        clearTimers();
        if (!disposed) {
          onStatus(false);
          const delay = backoffMs;
          backoffMs = Math.min(15000, backoffMs * 2);
          reconnectTimer = window.setTimeout(connect, delay);
        }
      };
    };

    connect();

    return () => {
      disposed = true;
      clearTimers();
      ws?.close();
    };
  }

  return {
    forkSession, previewRewind, rewindSession, getSkills, listSessions, createSession, updateSession, launchRun, getAgentRun, getAgentInbox, streamRunEvents,
    streamCodingAgent, listAgentRuns, uploadComposerAttachment, deleteComposerAttachment,
    composerAttachmentUrl, fetchComposerAttachmentBlobUrl, steerTurn, steerCodex: steerTurn,
    cancelAgentRun, approveAgentTool,
    listQueuedTurns, reorderQueuedTurns, enqueueTurn, editQueuedTurn, deleteQueuedTurn, sendQueuedTurnNow,
    answerAgentQuestion, connectEvents,
  };
}
