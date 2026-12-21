import { replaceRecordEntries } from "./keyed";
import { runtimeSync } from "../runtime/runtimeSync";
import type { DiffNote } from "../features/chat/diffNotes";
import { scope, streams as controllers, resetRegistry } from "../runtime/runRegistry";
import { create } from "zustand";
import type { MemCanvasApiClient } from "../api/client";
import type {
  AgentInboxItem, PendingDecisionItem, AgentQuestionItem, AgentRunResult, AgentSession,
  AgentStreamEvent, AgentTraceToolCall, CodexTurn, CodingRunRequest, CodingTransport, CodingPermissionMode, PersistedAgentRun, ServerEvent,
} from "../api/types";
import { useWorkspaceStore } from "./useWorkspaceStore";

export interface LiveStep {
  step: number;
  compiled_tokens: number;
  expansion_hint_count: number;
  assistant_content: string;
  tool_calls: AgentTraceToolCall[];
}

export interface ThreadRun {
  memoryHits?: PersistedAgentRun["memory_hits"];
  codexTurn?: CodexTurn;
  error?: string;
  startedAt?: string;
  finishedAt?: string;
  id: string;
  sessionId: string;
  canvasId: string;
  prompt: string;
  mode: "agent" | "coding";
  status: string;
  lastSeq: number;
  streamingText: string;
  streamingReasoning: string;
  liveSteps: LiveStep[];
  result?: AgentRunResult;
  record?: PersistedAgentRun;
  disconnected?: boolean;
  gap?: boolean;
}

type EventListener = (event: AgentStreamEvent) => void;
type Approval = Parameters<MemCanvasApiClient["approveAgentTool"]>[1];
type Answer = Parameters<MemCanvasApiClient["answerAgentQuestion"]>[1];
interface ComposerOptions {
  location?: CodingRunRequest["execution_location"];
  transport?: CodingTransport;
  permission?: CodingPermissionMode;
  model?: string;
}

type ReplyState = "sending" | "checking" | "unknown" | "closed" | "resolved" | "rejected";
type DecisionReply = Parameters<MemCanvasApiClient["resolveTaskDecision"]>[2];

export function decisionKey(item: PendingDecisionItem) {
  return JSON.stringify([item.canvas_id, item.task_id, item.attempt_id, item.interaction_id, item.version]);
}

interface Threads {
  notesBySession: Record<string, DiffNote[]>;
  editNotes(id: string, update: (notes: DiffNote[]) => DiffNote[]): void;
  replies: Record<string, ReplyState>;
  decide(item: PendingDecisionItem, body: DecisionReply): Promise<void>;
  checkReply(key: string, decision?: PendingDecisionItem): Promise<void>;
  composerBySession: Record<string, ComposerOptions>;
  configure(sessionId: string, options: ComposerOptions): void;
  sessionsById: Record<string, AgentSession>;
  runsById: Record<string, ThreadRun>;
  activeRunBySession: Record<string, string>;
  draftsBySession: Record<string, string>;
  inboxById: Record<string, AgentInboxItem>;
  setDraft(sessionId: string, text: string): void;
  loadHistory(canvasId: string, sessionId?: string): Promise<void>;
  loadSessions(canvasId: string): Promise<void>;
  createSession(canvasId: string, data: Partial<AgentSession>): Promise<AgentSession | undefined>;
  updateSession(id: string, data: Partial<AgentSession>): Promise<void>;
  launch(canvasId: string, mode: "coding", body: CodingRunRequest,
    listener?: EventListener, onAccepted?: () => void): Promise<void>;
  reconnect(runId: string, listener?: EventListener): Promise<void>;
  refreshInbox(): Promise<void>;
  recoverRun(runId: string): Promise<void>;
  approve(runId: string, data: Approval): Promise<void>;
  answer(runId: string, data: Answer): Promise<void>;
  handleServerEvent(event: ServerEvent): void;
  reset(): void;
}

const launching = new Set<ReturnType<MemCanvasApiClient["launchRun"]>>();
let inboxRevision = 0;
const sessionRevisions = new Map<string, number>();

function empty() {
  return { notesBySession: {}, replies: {}, composerBySession: {}, sessionsById: {}, runsById: {}, activeRunBySession: {}, draftsBySession: {}, inboxById: {} };
}

export function inboxKey(item: AgentInboxItem) {
  if (item.kind === "decision") return `decision:${item.interaction_id || item.decision_id}`;
  return `${item.run_id}:${item.kind === "approval" ? item.approval_id : item.question_id}`;
}

