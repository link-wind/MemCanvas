import { runtimeSync } from "../../runtime/runtimeSync";
import { useState } from "react";
import type { BotTask, DiffLineReference } from "../../api/types";
import { scope } from "../../runtime/runRegistry";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { reportError } from "../agents/dispatch";

export type Worker = BotTask["attempts"][number];

export function canFollowUp(worker?: Worker) {
  return (
    !!worker?.session_id &&
    ["completed", "verified", "awaiting_verification", "released"].includes(worker.status ?? "")
  );
}

export async function askWorker(
  taskId: string,
  attemptId: string,
  question: string,
  key: string,
  refs?: DiffLineReference[],
) {
  const { client, current } = scope();
  if (!client) throw new Error("Offline");
  const event = await client.followUpAttempt(taskId, attemptId, question, key, refs);
  if (!current()) return;
  runtimeSync.homeChanged(event.canvas_id);
  void useAgentThreadsStore.getState().recoverRun(String(event.payload.follow_up_run_id)).catch(reportError);
}

export function WorkerFollowUp({ taskId, worker, zh }: { taskId: string; worker: Worker; zh: boolean }) {
  const [open, setOpen] = useState(false);
  const [question, setQuestion] = useState("");
  const [sending, setSending] = useState(false);
  const [key, setKey] = useState("");
  const active = useAgentThreadsStore((s) => s.activeRunBySession[worker.session_id ?? ""]);
  if (!canFollowUp(worker)) return null;
  if (!open)
    return (
      <button className="chat-secondary" disabled={!!active} onClick={() => setOpen(true)}>
        {zh ? "继续追问" : "Follow up"}
      </button>
    );
  return (
    <form
      className="chat-note-form"
      onSubmit={async (e) => {
        e.preventDefault();
        if (sending || !question.trim() || active) return;
        setSending(true);
        try {
          await askWorker(taskId, worker.attempt_id, question.trim(), key);
          setQuestion("");
          setOpen(false);
        } catch (error) {
          reportError(error);
        } finally {
          setSending(false);
        }
      }}
    >
      <input
        autoFocus
        aria-label={zh ? "只读追问" : "Read-only follow-up"}
        maxLength={8000}
        placeholder={zh ? "向原工作者只读追问…" : "Ask the original worker…"}
        value={question}
        disabled={sending}
        onChange={(e) => {
          setQuestion(e.target.value);
          setKey(crypto.randomUUID());
        }}
      />
      <button className="chat-secondary" type="button" disabled={sending} onClick={() => setOpen(false)}>
        {zh ? "取消" : "Cancel"}
      </button>
      <button className="chat-primary" disabled={!!active || sending || !question.trim()}>
        {zh ? "发送追问" : "Ask"}
      </button>
    </form>
  );
}
