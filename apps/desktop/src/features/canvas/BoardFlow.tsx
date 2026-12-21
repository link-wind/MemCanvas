import {
  Background, BackgroundVariant, ConnectionMode, Controls, MiniMap, ReactFlow, ViewportPortal,
} from "@xyflow/react";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { type CanvasFlowNodeData } from "./CanvasNodeCard";
import { CanvasEdgeRoutingContext } from "./SmartAvoidEdge";
import { type boardContextMenu } from "./boardContextMenu";
import {
  MINIMAP_NODE_COLOR, BLUEPRINT_ZONE_META, nodeTypes, edgeTypes, MULTI_SELECT_KEYS, PRO_OPTIONS,
} from "./boardStyles";

export function BoardFlow(model: NonNullable<ReturnType<typeof boardContextMenu>>) {
  const {
    screenToFlowPosition, locale, showMiniMap, setRightSidebarOpen, linked, detail, applyingHistory,
    linkSourceNodeId, setSelectedNodeId, createNodeAt, cancelLinkMode, setRightPanelMode, isReplay,
    projecting, readOnly, openCapsule, setPendingLink, setEditingEdgeId, setEdgeAnchor,
    setIsConnecting, multiSelectedIds, setContextMenu, lastPaneClickRef, clearMultiSelection,
    handleSelectionChange, clientToViewportPoint, blueprintZones, zoneGuide, handleSelectEdge,
    handleNodesChange, handleConnect, edgeRoutingSnapshot, renderedFlowNodes, renderedFlowEdges,
  } = model;
  return (<>
      <CanvasEdgeRoutingContext.Provider value={edgeRoutingSnapshot}>
      <ReactFlow
        key={detail.canvas.id}
        nodes={renderedFlowNodes}
        edges={renderedFlowEdges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        connectionMode={ConnectionMode.Loose}
        selectionKeyCode="Shift"
        multiSelectionKeyCode={MULTI_SELECT_KEYS}
        zoomOnDoubleClick={false}
        nodesDraggable={!applyingHistory && !readOnly}
        nodesConnectable={!readOnly}
        // The canvas-local handler above checks visibility and archives with undo.
        deleteKeyCode={null}
        zIndexMode={projecting ? "manual" : "basic"}
        elevateNodesOnSelect={!projecting}
        onNodesChange={handleNodesChange}
        onConnectStart={() => setIsConnecting(true)}
        onConnectEnd={() => setIsConnecting(false)}
        onConnect={readOnly ? undefined : handleConnect}
        onSelectionChange={handleSelectionChange}
        onEdgeClick={
          readOnly
            ? undefined
            : (ev, edge) => handleSelectEdge(edge.id, { x: ev.clientX, y: ev.clientY })
        }
        onNodeContextMenu={(ev, node) => {
          ev.preventDefault();
          if (projecting) return;
          setPendingLink(null);
          setEditingEdgeId(null);
          if (!multiSelectedIds.includes(node.id)) {
            setSelectedNodeId(node.id);
            clearMultiSelection();
          }
          setContextMenu({ kind: "node", nodeId: node.id, x: ev.clientX, y: ev.clientY });
        }}
        onPaneContextMenu={(ev) => {
          ev.preventDefault();
          if (projecting) return;
          setPendingLink(null);
          setEditingEdgeId(null);
          const flowPos = screenToFlowPosition({ x: ev.clientX, y: ev.clientY });
          setContextMenu({ kind: "pane", x: ev.clientX, y: ev.clientY, flowPos });
        }}
        onNodeClick={(ev, node) => {
          if (node.parentId) return;
          setEditingEdgeId(null);
          setContextMenu(null);
          if (!isReplay && linkSourceNodeId) {
            if (linkSourceNodeId !== node.id) {
              setPendingLink({
                src: linkSourceNodeId,
                dst: node.id,
                anchor: clientToViewportPoint({ x: ev.clientX, y: ev.clientY }),
              });
            }
            return;
          }
          if (ev.shiftKey || ev.metaKey || ev.ctrlKey) return;
          clearMultiSelection();
          setSelectedNodeId(node.id);
          setRightPanelMode("auto");
          if (linked && useWorkspaceStore.getState().inspectOnSelect) setRightSidebarOpen(true);
        }}
        onNodeDoubleClick={(_, node) => {
          if (node.parentId) return;
          const nd = node.data as CanvasFlowNodeData;
          if (nd.approvalState === "ghost-add") return;
          const targetId = nd.capsulePreview?.source_canvas_id ?? nd.capsule?.source_canvas_id;
          if (!isReplay && nd.node.kind === "capsule" && targetId) {
            openCapsule(targetId);
          } else {
            setSelectedNodeId(node.id);
            setRightPanelMode("auto");
            setRightSidebarOpen(true);
          }
        }}
        onPaneClick={(e) => {
          const now = Date.now();
          const prev = lastPaneClickRef.current;
          const dist = Math.hypot(e.clientX - prev.x, e.clientY - prev.y);
          if (!readOnly && now - prev.time < 320 && dist < 12 && !linkSourceNodeId) {
            lastPaneClickRef.current = { time: 0, x: 0, y: 0 };
            const pos = screenToFlowPosition({ x: e.clientX, y: e.clientY });
            void createNodeAt(
              { x: pos.x - 130, y: pos.y - 45 },
              {
                kind: "module",
                title: locale === "zh" ? "未命名模块" : "Untitled Module",
                progress: "planned",
              }
            ).then((created) => {
              if (created) {
                setRightPanelMode("auto");
                setRightSidebarOpen(true);
              }
            });
            return;
          }
          lastPaneClickRef.current = { time: now, x: e.clientX, y: e.clientY };
          setSelectedNodeId(null);
          clearMultiSelection();
          setPendingLink(null);
          setEditingEdgeId(null);
          setEdgeAnchor(null);
          setContextMenu(null);
          cancelLinkMode();
        }}
        minZoom={projecting ? 0.05 : 0.25}
        maxZoom={1.8}
        proOptions={PRO_OPTIONS}
      >
        <Background variant={BackgroundVariant.Dots} gap={20} size={0.95} color="var(--color-canvas-dots)" />
        {blueprintZones.length > 0 && (
          <ViewportPortal>
            <div className="pointer-events-none select-none">
              {blueprintZones.map((frame) => {
                const cfg = BLUEPRINT_ZONE_META[frame.zone];
                if (cfg.foundation) {
                  return (
                    <div
                      key={frame.zone}
                      style={{
                        position: "absolute",
                        transform: `translate(${frame.minX}px, ${frame.minY}px)`,
                        width: frame.maxX - frame.minX,
                        height: frame.maxY - frame.minY,
                      }}
                      className={`rounded-lg border ${cfg.boxClass}`}
                    >
                      <div className="flex items-baseline justify-between gap-3 px-4 pt-3">
                        <div className="flex items-center gap-2">
                          <span className={`h-2 w-2 rounded-[2px] ${cfg.dotClass}`} aria-hidden="true" />
                          <span className={`text-[12.5px] font-semibold tracking-[-0.01em] ${cfg.inkClass}`}>
                            {locale === "zh" ? cfg.zh : cfg.en}
                          </span>
                          <span className="text-[11.5px] text-ink-muted">
                            {locale === "zh" ? cfg.zhSub : cfg.enSub}
                          </span>
                        </div>
                      </div>
                    </div>
                  );
                }
                return (
                  <div
                    key={frame.zone}
                    style={{
                      position: "absolute",
                      transform: `translate(${frame.minX}px, ${frame.minY}px)`,
                      width: frame.maxX - frame.minX,
                      height: frame.maxY - frame.minY,
                    }}
                    className={`rounded-lg border ${cfg.boxClass}`}
                  >
                    <div className={`flex items-center justify-between gap-2 border-b px-3.5 py-2.5 ${cfg.dividerClass}`}>
                      <span className={`inline-flex items-center gap-2 text-[12.5px] font-semibold tracking-[-0.01em] ${cfg.inkClass}`}>
                        <span className={`h-2 w-2 rounded-[2px] ${cfg.dotClass}`} aria-hidden="true" />
                        <span>{locale === "zh" ? cfg.zh : cfg.en}</span>
                      </span>
                      <span className="truncate text-[11px] text-ink-muted">
                        {locale === "zh" ? cfg.zhSub : cfg.enSub}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          </ViewportPortal>
        )}
        {zoneGuide && (
          <ViewportPortal>
            <div className="pointer-events-none select-none">
              <div
                style={{
                  position: "absolute",
                  transform: `translate(${zoneGuide.backbone.minX}px, ${zoneGuide.backbone.minY - 34}px)`,
                }}
                className="inline-flex items-center gap-1.5 text-[11.5px] font-semibold uppercase tracking-[0.05em] text-zone-entry-ink"
              >
                <span className="h-2 w-2 rounded-[2px] bg-zone-entry-accent" aria-hidden="true" />
                {locale === "zh" ? "架构层级 · 自顶向下" : "Architecture · Top Down"}
              </div>
              <div
                style={{
                  position: "absolute",
                  transform: `translate(${zoneGuide.annotations.minX}px, ${zoneGuide.backbone.minY - 34}px)`,
                }}
                className="inline-flex items-center gap-1.5 text-[11.5px] font-semibold uppercase tracking-[0.05em] text-decision-ink"
              >
                <span className="h-2 w-2 rounded-[2px] bg-decision-accent" aria-hidden="true" />
                {locale === "zh" ? "决策与依据" : "Decisions & Evidence"}
              </div>
              <div
                style={{
                  position: "absolute",
                  transform: `translate(${zoneGuide.dividerX}px, ${zoneGuide.backbone.minY - 28}px)`,
                  height: Math.max(
                    160,
                    Math.max(zoneGuide.backbone.maxY, zoneGuide.annotations.maxY) -
                      zoneGuide.backbone.minY +
                      44
                  ),
                }}
                className="w-px border-l border-dashed border-border-default"
              />
            </div>
          </ViewportPortal>
        )}
        <Controls position="bottom-left" showInteractive={false} />
        {showMiniMap && (
          <MiniMap
            pannable
            zoomable
            position="bottom-right"
            nodeColor={(n) => {
              const k = (n.data as CanvasFlowNodeData)?.node?.kind;
              return k ? MINIMAP_NODE_COLOR[k] : "var(--color-border-interactive)";
            }}
            maskColor="color-mix(in srgb, var(--color-surface-canvas) 74%, transparent)"
          />
        )}
      </ReactFlow>
      </CanvasEdgeRoutingContext.Provider>
  </>);
}
