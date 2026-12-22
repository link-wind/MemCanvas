import { ChevronDown, ChevronUp } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { AgentInboxItem } from "../../api/types";

function summarize(item: AgentInboxItem, zh: boolean): { badge: string; text: string } {
  if (item.kind === "approval") {
    return {
      badge: zh ? "待审批" : "Approval needed",
      text: item.name,
    };
  }
  if (item.kind === "question") {
    return {
      badge: zh ? "待回复" : "Question",
      text: item.questions[0]?.question || (zh ? "等待确认" : "Awaiting answer"),
    };
  }
  return {
    badge: zh ? "待决策" : "Decision",
    text: item.prompt,
  };
}

export function DockedPromptCard({
  items,
  zh,
  restoreFocus = true,
  renderItem,
}: {
  items: [string, AgentInboxItem][];
  zh: boolean;
  restoreFocus?: boolean;
  renderItem: (item: AgentInboxItem) => ReactNode;
}) {
  const [collapsed, setCollapsed] = useState(false);
  const hostRef = useRef<HTMLDivElement>(null);
  const scopeRef = useRef<Element | null>(null);
  const prevCount = useRef(items.length);
  const firstKey = items[0]?.[0];

  // Auto-expand whenever a new prompt arrives so urgent requests are never hidden.
  useEffect(() => {
    if (firstKey) setCollapsed(false);
  }, [firstKey]);

  // Capture container while mounted and return focus to composer editor on resolution.
  useEffect(() => {
    if (items.length > 0) {
      scopeRef.current = hostRef.current?.closest(".desk-pane, main") ?? null;
    } else if (prevCount.current > 0 && restoreFocus) {
      const field = scopeRef.current?.querySelector<HTMLElement>(
        ".desk-compose [role=textbox][contenteditable=true]",
      );
      field?.focus({ preventScroll: true });
    }
    prevCount.current = items.length;
  }, [items.length, restoreFocus]);

  if (!items.length) return null;

  const [activeKey, activeItem] = items[0];
  const info = summarize(activeItem, zh);

  return (
    <div ref={hostRef} className="chat-column mc-docked-prompts">
      <section
        className={"chat-card desk-question mc-docked-card" + (collapsed ? " is-collapsed" : "")}
        data-question={activeKey}
        tabIndex={-1}
      >
        <div className="mc-docked-head">
          <span className="mc-docked-title">
            <i className="chat-dot" />
            <strong>{info.badge}</strong>
            {items.length > 1 && <small>1 / {items.length}</small>}
            {collapsed && <span className="mc-docked-preview">{info.text}</span>}
          </span>
          <button
            type="button"
            className="chat-secondary"
            aria-expanded={!collapsed}
            onClick={() => setCollapsed((v) => !v)}
          >
            {collapsed ? (
              <>
                <ChevronUp size={13} />
                {zh ? "展开处理" : "Expand"}
              </>
            ) : (
              <>
                <ChevronDown size={13} />
                {zh ? "收起查看对话" : "Collapse to view chat"}
              </>
            )}
          </button>
        </div>
        {(!collapsed || activeItem.kind === "question") &&
          <div key={activeKey} hidden={collapsed} className="mc-docked-body">{renderItem(activeItem)}</div>}
      </section>
    </div>
  );
}
