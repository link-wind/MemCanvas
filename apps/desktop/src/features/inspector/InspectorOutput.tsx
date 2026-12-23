import { ChevronRight } from "lucide-react";
import { useStreamingTextStore } from "../../stores/useStreamingTextStore";
import { MarkdownView } from "./MarkdownView";

export function InspectorAnswer({ id, ...props }: React.ComponentProps<typeof MarkdownView> & { id?: string | null }) {
  const text = useStreamingTextStore(s => id ? s.textByRun[id] : undefined);
  return <MarkdownView {...props} content={text ?? props.content} />;
}

export function InspectorReasoning({ id, fallback, locale }: { id?: string | null; fallback: string; locale: string }) {
  const text = useStreamingTextStore(s => id ? s.reasoningByRun[id] : undefined) ?? fallback;
  return text.trim() ? (
    <details className="mc-disclosure">
      <summary className="flex items-center gap-1.5 rounded-sm px-1.5 py-1.5 text-xs font-medium text-ink-muted transition-colors hover:bg-surface-subtle hover:text-ink-primary">
        <ChevronRight size={13} className="mc-chevron shrink-0" aria-hidden="true" />
        <span>{locale === "zh" ? "思考过程" : "Reasoning"}</span>
      </summary>
      <div className="mt-1 max-h-40 overflow-y-auto border-l border-border-subtle pl-3 py-1 text-xs leading-relaxed whitespace-pre-wrap text-ink-secondary">
        {text}
      </div>
    </details>
  ) : null;
}
