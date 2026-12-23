import { ChevronRight } from "lucide-react";
import { useState, type ReactNode } from "react";

type Props = {
  summary: string;
  icon?: ReactNode;
  children?: ReactNode;
  onOpen?: () => void;
  visibility?: "coordinator_only" | "user_facing";
};

export function EventRow({ summary, icon, children, onOpen, visibility }: Props) {
  const [expanded, setExpanded] = useState(false);
  const line = (
    <>
      {icon}
      <span>{summary}</span>
    </>
  );
  if (!children && !onOpen) return <div className="chat-line" data-visibility={visibility}>{line}</div>;
  return (
    <>
      <button
        type="button"
        className="chat-line"
        data-visibility={visibility}
        title={summary}
        aria-expanded={children ? expanded : undefined}
        onClick={onOpen ?? (() => setExpanded(!expanded))}
      >
        {line}
        <ChevronRight size={13} />
      </button>
      {expanded && <div className="chat-detail">{children}</div>}
    </>
  );
}
