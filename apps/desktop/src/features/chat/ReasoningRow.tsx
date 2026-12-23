import { revealOnMatch } from "./useThreadFind";
import { Brain, ChevronRight } from "lucide-react";
import { elapsedRef, pauseOffscreen } from "./domTimer";
import { useLiveStream } from "../../stores/useStreamingTextStore";
import { useChatDisclosure } from "./useChatDisclosure";

type Props = {
  runId: string;
  text: string;
  running?: boolean;
  started?: number;
  duration?: number | null;
  zh: boolean;
};

export function ReasoningRow({ runId, text, started, duration, zh, running }: Props) {
  const [open, setOpen] = useChatDisclosure("reasoning", runId);
  const reasoning = useLiveStream(!!running, s => s.reasoningByRun[runId]) ?? text;
  const timing = useLiveStream(!!running, s => s.timingByRun[runId]);
  if (!reasoning) return null;
  const live = timing ? timing.start : started;
  const seconds = Math.max(0, Math.round((timing?.duration ?? duration ?? 0) / 1000));
  return <div className="mc-reasoning">
    <button type="button" className="chat-line" aria-expanded={open} onClick={() => setOpen(!open)}>
      <Brain size={15} />
      <span ref={live != null ? pauseOffscreen : undefined} className={live != null ? "mc-shimmer" : undefined}>
        {live != null ? <>{zh ? "思考中…" : "Thinking…"} <span ref={elapsedRef(live)} /></>
          : (zh ? "已思考 " : "Thought for ") + seconds + "s"}
      </span>
      <ChevronRight size={13} />
    </button>
    <div data-find-fold ref={revealOnMatch(() => setOpen(true))} className="mc-thought" aria-hidden={!open}>
      <div><div className="chat-detail">{reasoning}</div></div>
    </div>
  </div>;
}
