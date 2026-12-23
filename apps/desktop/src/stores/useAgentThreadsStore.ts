import { resetDraftTools } from "../features/chat/composer/draftTools";
import { useComposerMediaStore } from "../features/chat/composer/useComposerMediaStore";
import { bufferEvent, cursor, syncSnapshot, useStreamingTextStore, withOutput } from "./useStreamingTextStore";
import { draftAction } from "../features/chat/composer/imeGuard";
import { reduceRun } from "./reduceRun";
import { replaceRecordEntries } from "./keyed";
import { runtimeSync } from "../runtime/runtimeSync";
import { launching, threadStream } from "./threadStream";
import { outputSnapshot } from "./threadDelivery";
import { decisionKey, type Threads, type ThreadRun, type ReplyState, type EventListener } from "./threadTypes";
export { decisionKey, type ThreadRun, type LiveStep } from "./threadTypes";
import { scope, streams as controllers, resetRegistry } from "../runtime/runRegistry";
import { create } from "zustand";
import type { MemCanvasApiClient } from "../api/client";
import type { AgentSession, AgentInboxItem, PendingDecisionItem, AgentQuestionItem, AgentStreamEvent } from "../api/types";
import { useWorkspaceStore } from "./useWorkspaceStore";

let inboxRevision = 0;
const queueRevisions = new Map<string, number>();
const sessionRevisions = new Map<string, number>();

function empty() {
  return { deliveryBySession: {}, rewoundBySession: {}, lastRunBySession: {}, queueBySession: {}, notesBySession: {}, replies: {}, composerBySession: {}, sessionsById: {}, runsById: {}, activeRunBySession: {}, draftsBySession: {}, inboxById: {} };
}

export function inboxKey(item: AgentInboxItem) {
  if (item.kind === "decision") return `decision:${item.interaction_id || item.decision_id}`;
  return `${item.run_id}:${item.kind === "approval" ? item.approval_id : item.question_id}`;
}

