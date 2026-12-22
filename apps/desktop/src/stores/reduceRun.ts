import type { AgentRunResult, AgentStreamEvent, AgentTraceToolCall } from "../api/types";
import type { ThreadRun } from "./useAgentThreadsStore";

export function reduceRun(run: ThreadRun, ev: AgentStreamEvent): ThreadRun {
  const p = ev.payload;
  const next = { ...run, lastSeq: ev.seq ?? run.lastSeq, disconnected: false };
  if (typeof p.context_tokens === "number" && typeof p.context_window === "number") {
    next.context = { context_tokens: p.context_tokens, context_window: p.context_window };
  }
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
    next.streamingReasoning = "";
    next.reasoningStart = next.reasoningDuration = undefined;
    next.liveSteps = [...run.liveSteps, {
      step: ev.step, compiled_tokens: Number(p.compiled_tokens ?? 0),
      expansion_hint_count: Number(p.expansion_hint_count ?? 0), assistant_content: "", tool_calls: [],
    }];
  } else if (ev.event_type === "llm.delta") {
    const delta = String(p.content ?? "");
    next.streamingText = (next.streamingText + delta).slice(-128_000);
    if (run.streamingText.length + delta.length > 128_000) next.gap = true;
    if (p.reasoning && !run.streamingReasoning) next.reasoningStart = Date.now();
    next.streamingReasoning = (next.streamingReasoning + String(p.reasoning ?? "")).slice(0, 32768);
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
    const steps = run.liveSteps.length ? run.liveSteps : [{
      step: ev.step, compiled_tokens: 0, expansion_hint_count: 0, assistant_content: "", tool_calls: [],
    }];
    next.liveSteps = steps.map(s => {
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
  if (next.reasoningStart != null && (p.content || ev.event_type.startsWith("tool.") || next.status !== "running")) {
    next.reasoningDuration = Date.now() - next.reasoningStart;
    next.reasoningStart = undefined;
  }
  return next;
}
