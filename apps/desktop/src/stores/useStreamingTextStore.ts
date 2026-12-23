import { create, useStore } from "zustand";
import type { AgentStreamEvent } from "../api/types";
import type { ThreadRun } from "./threadTypes";

interface Timing { start?: number; duration?: number }
interface Streaming {
  textByRun: Record<string, string>;
  reasoningByRun: Record<string, string>;
  phaseByRun: Record<string, string>;
  timingByRun: Record<string, Timing>;
  gapByRun: Record<string, boolean>;
  appendDelta(id: string, content: string, reasoning: string): void;
  setSnapshot(id: string, text: string, reasoning: string, timing?: Timing): void;
  setPhase(id: string, phase: string): void;
  clearRun(id: string): void;
  reset(): void;
}

const cursors = new Map<string, number>();
const empty = () => ({ textByRun: {}, reasoningByRun: {}, phaseByRun: {}, timingByRun: {}, gapByRun: {} });
function omit<T>(map: Record<string,T>, id: string) {
  if (!(id in map)) return map;
  const next = { ...map };
  delete next[id];
  return next;
}

export const useStreamingTextStore = create<Streaming>((set, get) => ({
  ...empty(),
  appendDelta(id, content, reasoning) {
    const s = get();
    const text = (s.textByRun[id] ?? "") + content;
    const thought = s.reasoningByRun[id] ?? "";
    let timing = s.timingByRun[id];
    if (reasoning && !thought) timing = { start: Date.now() };
    if (content && timing?.start != null) timing = { duration: Date.now() - timing.start };
    set({
      textByRun: content ? { ...s.textByRun, [id]: text.slice(-128_000) } : s.textByRun,
      reasoningByRun: reasoning ? { ...s.reasoningByRun, [id]: (thought + reasoning).slice(0, 32768) } : s.reasoningByRun,
      timingByRun: timing && timing !== s.timingByRun[id] ? { ...s.timingByRun, [id]: timing } : s.timingByRun,
      phaseByRun: content || reasoning ? omit(s.phaseByRun, id) : s.phaseByRun,
      gapByRun: text.length > 128_000 ? { ...s.gapByRun, [id]: true } : s.gapByRun,
    });
  },
  setSnapshot(id, text, reasoning, timing = {}) {
    set(s => ({
      textByRun: { ...s.textByRun, [id]: text.slice(-128_000) },
      reasoningByRun: { ...s.reasoningByRun, [id]: reasoning.slice(0, 32768) },
      timingByRun: { ...s.timingByRun, [id]: timing },
      phaseByRun: omit(s.phaseByRun, id),
    }));
  },
  setPhase(id, phase) {
    set(s => ({ phaseByRun: phase ? { ...s.phaseByRun, [id]: phase } : omit(s.phaseByRun, id) }));
  },
  clearRun(id) {
    cursors.delete(id);
    set(s => ({
      textByRun: omit(s.textByRun, id), reasoningByRun: omit(s.reasoningByRun, id),
      phaseByRun: omit(s.phaseByRun, id), timingByRun: omit(s.timingByRun, id),
      gapByRun: omit(s.gapByRun, id),
    }));
  },
  reset() {
    cursors.clear();
    set(empty());
  },
}));

const stream = useStreamingTextStore.getState;
// Completed rows stay mounted to preserve selections. Detach their listeners
// entirely so the cost of a token does not grow with the transcript length.
const idle = {
  getState: useStreamingTextStore.getInitialState,
  getInitialState: useStreamingTextStore.getInitialState,
  subscribe: () => () => {},
};

export function useLiveStream<T>(active: boolean, select: (s: Streaming) => T) {
  return useStore(active ? useStreamingTextStore : idle, select);
}

export function cursor(run: ThreadRun) {
  return Math.max(cursors.get(run.id) ?? 0, run.lastSeq);
}

// Only structural events materialize the active step into the thread snapshot.
export function withOutput(run: ThreadRun): ThreadRun {
  const { id } = run;
  const s = stream();
  const text = s.textByRun[id] ?? run.streamingText;
  const timing = s.timingByRun[id];
  return {
    ...run, lastSeq: cursor(run), gap: run.gap || s.gapByRun[id], streamingText: text,
    streamingReasoning: s.reasoningByRun[id] ?? run.streamingReasoning,
    ...(timing && { reasoningStart: timing.start, reasoningDuration: timing.duration }),
    liveSteps: text === run.streamingText ? run.liveSteps : run.liveSteps.map((step, i) =>
      i === run.liveSteps.length - 1 ? { ...step, assistant_content: text } : step),
  };
}

export function bufferEvent(ev: AgentStreamEvent, gap: boolean) {
  const { run_id: id, payload: p, event_type: type } = ev;
  if (gap) useStreamingTextStore.setState(s => ({ gapByRun: { ...s.gapByRun, [id]: true } }));
  if (type === "llm.delta" || type === "coding.phase") {
    if (ev.seq != null) cursors.set(id, ev.seq);
    if (type === "llm.delta") stream().appendDelta(id, String(p.content ?? ""), String(p.reasoning ?? ""));
    else stream().setPhase(id, String(p.phase ?? ""));
    return true;
  }
  if (type.startsWith("tool.") && stream().phaseByRun[id]) stream().setPhase(id, "");
  return false;
}

export function syncSnapshot(run: ThreadRun) {
  cursors.delete(run.id);
  stream().setSnapshot(run.id, run.streamingText, run.streamingReasoning, {
    start: run.reasoningStart, duration: run.reasoningDuration,
  });
}
