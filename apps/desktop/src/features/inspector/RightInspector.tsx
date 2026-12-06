import { cn } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { type InspectorTab, useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { AgentRunTab } from "./AgentRunTab";
import { CorpusProvenanceTab } from "./CorpusProvenanceTab";
import { NodeInspectorTab } from "./NodeInspectorTab";

export function RightInspector() {
  const locale = useWorkspaceStore((s) => s.locale);
  const rightSidebarOpen = useWorkspaceStore((s) => s.rightSidebarOpen);
  const selectedNodeId = useCanvasStore((s) => s.selectedNodeId);
  const detail = useCanvasStore((s) => s.detail);
  const activeTab = useInspectorStore((s) => s.activeTab);
  const setActiveTab = useInspectorStore((s) => s.setActiveTab);
  const agentRunning = useInspectorStore((s) => s.agentRunning);

  const t = TRANSLATIONS[locale];

  if (!rightSidebarOpen || !detail) return null;

  const tabs: Array<{ id: InspectorTab; label: string; dot?: boolean }> = [
    { id: "agent", label: t.tabAgent, dot: agentRunning },
    { id: "inspector", label: t.tabInspector },
    { id: "assets", label: t.tabCorpus },
  ];

  return (
    <aside
      aria-label={t.tabInspector}
      className="flex w-[372px] shrink-0 flex-col border-l border-border-subtle bg-surface"
    >
      {/* Streamlined 3-tab underline bar */}
      <div className="flex h-10 shrink-0 items-center justify-between border-b border-border-subtle px-4">
        <div role="tablist" aria-label="Inspector sections" className="flex h-full items-center gap-5">
          {tabs.map((tab) => {
            const isActive = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={isActive}
                onClick={() => setActiveTab(tab.id)}
                className={cn(
                  "relative inline-flex h-full items-center gap-1.5 text-xs transition-colors cursor-pointer",
                  isActive
                    ? "font-semibold text-ink-primary after:absolute after:bottom-0 after:left-0 after:right-0 after:h-[1.5px] after:rounded-full after:bg-ink-primary"
                    : "font-medium text-ink-muted hover:text-ink-primary"
                )}
              >
                <span>{tab.label}</span>
                {tab.dot && (
                  <span
                    className="h-1.5 w-1.5 rounded-full bg-accent-link"
                    aria-hidden="true"
                  />
                )}
              </button>
            );
          })}
        </div>

        {selectedNodeId && (
          <span className="max-w-[100px] truncate font-mono text-[11px] text-ink-faint">
            {selectedNodeId}
          </span>
        )}
      </div>

      {/* Tab Content */}
      <div className="flex min-h-0 flex-1 flex-col">
        {activeTab === "agent" && <AgentRunTab />}
        {activeTab === "inspector" && <NodeInspectorTab />}
        {activeTab === "assets" && <CorpusProvenanceTab />}
      </div>
    </aside>
  );
}
