import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { AgentRunTab } from "./AgentRunTab";
import { NodeInspectorTab } from "./NodeInspectorTab";

export function RightInspector() {
  const rightSidebarOpen = useWorkspaceStore((s) => s.rightSidebarOpen);
  const selectedNodeId = useCanvasStore((s) => s.selectedNodeId);
  const detail = useCanvasStore((s) => s.detail);
  const rightPanelMode = useInspectorStore((s) => s.rightPanelMode);
  const agentRunning = useInspectorStore((s) => s.agentRunning);

  if (!rightSidebarOpen || (!detail && !agentRunning)) return null;

  const showNodeDetails = Boolean(selectedNodeId) && rightPanelMode === "auto";

  return (
    <aside
      aria-label={showNodeDetails ? "Node details" : "Agent copilot"}
      className="flex w-[396px] shrink-0 flex-col border-l border-border-subtle bg-surface"
    >
      {showNodeDetails ? <NodeInspectorTab /> : <AgentRunTab />}
    </aside>
  );
}
