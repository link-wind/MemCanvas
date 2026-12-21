import { ChevronRight } from "lucide-react";
import { useState, type ReactNode } from "react";

type Props = {
  summary: string;
  icon?: ReactNode;
  children?: ReactNode;
  onOpen?: () => void;
};

export function EventRow({ summary, icon, children, onOpen }: Props) {
  const [expanded, setExpanded] = useState(false);
  const line = (
    <>
      {icon}
      <span>{summary}</span>
    </>
  );
  if (!children && !onOpen) return <div className="chat-line">{line}</div>;
  return (
    <>
      <button
        type="button"
        className="chat-line"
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
