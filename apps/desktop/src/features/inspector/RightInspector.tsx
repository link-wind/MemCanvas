import { motion } from "motion/react";

import { FAST_TRANSITION, ResizeHandle } from "../../components/ui";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import {
  MAX_RIGHT_SIDEBAR_WIDTH,
  MIN_RIGHT_SIDEBAR_WIDTH,
  useWorkspaceStore,
} from "../../stores/useWorkspaceStore";
import { AgentRunTab } from "./AgentRunTab";
import { ContextInspectorTab } from "./ContextInspectorTab";
import { NodeInspectorTab } from "./NodeInspectorTab";

export function RightInspector({ embedded = false }: { embedded?: boolean }) {
  const locale = useWorkspaceStore((s) => s.locale);
  const rightSidebarOpen = useWorkspaceStore((s) => s.rightSidebarOpen);
  const rightSidebarWidth = useWorkspaceStore((s) => s.rightSidebarWidth);
  const setRightSidebarWidth = useWorkspaceStore((s) => s.setRightSidebarWidth);
  const resetRightSidebarWidth = useWorkspaceStore((s) => s.resetRightSidebarWidth);
  const selectedNodeId = useCanvasStore((s) => s.selectedNodeId);
  const detail = useCanvasStore((s) => s.detail);
  const rightPanelMode = useInspectorStore((s) => s.rightPanelMode);
  const agentRunning = useInspectorStore((s) => s.agentRunning);

  if ((!embedded && !rightSidebarOpen) || (!detail && !agentRunning)) return null;

  const showContextInspector = rightPanelMode === "context" && Boolean(detail);
  const showNodeDetails = !showContextInspector && Boolean(selectedNodeId) && rightPanelMode === "auto";
  const viewKey = showContextInspector ? "context" : showNodeDetails ? "node" : "agent";
  const panelLabel =
    locale === "zh"
      ? showContextInspector
        ? "AI 上下文预览"
        : showNodeDetails
          ? "节点详情"
          : "Agent 助手"
      : showContextInspector
        ? "AI context preview"
        : showNodeDetails
          ? "Node details"
          : "Agent copilot";

  return (
    <>
      {!embedded && <ResizeHandle
        ariaLabel={locale === "zh" ? "调整右侧面板宽度（双击还原）" : "Resize right panel (double-click to reset)"}
        value={rightSidebarWidth}
        min={MIN_RIGHT_SIDEBAR_WIDTH}
        max={MAX_RIGHT_SIDEBAR_WIDTH}
        direction={-1}
        onResize={setRightSidebarWidth}
        onReset={resetRightSidebarWidth}
      />}
      <aside
        aria-label={panelLabel}
        style={embedded ? undefined : { width: `${rightSidebarWidth}px` }}
        className="flex shrink-0 flex-col overflow-hidden border-l border-border-subtle bg-surface"
      >
        <motion.div
          key={viewKey}
          initial={{ opacity: 0, x: showNodeDetails ? 8 : -6 }}
          animate={{ opacity: 1, x: 0 }}
          transition={FAST_TRANSITION}
          className="flex min-h-0 flex-1 flex-col"
        >
          {showContextInspector ? (
            <ContextInspectorTab />
          ) : showNodeDetails ? (
            <NodeInspectorTab embedded={embedded} />
          ) : (
            <AgentRunTab />
          )}
        </motion.div>
      </aside>
    </>
  );
}
