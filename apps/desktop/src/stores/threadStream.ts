import { cursor as streamCursor, withOutput } from "./useStreamingTextStore";
import type { AgentStreamEvent } from "../api/types";
import type { MemCanvasApiClient } from "../api/client";
import { scope, streams as controllers } from "../runtime/runRegistry";
import { delivered } from "./threadDelivery";
import type { EventListener, ThreadRun, Threads } from "./threadTypes";

export const launching = new Set<ReturnType<MemCanvasApiClient["launchRun"]>>();

export function threadStream(
  get: () => Threads,
  bind: (run: ThreadRun) => void,
  receive: (ev: AgentStreamEvent, listener?: EventListener) => void,
): Pick<Threads, "launch" | "reconnect"> {
  return {
    async launch(canvasId, mode, body, listener, onAccepted) {
      const { client, current } = scope();
      if (!client) return;
      const init = (id: string, sessionId: string, status: string, memoryHits?: ThreadRun["memoryHits"],
        handoff?: ThreadRun["handoff"], modelSwitch?: string) => {
        const { coding_agent, provider_instance_id, model, reasoning_effort, reset_context } = body;
        bind({ id, handoff, modelSwitch, selection: { attachments: body.attachments, coding_agent, provider_instance_id, model, reasoning_effort, reset_context },
          memoryHits, sessionId, canvasId, mode, prompt: body.prompt, status, startedAt: new Date().toISOString(),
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
            delivered(body.session_id ?? key, body.idempotency_key);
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
      delivered(sid, body.idempotency_key);
      onAccepted?.();
      if (controllers.has(id)) return;
      if (!get().runsById[id]) init(id, sid, status, response.memory_hits, response.handoff, response.model_switch);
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
      const run = get().runsById[id];
      if (run.disconnected) bind({ ...withOutput(run), disconnected: false });
      const valid = () => current() && controllers.get(id) === controller;
      try {
        let failures = 0;
        while (valid() && get().runsById[id]?.status === "running") {
          const cursor = streamCursor(get().runsById[id]);
          try {
            await client.streamRunEvents(id, cursor, ev => {
              if (valid() && ev.run_id === id) receive(ev, listener);
            }, controller.signal);
          } catch (error) {
            if (!valid()) return;
            if (failures >= 3) throw error;
          }
          if (!valid() || get().runsById[id]?.status !== "running") return;
          if (streamCursor(get().runsById[id]) > cursor) failures = 0;
          if (++failures > 3) return;
          await new Promise(resolve => setTimeout(resolve, 250 * failures));
        }
      } finally {
        if (valid()) {
          controllers.delete(id);
          const run = get().runsById[id];
          if (run?.status === "running") bind({ ...withOutput(run), disconnected: true });
        }
      }
    },
  };
}
