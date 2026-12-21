import type {
  BotRequest, Get, Post, Confirmation, Message, Model, Resolution, CoordinationEventRecord,
  CoordinationTaskRecord, ReviewOptions, ReviewPreview, ReviewEvent, DraftPlanItemInput,
  PendingDecisionItem, TaskDraftContextPreview, TaskDraftResponse, TaskSnapshot,
} from "./types";
import { type Transport } from "./transport";

export function taskApi(http: Transport) {
  function botHome(canvasId: string, body: BotRequest): Promise<Post["/api/canvases/{canvas_id}/bot-home"]["result"]> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/bot-home`, {
      method: "POST", body: JSON.stringify(body),
    });
  }

  function createTask(
    canvasId: string,
    body: Omit<Post["/api/canvases/{canvas_id}/tasks"]["body"], "items"> & { items?: Partial<DraftPlanItemInput>[] }
  ): Promise<TaskDraftResponse> {
    return http.request(`/api/canvases/${encodeURIComponent(canvasId)}/tasks`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  function listTasks(canvasId?: string): Promise<CoordinationTaskRecord[]> {
    const q = canvasId ? `?canvas_id=${encodeURIComponent(canvasId)}` : "";
    return http.request(`/api/tasks${q}`);
  }

  function previewTaskDraftContext(
    taskId: string,
    body: Model
  ): Promise<TaskDraftContextPreview> {
    return http.request(`/api/tasks/${encodeURIComponent(taskId)}/drafts/preview-context`, {
      method: "POST",
      body: JSON.stringify(body ?? {}),
    });
  }

  function generateTaskDraft(
    taskId: string,
    body: Model & { context_digest: string }
  ): Promise<TaskDraftResponse> {
    return http.request(`/api/tasks/${encodeURIComponent(taskId)}/drafts/generate`, {
      method: "POST",
      body: JSON.stringify(body ?? {}),
    });
  }

  function editTaskDraft(
    taskId: string,
    body: Omit<Post["/api/tasks/{task_id}/drafts"]["body"], "items"> & { items?: Partial<DraftPlanItemInput>[] }
  ): Promise<TaskDraftResponse> {
    return http.request(`/api/tasks/${encodeURIComponent(taskId)}/drafts`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  function confirmTask(
    taskId: string,
    body: Confirmation
  ): Promise<Record<string, unknown>> {
    return http.request(`/api/tasks/${encodeURIComponent(taskId)}/confirm`, {
      signal: AbortSignal.timeout(30_000),
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  function getTaskConfirmation(taskId: string, confirmationKey: string): Promise<Record<string, unknown>> {
    return http.request(
      `/api/tasks/${encodeURIComponent(taskId)}/confirmations/${encodeURIComponent(confirmationKey)}`,
      { cache: "no-store", signal: AbortSignal.timeout(10_000) },
    );
  }

  function getTaskSnapshot(taskId: string): Promise<Get["/api/tasks/{task_id}/snapshot"]["result"]> {
    return http.request(`/api/tasks/${encodeURIComponent(taskId)}/snapshot`);
  }

  function previewReview(taskId: string, body: ReviewOptions): Promise<ReviewPreview> {
    return http.request('/api/tasks/' + encodeURIComponent(taskId) + '/review/preview', {
      method: "POST", body: JSON.stringify(body), signal: AbortSignal.timeout(15_000),
    });
  }

  function reviewTask(taskId: string, body: ReviewOptions & { context_digest: string }): Promise<ReviewEvent> {
    return http.request('/api/tasks/' + encodeURIComponent(taskId) + '/review', {
      method: "POST", body: JSON.stringify(body), signal: AbortSignal.timeout(135_000),
    });
  }

  function listTaskMessages(
    taskId: string,
    after = 0,
    limit = 100
  ): Promise<{ events: CoordinationEventRecord[]; next_cursor: number; has_more: boolean }> {
    return http.request(
      `/api/tasks/${encodeURIComponent(taskId)}/messages?after=${after}&limit=${limit}`
    );
  }

  function postTaskMessage(
    taskId: string,
    body: Message
  ): Promise<CoordinationEventRecord> {
    return http.request(`/api/tasks/${encodeURIComponent(taskId)}/messages`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  function resolveTaskDecision(
    taskId: string,
    decisionId: string,
    body: Resolution
  ): Promise<PendingDecisionItem> {
    return http.request(
      `/api/tasks/${encodeURIComponent(taskId)}/decisions/${encodeURIComponent(decisionId)}/resolve`,
      { method: "POST", body: JSON.stringify(body), signal: AbortSignal.timeout(30_000) }
    );
  }

  function getTaskInputs(taskId: string, attemptId?: string): Promise<Record<string, unknown>> {
    const q = attemptId ? `?attempt_id=${encodeURIComponent(attemptId)}` : "";
    return http.request(`/api/tasks/${encodeURIComponent(taskId)}/inputs${q}`);
  }

  function getTaskEvidence(taskId: string, attemptId?: string): Promise<Record<string, unknown>> {
    const q = attemptId ? `?attempt_id=${encodeURIComponent(attemptId)}` : "";
    return http.request(`/api/tasks/${encodeURIComponent(taskId)}/evidence${q}`);
  }

  function verifyTaskItem(
    taskId: string,
    itemId: string,
    expectedAttempt: number,
    attemptId?: string
  ): Promise<TaskSnapshot> {
    return http.request(
      `/api/tasks/${encodeURIComponent(taskId)}/items/${encodeURIComponent(itemId)}/verify`,
      {
        method: "POST",
        body: JSON.stringify({
          expected_attempt: expectedAttempt,
          ...(attemptId ? { attempt_id: attemptId } : {}),
        }),
      }
    );
  }

  function retryTaskItem(
    taskId: string,
    itemId: string,
    expectedAttempt: number,
    attemptId?: string
  ): Promise<TaskSnapshot> {
    return http.request(
      `/api/tasks/${encodeURIComponent(taskId)}/items/${encodeURIComponent(itemId)}/retry`,
      {
        method: "POST",
        body: JSON.stringify({
          expected_attempt: expectedAttempt,
          ...(attemptId ? { attempt_id: attemptId } : {}),
        }),
      }
    );
  }

  function controlTask(taskId: string, action: "pause" | "resume" | "cancel"): Promise<TaskSnapshot> {
    return http.request(`/api/tasks/${encodeURIComponent(taskId)}/${action}`, {
      method: "POST",
    });
  }

  return {
    botHome, createTask, listTasks, previewTaskDraftContext, generateTaskDraft, editTaskDraft,
    confirmTask, getTaskConfirmation, getTaskSnapshot, previewReview, reviewTask, listTaskMessages,
    postTaskMessage, resolveTaskDecision, getTaskInputs, getTaskEvidence, verifyTaskItem,
    retryTaskItem, controlTask,
  };
}