export const useAgentThreadsStore = create<Threads>((set, get) => {
  function bind(run: ThreadRun) {
    if (run.status === "rewound" || get().rewoundBySession[run.sessionId]?.has(run.id)) return;
    const activeRunBySession = { ...get().activeRunBySession };
    if (run.status === "running") activeRunBySession[run.sessionId] = run.id;
    else if (activeRunBySession[run.sessionId] === run.id) delete activeRunBySession[run.sessionId];
    if (run.status !== "running") {
      for (const [key, item] of Object.entries(get().inboxById))
        if (item.kind !== "decision" && item.run_id === run.id) removeItem(key);
      const controller = controllers.get(run.id);
      if (controller && run.record) {
        controllers.delete(run.id);
        controller.abort();
      }
    }
    const { lastRunBySession, runsById } = get();
    const last = runsById[lastRunBySession[run.sessionId]];
    const latest = run.status !== "running" && (!last || (run.startedAt ?? "") >= (last.startedAt ?? ""));
    set({
      lastRunBySession: latest ? { ...lastRunBySession, [run.sessionId]: run.id } : lastRunBySession,
      runsById: { ...get().runsById, [run.id]: run }, activeRunBySession: replaceRecordEntries(get().activeRunBySession, activeRunBySession) });
    if (run.status !== "running" && runsById[run.id]?.status === "running") useStreamingTextStore.getState().clearRun(run.id);
  }

  function receive(ev: AgentStreamEvent, listener?: EventListener) {
    const run = get().runsById[ev.run_id];
    if (!run || run.status !== "running" || (ev.seq != null && ev.seq <= cursor(run))) return;
    const gap = ev.seq != null && ev.seq > cursor(run) + 1;
    if (gap) {
      const { client, current } = scope();
      void client?.getAgentRun(run.id).then(snapshot => {
        const local = get().runsById[run.id];
        if (!current() || local?.status !== "running" || snapshot.run.session_id !== local.sessionId) return;
        if (snapshot.run.status !== "running") {
          bind({ ...withOutput(local), record: snapshot.run, status: snapshot.run.status });
        } else if (snapshot.streaming_text != null && snapshot.event_seq === cursor(local)) {
          const restored = { ...withOutput(local), ...outputSnapshot(snapshot),
            streamingText: snapshot.streaming_text.slice(-128_000), codexTurn: snapshot.codex_turn ?? undefined };
          syncSnapshot(restored);
          bind(restored);
        }
      }).catch(() => {});
      void get().refreshInbox().catch(() => {});
    }
    if (bufferEvent(ev, gap)) {
      listener?.(ev);
      return;
    }
    const next = reduceRun(withOutput(run), ev);
    if (ev.event_type === "step.started" || ev.event_type.startsWith("tool.")) syncSnapshot(next);
    const p = ev.payload;
    const ids = { run_id: run.id, session_id: run.sessionId, canvas_id: run.canvasId,
      call_id: String(p.call_id ?? "") };
    let item: AgentInboxItem | undefined;
    if (ev.event_type === "tool.approval_required") {
      item = { ...ids, kind: "approval", approval_id: String(p.approval_id), name: String(p.name),
        decline_feedback: typeof p.decline_feedback === "boolean" ? p.decline_feedback : undefined,
        args: (p.args as Record<string, unknown>) ?? {} };
    } else if (ev.event_type === "tool.question_required") {
      item = { ...ids, kind: "question", question_id: String(p.question_id),
        questions: (p.questions as AgentQuestionItem[]) ?? [] };
    }
    if (ev.event_type === "tool.interaction_resolved") {
      removeItem(`${run.id}:${String(p.interaction_id)}`);
    }
    if (item || ev.event_type === "tool.completed" || next.status !== "running") {
      const inboxById = { ...get().inboxById };
      if (item) inboxById[inboxKey(item)] = item;
      else for (const [key, pending] of Object.entries(inboxById)) {
        if (
          pending.kind !== "decision" &&
          pending.run_id === run.id &&
          (next.status !== "running" || pending.call_id === ids.call_id)
        ) {
          delete inboxById[key];
        }
      }
      inboxRevision++;
      set({ inboxById });
    }
    bind(next);
    listener?.(ev);
  }

  function removeItem(key: string) {
    inboxRevision++;
    const inboxById = { ...get().inboxById };
    delete inboxById[key];
    set({ inboxById });
  }

  function setReply(key: string, state?: ReplyState) {
    const replies = { ...get().replies };
    if (state) replies[key] = state;
    else delete replies[key];
    set({ replies });
  }

  function notifyTask(item?: PendingDecisionItem) {
    if (item) runtimeSync.decisionChanged(item);
  }

  // An interrupted acknowledgement is ambiguous. Read only this interaction from
  // the authoritative inbox, without replacing concurrent events from other runs.
  async function checkReply(key: string, decision?: PendingDecisionItem) {
    const { client, current } = scope();
    const stateKey = decision ? decisionKey(decision) : key;
    if (!client || get().replies[stateKey] !== "unknown") return;
    setReply(stateKey, "checking");
    try {
      const items = await client.getAgentInbox();
      if (!current()) return;
      const pending = items.some(i => inboxKey(i) === key &&
        (!decision || (i.kind === "decision" && decisionKey(i) === stateKey)));
      if (pending) setReply(stateKey);
      else {
        removeItem(key);
        setReply(stateKey, decision ? "closed" : undefined);
        notifyTask(decision);
      }
    } catch {
      if (current()) setReply(stateKey, "unknown");
    }
  }

  async function resolve(key: string, send: (client: MemCanvasApiClient) => Promise<unknown>,
    decision?: PendingDecisionItem, result?: "resolved" | "rejected") {
    const { client, current } = scope();
    const stateKey = decision ? decisionKey(decision) : key;
    if (!client || (!decision && !get().inboxById[key]) || get().replies[stateKey]) return;
    setReply(stateKey, "sending");
    try {
      await send(client);
    } catch (error) {
      if (!current()) return;
      setReply(stateKey, "unknown");
      await checkReply(key, decision);
      if (current() && !get().replies[stateKey] && (decision || get().inboxById[key])) throw error;
      return;
    }
    if (!current()) return;
    removeItem(key);
    setReply(stateKey, result);
    notifyTask(decision);
  }

  function saveSession(session: AgentSession) {
    const id = session.canvas_id;
    sessionRevisions.set(id, (sessionRevisions.get(id) ?? 0) + 1);
    set({ sessionsById: { ...get().sessionsById, [session.id]: session } });
  }

  return {
    ...empty(),
    reset() {
      resetRegistry();
      resetDraftTools();
      useComposerMediaStore.getState().resetAll();
      useStreamingTextStore.getState().reset();
      inboxRevision++;
      sessionRevisions.clear();
      queueRevisions.clear();
      launching.clear();
      set(empty());
    },
    configure(id, options) {
      set(state => ({ composerBySession: { ...state.composerBySession,
        [id]: { ...state.composerBySession[id], ...options } } }));
    },
    editNotes(id, update) {
      set(state => ({ notesBySession: { ...state.notesBySession, [id]: update(state.notesBySession[id] ?? []) } }));
    },
    setDraft: draftAction(set),
    async loadHistory(canvasId, sessionId) {
      const { client, current } = scope();
      if (!client?.listAgentRuns) return;
      const records = await client.listAgentRuns(canvasId, 100, sessionId);
      if (!current()) return;
      for (const record of records.reverse()) {
        if (!record.session_id || record.canvas_id !== canvasId) continue;
        const local = get().runsById[record.id];
        if (local && local.status !== "running") continue;
        if (record.status === "running") {
          void get().recoverRun(record.id).catch(() => {});
          continue;
        }
        bind(local ? { ...withOutput(local), record, status: record.status } : { id: record.id, sessionId: record.session_id, canvasId, prompt: record.prompt,
          mode: record.config?.mode === "code" ? "coding" : "agent",
          startedAt: record.created_at, lastSeq: 0, liveSteps: [], streamingText: "", streamingReasoning: "",
          record, status: record.status });
      }
    },
    async loadSessions(canvasId) {
      const { client, current } = scope();
      if (!client) return;
      const rev = (sessionRevisions.get(canvasId) ?? 0) + 1;
      sessionRevisions.set(canvasId, rev);
      const sessions = await client.listSessions(canvasId, true);
      if (!current() || rev !== sessionRevisions.get(canvasId)) return;
      const sessionsById = { ...get().sessionsById };
      for (const row of Object.values(sessionsById)) if (row.canvas_id === canvasId) delete sessionsById[row.id];
      for (const row of sessions) sessionsById[row.id] = row;
      set({ sessionsById: replaceRecordEntries(get().sessionsById, sessionsById) });
    },
    async createSession(canvasId, data) {
      const { client, current } = scope();
      if (!client) return;
      const session = await client.createSession(canvasId, data);
      if (!current()) return;
      saveSession(session);
      return session;
    },
    async updateSession(id, data) {
      const { client, current } = scope();
      if (!client) return;
      const session = await client.updateSession(id, data);
      if (current()) saveSession(session);
    },
    ...threadStream(get, bind, receive),
    async recoverRun(id) {
      const { client, current } = scope();
      // A run.started broadcast can outrun the POST response. Let the launching
      // view attach its own listener first, before claiming a recovery stream.
      if (launching.size) await Promise.allSettled([...launching]);
      if (!client || !current() || controllers.has(id)) return;
      const before = get().runsById[id];
      const revision = inboxRevision;
      const snapshot = await client.getAgentRun(id);
      const { run, pending_approvals, pending_questions, event_seq, streaming_text, gap, codex_turn } = snapshot;
      if (!current() || controllers.has(id) || !run.session_id || get().runsById[id] !== before) return;
      const ids = { run_id: id, session_id: run.session_id, canvas_id: run.canvas_id };
      const inboxById = { ...get().inboxById };
      for (const [key, item] of Object.entries(inboxById)) if (item.kind !== "decision" && item.run_id === id) delete inboxById[key];
      for (const item of pending_approvals) inboxById[`${id}:${item.approval_id}`] = { ...ids, ...item, kind: "approval" };
      for (const item of pending_questions) {
        // Escalated prompts are already represented by the versioned inbox decision.
        if (!item.decision_id) inboxById[`${id}:${item.question_id}`] = { ...ids, ...item, kind: "question" };
      }
      if (revision === inboxRevision) set({ inboxById });
      const old = before && withOutput(before);
      const restored: ThreadRun = { id, sessionId: run.session_id, canvasId: run.canvas_id, prompt: run.prompt, record: run, startedAt: run.created_at,
        mode: run.config?.mode === "code" ? "coding" : "agent", status: run.status,
        lastSeq: streaming_text != null ? event_seq ?? 0 : old?.lastSeq ?? event_seq ?? 0,
        gap: gap || old?.gap, liveSteps: old?.liveSteps ?? [], codexTurn: codex_turn ?? undefined,
        streamingText: streaming_text ?? old?.streamingText ?? "", ...outputSnapshot(snapshot) };
      if (run.status === "running") syncSnapshot(restored);
      bind(restored);
      if (run.status === "running") void get().reconnect(id).catch(() => {});
    },
    async refreshInbox() {
      const { client, current } = scope();
      if (!client) return;
      const revision = ++inboxRevision;
      const items = await client.getAgentInbox();
      if (!current() || revision !== inboxRevision) return;
      set({ inboxById: replaceRecordEntries(get().inboxById, Object.fromEntries(items.map(item => [inboxKey(item), item]))) });
      await Promise.all([...new Set(items.map(i => i.run_id))].map(id => get().recoverRun(id)));
    },
    checkReply,
    decide(item, data) {
      return resolve("decision:" + item.interaction_id,
        client => client.resolveTaskDecision(item.task_id, item.decision_id || item.id, data),
        item, data.action === "reject" ? "rejected" : "resolved");
    },
    approve(id, data) {
      return resolve(`${id}:${data.approval_id}`, client => client.approveAgentTool(id, data));
    },
    answer(id, data) {
      return resolve(`${id}:${data.question_id}`, client => client.answerAgentQuestion(id, data));
    },
    async refreshQueue(id) {
      const { client, current } = scope();
      if (!client?.listQueuedTurns) return;
      const revision = (queueRevisions.get(id) ?? 0) + 1;
      queueRevisions.set(id, revision);
      const items = await client.listQueuedTurns(id);
      if (!current() || queueRevisions.get(id) !== revision) return;
      set(state => ({ queueBySession: { ...state.queueBySession, [id]: items } }));
    },
    handleServerEvent(event) {
      if (event.event_type === "session.queue.updated") {
        const sid = event.payload?.session_id;
        if (typeof sid === "string") void get().refreshQueue(sid).catch(() => {});
        return;
      }
      if (!event.event_type.startsWith("agent.")) return;
      const id = event.payload?.run_id;
      if (typeof id !== "string") return;
      if (controllers.has(id)) {
        if (["agent.run.completed", "agent.run.failed", "agent.run.cancelled"].includes(event.event_type)) {
          const { current } = scope();
          const run = get().runsById[id];
          setTimeout(() => {
            if (current() && run && get().runsById[id]?.status === "running")
              void get().loadHistory(run.canvasId, run.sessionId).catch(() => {});
          }, 500);
        }
        return;
      }
      if (event.event_type.startsWith("agent.run.") || event.event_type.endsWith("_required") || event.event_type === "agent.tool.interaction_resolved") {
        void get().recoverRun(id).catch(() => {});
      }
    },
  };
});

useWorkspaceStore.subscribe((next, prev) => {
  if (next.client !== prev.client || next.workspace?.workspace_dir !== prev.workspace?.workspace_dir) {
    useAgentThreadsStore.getState().reset();
  }
});
