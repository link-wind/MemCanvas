import type { ComposerAttachment, CodingRunRequest, AgentRunDetail } from "../api/types";
import { ApiError } from "../api/transport";
import { scope } from "../runtime/runRegistry";
import { useAgentThreadsStore as threads } from "./useAgentThreadsStore";
import { useWorkspaceStore } from "./useWorkspaceStore";
import { useComposerMediaStore } from "../features/chat/composer/useComposerMediaStore";
import { composingDraft } from "../features/chat/composer/imeGuard";

export interface Delivery {
  body: CodingRunRequest;
  status: "sending" | "failed";
  error?: string;
  retry: () => Promise<void>;
  edit: () => void;
}

function update(sid: string, delivery?: Delivery) {
  threads.setState(s => ({ deliveryBySession: { ...s.deliveryBySession, [sid]: delivery } }));
}

// Preserve the exact payload (including media IDs and the idempotency key) across
// ambiguous network failures. Media references stay with the draft until acceptance.
export function deliver(body: CodingRunRequest, send: () => Promise<void>, draft: string) {
  const sid = body.session_id!;
  const { current } = scope();
  const delivery: Delivery = {
    body, status: "sending",
    edit() {
      if (!current() || composingDraft(sid)) return;
      const currentDraft = threads.getState().draftsBySession[sid];
      if (currentDraft && currentDraft !== draft) useComposerMediaStore.getState().pushHistory(sid, currentDraft);
      threads.getState().setDraft(sid, draft);
      update(sid);
    },
    async retry() {
      if (!current() || threads.getState().deliveryBySession[sid]?.status === "sending") return;
      update(sid, delivery);
      try {
        await send();
      } catch (e) {
        if (!current()) return;
        if (threads.getState().deliveryBySession[sid] !== delivery) throw e;
        const reason = e instanceof ApiError ? e.details?.reason : "";
        const error = [reason, e instanceof Error ? e.message : String(e)].filter(Boolean).join(" · ");
        update(sid, { ...delivery, status: "failed", error });
      } finally {
        if (current() && threads.getState().deliveryBySession[sid] === delivery) update(sid);
      }
    },
  };
  if (threads.getState().draftsBySession[sid] === draft) threads.getState().setDraft(sid, "");
  return delivery.retry();
}

export function delivered(sid: string, key?: string | null) {
  if (key && threads.getState().deliveryBySession[sid]?.body.idempotency_key === key) update(sid);
}

export function outputSnapshot(snapshot: AgentRunDetail) {
  return {
    ...(snapshot.streaming_tools ? { liveSteps: [{
      step: 1, compiled_tokens: 0, expansion_hint_count: 0, assistant_content: snapshot.streaming_text ?? "",
      tool_calls: snapshot.streaming_tools,
    }] } : {}),
    streamingReasoning: snapshot.streaming_reasoning ?? "",
    reasoningDuration: snapshot.reasoning_duration_ms ?? undefined,
    reasoningStart: snapshot.reasoning_active ? Date.now() - (snapshot.reasoning_duration_ms ?? 0) : undefined,
  };
}

export async function forkTurn(sid: string, runId: string) {
  const { client, current } = scope();
  if (!client) return;
  const session = await client.forkSession(sid, runId);
  if (!current()) return;
  threads.setState(s => ({ sessionsById: { ...s.sessionsById, [session.id]: session } }));
  useWorkspaceStore.getState().openAgentsSession(session.id, session.canvas_id);
}

export function hideRewound(sid: string, ids: string[]) {
  threads.setState(s => {
    const runsById = { ...s.runsById };
    const rewound = new Set(s.rewoundBySession[sid]);
    for (const id of ids) {
      delete runsById[id];
      rewound.add(id);
    }
    const lastRunBySession = { ...s.lastRunBySession };
    const last = Object.values(runsById).filter(r => r.sessionId === sid && r.status !== "running")
      .sort((a, b) => (a.startedAt ?? "").localeCompare(b.startedAt ?? "")).at(-1);
    if (last) lastRunBySession[sid] = last.id;
    else delete lastRunBySession[sid];
    return { runsById, lastRunBySession, rewoundBySession: { ...s.rewoundBySession, [sid]: rewound },
      notesBySession: { ...s.notesBySession, [sid]: s.notesBySession[sid]?.filter(n => !rewound.has(n.runId)) ?? [] } };
  });
}

export async function rewindTurn(sid: string, runId: string, restoreFiles: boolean, zh: boolean) {
  const { client, current } = scope();
  if (!client || composingDraft(sid)) return;
  const result = await client.rewindSession(sid, runId, restoreFiles);
  if (!current()) return;
  hideRewound(sid, result.rewound_run_ids);
  const media = useComposerMediaStore.getState();
  const draft = threads.getState().draftsBySession[sid];
  if (draft) media.pushHistory(sid, draft);
  media.clearSession(sid);
  for (const item of result.restored_attachments ?? []) {
    media.addAttachment(sid, { ...item as ComposerAttachment, status: "ready" });
  }
  threads.getState().setDraft(sid, result.prompt);
  const backup = result.pre_rewind_ref?.split("/").pop()?.slice(0, 8);
  const message = result.files_restored
    ? (zh ? "已回退对话并还原文件 · 备份 " : "Chat and files restored · Backup ") + backup
    : zh ? "已回退对话，文件保持不变" : "Chat rewound. Files kept.";
  useWorkspaceStore.getState().pushToast(message, "info");
  void threads.getState().refreshQueue(sid).catch(() => {});
}
