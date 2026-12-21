import { createThread } from "../agents/dispatch";

import {
  BookOpen, Bot, CheckCircle2, FolderArchive, Layers, LayoutGrid, Link2, Maximize2, Pin,
  SlidersHorizontal, Trash2, Zap,
} from "lucide-react";
import type { NodeKind } from "../../api/types";
import { type ContextMenuItem } from "./CanvasContextMenu";
import { prefersReducedMotion } from "./boardStyles";
import { type useBoardPreview } from "./useBoardPreview";

export function boardContextMenu(model: NonNullable<ReturnType<typeof useBoardPreview>>) {
  const {
    fitView, locale, pushToast, setRightSidebarOpen, detail, setSelectedNodeId, createNodeAt,
    archiveNode, toggleNodePinToContext, compactSubcanvas, runTraceImpact, startLinkMode,
    askAgentAboutNode, setRightPanelMode, isReplay, activeNodes, multiSelectedIds, contextMenu,
    clearMultiSelection, handleAutoLayout,
  } = model;
  if (!detail) return null;

  const nodeTitleById = new Map(activeNodes.map((n) => [n.id, n.title]));
  const nodeById = new Map(activeNodes.map((n) => [n.id, n]));
  const multiSelectedNodes = multiSelectedIds
    .map((id) => nodeById.get(id))
    .filter((n): n is NonNullable<typeof n> => Boolean(n));
  const canCompactSelection =
    multiSelectedNodes.length >= 2 && multiSelectedNodes.every((n) => n.kind !== "capsule");

  const contextMenuItems: ContextMenuItem[] = (() => {
    if (!contextMenu) return [];
    const zh = locale === "zh";
    if (contextMenu.kind === "pane") {
      const { flowPos } = contextMenu;
      const createQuick = (kind: NodeKind, title: string) => {
        void createNodeAt(
          { x: flowPos.x - 130, y: flowPos.y - 45 },
          { kind, title, progress: "planned" }
        ).then((created) => {
          if (created) {
            setRightPanelMode("auto");
            setRightSidebarOpen(true);
          }
        });
      };
      return [
        {
          id: "new-module",
          label: zh ? "在此新建模块" : "New Module Here",
          icon: <Layers size={13} aria-hidden="true" />,
          disabled: isReplay,
          onSelect: () => createQuick("module", zh ? "未命名模块" : "Untitled Module"),
        },
        {
          id: "new-decision",
          label: zh ? "在此新建决策" : "New Decision Here",
          icon: <CheckCircle2 size={13} aria-hidden="true" />,
          disabled: isReplay,
          onSelect: () => createQuick("decision", zh ? "未命名决策" : "Untitled Decision"),
        },
        {
          id: "new-evidence",
          label: zh ? "在此新建约束/依据" : "New Evidence Here",
          icon: <BookOpen size={13} aria-hidden="true" />,
          disabled: isReplay,
          onSelect: () => createQuick("evidence", zh ? "未命名依据" : "Untitled Evidence"),
        },
        {
          id: "auto-layout",
          label: zh ? "按架构自动整理" : "Auto Layout",
          icon: <LayoutGrid size={13} aria-hidden="true" />,
          dividerBefore: true,
          disabled: isReplay || activeNodes.length === 0,
          onSelect: () => void handleAutoLayout(),
        },
        {
          id: "fit-view",
          label: zh ? "适配画布视野" : "Fit View",
          icon: <Maximize2 size={13} aria-hidden="true" />,
          shortcut: "F",
          onSelect: () =>
            void fitView({
              padding: { top: "64px", right: "48px", bottom: "96px", left: "48px" },
              maxZoom: 1,
              duration: prefersReducedMotion() ? 0 : 220,
            }),
        },
      ];
    }

    const targetNode = nodeById.get(contextMenu.nodeId);
    if (!targetNode) return [];
    const inMulti = multiSelectedIds.length >= 2 && multiSelectedIds.includes(targetNode.id);
    if (inMulti) {
      return [
        {
          id: "batch-compact",
          label: zh
            ? `折叠 ${multiSelectedIds.length} 项为子画布胶囊`
            : `Pack ${multiSelectedIds.length} Nodes into Capsule`,
          icon: <FolderArchive size={13} aria-hidden="true" />,
          disabled: isReplay || !canCompactSelection,
          onSelect: () => {
            void compactSubcanvas({
              node_ids: multiSelectedIds,
              subcanvas_title: zh ? "新建子系统胶囊" : "New Subsystem Capsule",
            }).then((ok) => {
              if (ok) {
                clearMultiSelection();
                pushToast(zh ? "已折叠为子画布胶囊" : "Packed into sub-canvas capsule", "success");
              }
            });
          },
        },
        {
          id: "batch-archive",
          label: zh ? `归档所选 ${multiSelectedIds.length} 项` : `Archive ${multiSelectedIds.length} Nodes`,
          icon: <Trash2 size={13} aria-hidden="true" />,
          tone: "danger",
          dividerBefore: true,
          disabled: isReplay,
          onSelect: () => {
            void (async () => {
              for (const nid of multiSelectedIds) await archiveNode(nid);
              clearMultiSelection();
              pushToast(zh ? "已归档所选节点（⌘Z 可撤销）" : "Archived selected nodes (⌘Z to undo)", "info");
            })();
          },
        },
      ];
    }

    return [
      {
        id: "node-inspect",
        label: zh ? "查看与编辑详情" : "Inspect & Edit",
        icon: <SlidersHorizontal size={13} aria-hidden="true" />,
        onSelect: () => {
          setSelectedNodeId(targetNode.id);
          setRightPanelMode("auto");
          setRightSidebarOpen(true);
        },
      },
      {
        id: "node-link",
        label: zh ? "从此节点连线" : "Link From Node",
        icon: <Link2 size={13} aria-hidden="true" />,
        shortcut: "L",
        disabled: isReplay,
        onSelect: () => startLinkMode(targetNode.id),
      },
      {
        id: "node-dispatch",
        label: zh ? "派发给智能体" : "Dispatch to Agents",
        icon: <Bot size={13} aria-hidden />,
        disabled: isReplay,
        onSelect: () => void createThread(targetNode),
      },
      {
        id: "node-ask",
        label: zh ? "向 Agent 提问" : "Ask Agent",
        icon: <Bot size={13} aria-hidden="true" />,
        onSelect: () => {
          askAgentAboutNode(targetNode.title, targetNode.id);
          setRightSidebarOpen(true);
        },
      },
      {
        id: "node-impact",
        label: zh ? "波及影响分析" : "Trace Impact",
        icon: <Zap size={13} aria-hidden="true" />,
        onSelect: () => void runTraceImpact(targetNode.id),
      },
      {
        id: "node-pin",
        label: zh ? "切换常驻上下文" : "Toggle Pin to Context",
        icon: <Pin size={13} aria-hidden="true" />,
        disabled: isReplay,
        onSelect: () => void toggleNodePinToContext(targetNode.id),
      },
      {
        id: "node-archive",
        label: zh ? "归档删除节点" : "Archive Node",
        icon: <Trash2 size={13} aria-hidden="true" />,
        shortcut: "⌫",
        tone: "danger",
        dividerBefore: true,
        disabled: isReplay,
        onSelect: () => {
          void archiveNode(targetNode.id).then((ok) => {
            if (ok) pushToast(zh ? "已归档节点（⌘Z 可撤销）" : "Node archived (⌘Z to undo)", "info");
          });
        },
      },
    ];
  })();

  return { ...model, detail, nodeTitleById, nodeById, canCompactSelection, contextMenuItems };
}
