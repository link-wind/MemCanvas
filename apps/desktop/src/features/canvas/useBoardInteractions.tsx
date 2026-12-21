import { type Connection, type Node, type NodeChange, applyNodeChanges } from "@xyflow/react";
import { useCallback, useEffect } from "react";
import { hasOpenModalOrMenu, isEditableTarget, isImeComposing } from "../../components/ui";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { isCanvasVisible, useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { type CanvasFlowNodeData } from "./CanvasNodeCard";
import { computeAutoLayout, type NodeDimensions } from "./layout";
import { prefersReducedMotion } from "./boardStyles";
import { type useBoardEdges } from "./useBoardEdges";

export function useBoardInteractions(model: NonNullable<ReturnType<typeof useBoardEdges>>) {
  const {
    screenToFlowPosition, fitView, locale, pushToast, setRightSidebarOpen, detail, workspaceDir,
    selectedNodeId, saveViewStates, createNodeAt, archiveNode, startLinkMode, setRightPanelMode,
    uploadWorkspaceArtifact, openQuickAddNodeModal, projecting, readOnly, activeNodes, setBaseNodes,
    flowNodes, capsuleDimensions, setIsLayoutAnimating, layoutAnimationTimer, layoutScope,
    setPendingLink, multiSelectedIds, setCanvasDragOver, lastPointerRef, dragStartPositions,
    autoPosCacheRef, clearMultiSelection, clientToViewportPoint,
  } = model;
  const handleNodesChange = useCallback(
    (incoming: NodeChange[]) => {
      // Projection children and group dimensions must never enter the editable node state.
      const changes = incoming.filter((change): change is NodeChange<Node<CanvasFlowNodeData>> =>
        change.type !== "add" && change.type !== "replace" && (!projecting ||
          (change.type === "dimensions" && flowNodes.some((n) => n.id === change.id && n.type === "memNode")))
      );
      if (!changes.length) return;
      if (changes.some((change) => change.type === "position" && change.dragging)) {
        window.clearTimeout(layoutAnimationTimer.current);
        setIsLayoutAnimating(false);
      }
      setBaseNodes((curr) => applyNodeChanges(changes, curr));
      const items = [];
      const baseline = [];
      for (const change of changes) {
        if (change.type !== "position" || !change.position) continue;
        const previous = flowNodes.find((node) => node.id === change.id)?.position;
        if (change.dragging) {
          if (previous && !dragStartPositions.current.has(change.id)) {
            dragStartPositions.current.set(change.id, previous);
          }
          continue;
        }
        if (change.dragging !== false) continue;
        const start = dragStartPositions.current.get(change.id) ?? previous;
        if (start) baseline.push({ node_id: change.id, ...start, pinned_by_user: false });
        dragStartPositions.current.delete(change.id);
        items.push({
          node_id: change.id,
          x: Math.round(change.position.x),
          y: Math.round(change.position.y),
          pinned_by_user: true,
        });
      }
      if (items.length) void saveViewStates(items, { baseline });
    },
    [flowNodes, saveViewStates, projecting]
  );

  const handleConnect = useCallback(
    (conn: Connection) => {
      if (conn.source && conn.target && conn.source !== conn.target) {
        setPendingLink({
          src: conn.source,
          dst: conn.target,
          anchor: clientToViewportPoint(lastPointerRef.current),
        });
      }
    },
    [clientToViewportPoint]
  );

  // Canvas-local keyboard shortcuts: N (add), L (link), F (fit view), Delete/Backspace (archive)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (!isCanvasVisible()) return;
      if (
        e.defaultPrevented ||
        e.metaKey ||
        e.ctrlKey ||
        e.altKey ||
        isImeComposing(e) ||
        isEditableTarget(e.target) ||
        hasOpenModalOrMenu() ||
        document.querySelector("[data-mc-overlay='true']")
      ) {
        return;
      }
      const key = e.key.toLowerCase();
      if (key === "f") {
        e.preventDefault();
        void fitView({
          padding: { top: "64px", right: "48px", bottom: "96px", left: "48px" },
          maxZoom: 1,
          duration: prefersReducedMotion() ? 0 : 220,
        });
      } else if (key === "n" && !readOnly) {
        e.preventDefault();
        openQuickAddNodeModal();
      } else if (key === "l" && !readOnly && activeNodes.length > 0) {
        e.preventDefault();
        const src = selectedNodeId || activeNodes[0]?.id;
        if (src) startLinkMode(src);
      } else if ((e.key === "Backspace" || e.key === "Delete") && !readOnly) {
        const targets =
          multiSelectedIds.length > 0
            ? multiSelectedIds
            : selectedNodeId
              ? [selectedNodeId]
              : [];
        if (targets.length === 0) return;
        e.preventDefault();
        void (async () => {
          let archivedCount = 0;
          for (const nid of targets) {
            if (await archiveNode(nid)) archivedCount += 1;
          }
          clearMultiSelection();
          if (archivedCount > 0) {
            pushToast(
              locale === "zh"
                ? `已归档 ${archivedCount} 个节点（⌘Z 可撤销）`
                : `Archived ${archivedCount} node${archivedCount > 1 ? "s" : ""} (⌘Z to undo)`,
              "info"
            );
          }
        })();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    fitView,
    readOnly,
    openQuickAddNodeModal,
    activeNodes,
    selectedNodeId,
    multiSelectedIds,
    startLinkMode,
    archiveNode,
    clearMultiSelection,
    pushToast,
    locale,
  ]);

  const handleAutoLayout = async () => {
    if (!detail || readOnly) return;
    const measuredDims: Record<string, Partial<NodeDimensions>> = { ...capsuleDimensions };
    for (const fn of flowNodes) {
      if (fn.measured?.width || fn.measured?.height) {
        measuredDims[fn.id] = {
          width: Math.max(fn.measured.width ?? 0, capsuleDimensions[fn.id]?.width ?? 0),
          height: Math.max(fn.measured.height ?? 0, capsuleDimensions[fn.id]?.height ?? 0),
        };
      }
    }
    const scope = layoutScope.current;
    const positions = await computeAutoLayout(
      detail.canvas.id,
      activeNodes,
      detail.edges,
      detail.view_states,
      true,
      measuredDims
    );
    const current = useCanvasStore.getState();
    if (scope !== layoutScope.current || current.activeCanvasId !== detail.canvas.id || current.isApplyingHistory ||
      current.detail?.canvas.working_rev !== detail.canvas.working_rev ||
      useWorkspaceStore.getState().workspace?.workspace_dir !== workspaceDir) return;
    for (const [nodeId, pt] of Object.entries(positions)) {
      autoPosCacheRef.current.set(nodeId, pt);
    }
    if (!prefersReducedMotion()) {
      window.clearTimeout(layoutAnimationTimer.current);
      setIsLayoutAnimating(true);
      layoutAnimationTimer.current = window.setTimeout(() => setIsLayoutAnimating(false), 320);
    }
    setBaseNodes((curr) =>
      curr.map((n) => (positions[n.id] ? { ...n, position: positions[n.id] } : n))
    );
    await saveViewStates(
      Object.entries(positions).map(([node_id, pt]) => ({
        node_id,
        x: pt.x,
        y: pt.y,
        pinned_by_user: false,
      })),
      { baseline: flowNodes.map((node) => ({
        node_id: node.id, x: node.position.x, y: node.position.y, pinned_by_user: false,
      })) }
    );
    window.requestAnimationFrame(() => {
      void fitView({
        padding: { top: "64px", right: "48px", bottom: "96px", left: "48px" },
        maxZoom: 1,
        duration: prefersReducedMotion() ? 0 : 220,
      });
    });
  };

  const handleCanvasDrop = async (e: React.DragEvent<HTMLDivElement>) => {
    const file = e.dataTransfer.files?.[0];
    if (!file) return;
    e.preventDefault();
    setCanvasDragOver(false);
    const pos = screenToFlowPosition({ x: e.clientX, y: e.clientY });
    const uploaded = await uploadWorkspaceArtifact(file);
    if (!uploaded) return;
    const created = await createNodeAt(
      { x: pos.x - 130, y: pos.y - 60 },
      {
        kind: "artifact",
        title: uploaded.title,
        progress: "verified",
        attachments: [
          {
            id: `att_${Date.now().toString(36)}`,
            type: uploaded.type,
            title: uploaded.title,
            uri: uploaded.uri,
            mime_type: uploaded.mime_type,
            sha256: uploaded.sha256,
          },
        ],
      }
    );
    if (created) {
      setRightPanelMode("auto");
      setRightSidebarOpen(true);
    }
  };

  return { ...model, handleNodesChange, handleConnect, handleAutoLayout, handleCanvasDrop };
}