function reduceRun(run: ThreadRun, ev: AgentStreamEvent): ThreadRun {
  const p = ev.payload;
  const next = { ...run, lastSeq: ev.seq ?? run.lastSeq, disconnected: false };
  if (ev.event_type === "coding.turn_ready") {
    next.codexTurn = {
      turn_id: String(p.turn_id), model: String(p.model), can_steer: p.can_steer === true,
      permission_mode: p.permission_mode === "auto" || p.permission_mode === "ask" ? p.permission_mode : "read-only",
      execution_location: p.execution_location === "worktree" ? "worktree" : "direct",
      accepted_inputs: [],
    };
  } else if (ev.event_type === "coding.input_accepted" && run.codexTurn && p.turn_id === run.codexTurn.turn_id) {
    next.codexTurn = { ...run.codexTurn, accepted_inputs: [...run.codexTurn.accepted_inputs, String(p.text)] };
  } else if (ev.event_type === "step.started") {
    next.streamingText = "";
    next.liveSteps = [...run.liveSteps, {
      step: ev.step, compiled_tokens: Number(p.compiled_tokens ?? 0),
      expansion_hint_count: Number(p.expansion_hint_count ?? 0), assistant_content: "", tool_calls: [],
    }];
  } else if (ev.event_type === "llm.delta") {
    const delta = String(p.content ?? "");
    next.streamingText = (next.streamingText + delta).slice(-128_000);
    if (run.streamingText.length + delta.length > 128_000) next.gap = true;
    next.streamingReasoning = (next.streamingReasoning + String(p.reasoning ?? "")).slice(-128_000);
    if (delta) next.liveSteps = run.liveSteps.map(s => s.step === ev.step
      ? { ...s, assistant_content: (s.assistant_content + delta).slice(-128_000) } : s);
  } else if (ev.event_type === "tool.called" || ev.event_type === "tool.completed") {
    const running = ev.event_type === "tool.called";
    const ok = running || Boolean(p.ok);
    const call: AgentTraceToolCall = {
      call_id: String(p.call_id ?? ""), name: String(p.name ?? ""), ok,
      args: (p.args as Record<string, unknown>) ?? {}, status: running ? "running" : ok ? "ok" : "error",
      token_cost: Number(p.token_cost ?? 0),
      duration_ms: typeof p.duration_ms === "number" ? p.duration_ms : undefined,
      error: typeof p.error === "string" ? p.error : undefined,
      summary: p.summary as Record<string, unknown> | undefined,
    };
    next.liveSteps = run.liveSteps.map(s => {
      if (s.step !== ev.step) return s;
      const calls = [...s.tool_calls];
      const index = call.call_id ? calls.findIndex(c => c.call_id === call.call_id) : -1;
      if (index === -1) calls.push(call);
      else calls[index] = call;
      return { ...s, tool_calls: calls };
    });
  } else if (["run.completed", "run.failed", "run.cancelled"].includes(ev.event_type)) {
    next.finishedAt = ev.timestamp;
    next.status = ev.event_type.slice(4);
    next.result = p.result as AgentRunResult | undefined;
    if (p.error) next.error = String(p.error);
  }
  return next;
}

