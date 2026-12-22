import { Brain, ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";
import { useChatDisclosure } from "./useChatDisclosure";

type Props = {
  runId: string;
  text: string;
  started?: number;
  duration?: number | null;
  zh: boolean;
};

export function ReasoningRow({ runId, text, started, duration, zh }: Props) {
  const [open, setOpen] = useChatDisclosure("reasoning", runId);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (started == null) return;
    const timer = window.setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(timer);
  }, [started]);
  if (!text) return null;
  const live = started != null;
  const seconds = Math.max(0, Math.round((live ? now - started : duration ?? 0) / 1000));
  return <div className="mc-reasoning">
    <button type="button" className="chat-line" aria-expanded={open} onClick={() => setOpen(!open)}>
      <Brain size={15} />
      <span className={live ? "mc-shimmer" : undefined}>
        {live ? zh ? "思考中…" : "Thinking…" : zh ? "已思考" : "Thought for"} {seconds}s
      </span>
      <ChevronRight size={13} />
    </button>
    <div className="mc-thought" aria-hidden={!open}>
      <div><div className="chat-detail">{text}</div></div>
    </div>
  </div>;
}
