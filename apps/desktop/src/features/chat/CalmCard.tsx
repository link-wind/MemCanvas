import type { ReactNode } from "react";

type Action = { label: string; onClick: () => void; disabled?: boolean };

export function CalmCard({
  children,
  primary,
  secondary = [],
  questionId,
}: {
  children: ReactNode;
  primary?: Action;
  secondary?: Action[];
  questionId?: string;
}) {
  return (
    <section className="chat-card desk-question" data-question={questionId} tabIndex={-1}>
      {children}
      {(primary || secondary.length > 0) && (
        <div className="desk-actions">
          {primary && (
            <button
              type="button"
              className="chat-primary"
              disabled={primary.disabled}
              onClick={primary.onClick}
            >
              {primary.label}
            </button>
          )}
          {secondary.map((action) => (
            <button
              type="button"
              key={action.label}
              className="chat-secondary"
              disabled={action.disabled}
              onClick={action.onClick}
            >
              {action.label}
            </button>
          ))}
        </div>
      )}
    </section>
  );
}