export const useAgentThreadsStore = create<Threads>((set, get) => {
  function bind(run: ThreadRun) {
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
    set({ runsById: { ...get().runsById, [run.id]: run }, activeRunBySession: replaceRecordEntries(get().activeRunBySession, activeRunBySession) });
  }

  function receive(ev: AgentStreamEvent, listener?: EventListener) {
    const run = get().runsById[ev.run_id];
    if (!run || run.status !== "running" || (ev.seq != null && ev.seq <= run.lastSeq)) return;
    const next = reduceRun(run, ev);
    if (ev.seq != null && ev.seq > run.lastSeq + 1) {
      next.gap = true;
      const { client, current } = scope();
      void client?.getAgentRun(run.id).then(snapshot => {
        const local = get().runsById[run.id];
        if (!current() || local?.status !== "running" || snapshot.run.session_id !== local.sessionId) return;
        if (snapshot.run.status !== "running") {
          bind({ ...local, record: snapshot.run, status: snapshot.run.status });
        } else if (snapshot.streaming_text != null && snapshot.event_seq === local.lastSeq) {
          bind({ ...local, streamingText: snapshot.streaming_text.slice(-128_000), codexTurn: snapshot.codex_turn ?? undefined });
        }
      }).catch(() => {});
      void get().refreshInbox().catch(() => {});
    }
    const p = ev.payload;
    const ids = { run_id: run.id, session_id: run.sessionId, canvas_id: run.canvasId,
      call_id: String(p.call_id ?? "") };
    let item: AgentInboxItem | undefined;
    if (ev.event_type === "tool.approval_required") {
      item = { ...ids, kind: "approval", approval_id: String(p.approval_id), name: String(p.name),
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
      inboxRevision++;
      sessionRevisions.clear();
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
    setDraft(id, text) {
      set({ draftsBySession: { ...get().draftsBySession, [id]: text } });
    },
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
        bind({ id: record.id, sessionId: record.session_id, canvasId, record, prompt: record.prompt,
          mode: record.config?.mode === "code" ? "coding" : "agent", status: record.status,
          startedAt: record.created_at, lastSeq: 0, liveSteps: [], streamingText: "", streamingReasoning: "" });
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
    async launch(canvasId, mode, body, listener, onAccepted) {
      const { client, current } = scope();
      if (!client) return;
      const init = (id: string, sessionId: string, status: string, memoryHits?: ThreadRun["memoryHits"]) => {
        bind({ id, memoryHits, sessionId, canvasId, mode, prompt: body.prompt, status, startedAt: new Date().toISOString(),
          lastSeq: 0, liveSteps: [], streamingText: "", streamingReasoning: "" });
      };
      // Older desktop clients only expose the combined launch/stream methods.
      if (!client.launchRun) {
        const controller = new AbortController();
        let key = crypto.randomUUID() as string;
        controllers.set(key, controller);
        const onEvent = (ev: AgentStreamEvent) => {
          if (!current() || controller.signal.aborted) return;
          if (key !== ev.run_id) {
            if (get().runsById[key]) return;
            controllers.delete(key);
            key = ev.run_id;
            controllers.set(key, controller);
            onAccepted?.();
            init(key, body.session_id ?? key, "running");
          }
          receive(ev, listener);
        };
        try {
          await client.streamCodingAgent(canvasId, body, onEvent, controller.signal);
        } finally {
          if (controllers.get(key) === controller) controllers.delete(key);
        }
        return;
      }
      const request = client.launchRun(canvasId, mode, {
        ...body, idempotency_key: body.idempotency_key ?? crypto.randomUUID(),
      });
      launching.add(request);
      let response;
      try {
        response = await request;
      } finally {
        launching.delete(request);
      }
      const { run_id: id, session_id: sid, status } = response;
      if (!current()) return;
      onAccepted?.();
      if (controllers.has(id)) return;
      if (!get().runsById[id]) init(id, sid, status, response.memory_hits);
      if (!get().sessionsById[sid]) void get().loadSessions(canvasId).catch(() => {});
      if (get().draftsBySession[sid] === body.prompt) get().setDraft(sid, "");
      if (status === "running") await get().reconnect(id, listener);
      else await get().recoverRun(id);
    },
    async reconnect(id, listener) {
      const { client, current } = scope();
      if (!client || get().runsById[id]?.status !== "running") return;
      if (controllers.has(id)) return;
      const controller = new AbortController();
      controllers.set(id, controller);
      const valid = () => current() && controllers.get(id) === controller;
      try {
        let failures = 0;
        while (valid() && get().runsById[id]?.status === "running") {
          const cursor = get().runsById[id].lastSeq;
          try {
            await client.streamRunEvents(id, cursor, ev => {
              if (valid() && ev.run_id === id) receive(ev, listener);
            }, controller.signal);
          } catch (error) {
            if (!valid()) return;
            if (failures >= 3) throw error;
          }
          if (!valid() || get().runsById[id].status !== "running") return;
          if (get().runsById[id].lastSeq > cursor) failures = 0;
          if (++failures > 3) return;
          await new Promise(resolve => setTimeout(resolve, 250 * failures));
        }
      } finally {
        if (valid()) {
          controllers.delete(id);
          const run = get().runsById[id];
          if (run.status === "running") bind({ ...run, disconnected: true });
        }
      }
    },
    async recoverRun(id) {
      const { client, current } = scope();
      // A run.started broadcast can outrun the POST response. Let the launching
      // view attach its own listener first, before claiming a recovery stream.
      if (launching.size) await Promise.allSettled([...launching]);
      if (!client || !current() || controllers.has(id)) return;
      const before = get().runsById[id];
      const revision = inboxRevision;
      const { run, pending_approvals, pending_questions, event_seq, streaming_text, gap, codex_turn } = await client.getAgentRun(id);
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
      const old = get().runsById[id];
      bind({ id, sessionId: run.session_id, canvasId: run.canvas_id, prompt: run.prompt, record: run, startedAt: run.created_at,
        mode: run.config?.mode === "code" ? "coding" : "agent", status: run.status,
        lastSeq: streaming_text != null ? event_seq ?? 0 : old?.lastSeq ?? event_seq ?? 0,
        gap: gap || old?.gap, liveSteps: old?.liveSteps ?? [], codexTurn: codex_turn ?? undefined,
        streamingText: streaming_text ?? old?.streamingText ?? "", streamingReasoning: old?.streamingReasoning ?? "" });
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
    handleServerEvent(event) {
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
