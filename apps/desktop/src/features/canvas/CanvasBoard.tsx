import { ReactFlowProvider } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Layers, Upload } from "lucide-react";
import { motion } from "motion/react";
import { FAST_TRANSITION, SPRING_SNAPPY } from "../../components/ui";
import { CanvasContextMenu } from "./CanvasContextMenu";
import { CanvasTimelineBar } from "./CanvasTimelineBar";
import { EdgeRelationPopover } from "./EdgeRelationPopover";
import { ProjectMemoryPanel } from "../memory/ProjectMemoryPanel";
import { parseIntraCanvasEdge, undirectedPairKey } from "./edgeBundling";
import { useBoardProjection } from "./useBoardProjection";
import { useBoardViewport } from "./useBoardViewport";
import { useBoardNodes } from "./useBoardNodes";
import { useBoardEdges } from "./useBoardEdges";
import { useBoardInteractions } from "./useBoardInteractions";
import { useBoardPreview } from "./useBoardPreview";
import { boardContextMenu } from "./boardContextMenu";
import { BoardFlow } from "./BoardFlow";
import { BoardDock } from "./BoardDock";

function CanvasBoardInner() {
  const projection = useBoardProjection();
  const viewport = useBoardViewport(projection);
  const nodes = useBoardNodes(viewport);
  const edges = useBoardEdges(nodes);
  const interactions = useBoardInteractions(edges);
  const preview = useBoardPreview(interactions);
  const model = boardContextMenu(preview);
  if (!model) return null;
  const {
    locale, pushToast, startDraftFromNodes, openCoordinationTask, memoryPanelOpen, setMemoryPanelOpen,
    linked, detail, snapshots, replaySnapshot, loadingReplay, cleanArchitectureMode, linkSourceNodeId,
    cancelLinkMode, linkEdge, updateEdge, deleteEdge, enterSnapshotReplay, createMilestoneSnapshot,
    toggleCleanArchitectureMode, openQuickAddNodeModal, openShortcutsModal, unfoldedIds, unfoldAll,
    foldAll, availableIds, isReplay, readOnly, allActiveNodes, canFilterArchitecture, activeNodes, t,
    isLayoutAnimating, pendingLink, setPendingLink, editingEdgeId, setEditingEdgeId, edgeAnchor,
    setEdgeAnchor, isConnecting, contextMenu, setContextMenu, canvasDragOver, setCanvasDragOver,
    viewportRef, lastPointerRef, handleCanvasDrop, approvalPreview, hasGhostSummary, nodeTitleById,
    contextMenuItems,
  } = model;
  return (
    <div
      className="flex h-full w-full bg-surface-canvas"
      onDragOver={(e) => {
        if (!readOnly && e.dataTransfer.types.includes("Files")) {
          e.preventDefault();
          setCanvasDragOver(true);
        }
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as globalThis.Node | null)) {
          setCanvasDragOver(false);
        }
      }}
      onDrop={(e) => {
        if (!readOnly) void handleCanvasDrop(e);
      }}
    >
      {memoryPanelOpen && detail && (
        <ProjectMemoryPanel
          canvasId={detail.canvas.id}
          zh={locale === "zh"}
          onDraftFromModules={readOnly || linked ? undefined : startDraftFromNodes}
          onOpenTask={(taskId) => openCoordinationTask(taskId)}
          onClose={() => setMemoryPanelOpen(false)}
        />
      )}
      {/* Architectural Drafting Paper Viewport (CSS Container Query root) */}
      <div
        ref={viewportRef}
        onPointerMove={(e) => {
          lastPointerRef.current = { x: e.clientX, y: e.clientY };
        }}
        className="mc-canvas-viewport @container/canvas relative min-h-0 min-w-0 flex-1"
        data-layout-animating={isLayoutAnimating ? "true" : undefined}
        data-connecting={isConnecting ? "true" : undefined}
        data-link-mode={linkSourceNodeId ? "true" : undefined}
      >
      {!linked && <button
        type="button"
        onClick={() => setMemoryPanelOpen(!memoryPanelOpen)}
        className="absolute right-3 top-3 z-25 inline-flex items-center gap-1.5 rounded-full border border-border-default bg-surface/95 px-2.5 py-1 text-xs font-medium text-ink-secondary shadow-xs transition-colors hover:border-border-strong hover:text-ink-primary cursor-pointer"
        aria-pressed={memoryPanelOpen}
      >
        <Layers size={13} aria-hidden="true" />
        <span>{locale === "zh" ? "项目解构与记忆" : "Project Memory"}</span>
      </button>}
      {/* Floating Timeline Pill & View Scope Overlay (liberates full vertical canvas height) */}
      <CanvasTimelineBar
        locale={locale}
        canvasTitle={detail.canvas.title}
        snapshots={snapshots}
        replaySnapshot={replaySnapshot}
        loadingReplay={loadingReplay}
        cleanArchitectureMode={cleanArchitectureMode}
        canFilterArchitecture={canFilterArchitecture}
        hasNodes={allActiveNodes.length > 0}
        capsuleView={!isReplay && !loadingReplay && availableIds.length ? {
          unfolded: unfoldedIds.length,
          total: availableIds.length,
          foldAll,
          unfoldAll,
        } : undefined}
        onSelectVersion={(version) => void enterSnapshotReplay(version)}
        onCreateMilestone={(msg) => createMilestoneSnapshot(msg)}
        onToggleCleanMode={toggleCleanArchitectureMode}
      />

      {/* Subtle Empty Canvas Discoverability Guide */}
      {activeNodes.length === 0 && !isReplay && (
        <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center px-6">
          <div className="pointer-events-auto max-w-sm rounded-lg border border-border-subtle bg-surface/95 px-5 py-4 text-center shadow-xs">
            <div className="text-sm font-semibold text-ink-primary">
              {locale === "zh" ? "开始绘制架构与记忆图谱" : "Start mapping your architecture"}
            </div>
            <p className="m-0 mt-1.5 text-xs leading-relaxed text-ink-muted">
              {locale === "zh"
                ? "双击画布任意位置新建模块，或拖入图片、HTML 原型与源码文件自动生成产物卡。"
                : "Double-click anywhere to add a module, or drop images, HTML mockups, or code files onto the canvas."}
            </p>
            <div className="mt-3 flex flex-wrap items-center justify-center gap-2 text-[11px] text-ink-secondary">
              <button
                type="button"
                onClick={openQuickAddNodeModal}
                className="inline-flex items-center gap-1 rounded-sm border border-border-default bg-surface-subtle px-2 py-1 font-medium hover:border-border-strong hover:text-ink-primary cursor-pointer"
              >
                <kbd className="font-mono text-[10px]">N</kbd>
                <span>{locale === "zh" ? "新建节点" : "New node"}</span>
              </button>
              <button
                type="button"
                onClick={openShortcutsModal}
                className="inline-flex items-center gap-1 rounded-sm border border-border-default bg-surface-subtle px-2 py-1 font-medium hover:border-border-strong hover:text-ink-primary cursor-pointer"
              >
                <kbd className="font-mono text-[10px]">?</kbd>
                <span>{locale === "zh" ? "快捷键" : "Shortcuts"}</span>
              </button>
            </div>
          </div>
        </div>
      )}
      {/* File Drag-and-Drop Overlay */}
      {canvasDragOver && (
        <div className="pointer-events-none absolute inset-3 z-40 flex items-center justify-center rounded-lg border-2 border-dashed border-accent-link bg-surface-active/55">
          <div className="inline-flex items-center gap-2 rounded-full bg-surface px-4 py-2 text-xs font-semibold text-accent-link shadow-sm">
            <Upload size={14} aria-hidden="true" />
            <span>
              {locale === "zh" ? "松开以创建产物节点或挂载到卡片" : "Drop file to create or attach artifact"}
            </span>
          </div>
        </div>
      )}

      {/* Live HITL Ghost Diff Preview Pill (hidden when Link Mode or Edge Popover is active) */}
      {hasGhostSummary && !linkSourceNodeId && !pendingLink && !editingEdgeId && (
        <motion.div
          initial={{ opacity: 0, y: -6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ ...SPRING_SNAPPY, opacity: FAST_TRANSITION }}
          role="status"
          aria-live="polite"
          className="pointer-events-none absolute left-1/2 top-3.5 z-20 flex max-w-[calc(100%-24px)] -translate-x-1/2 items-center gap-2 rounded-full border border-warning-border bg-surface/95 px-3 py-1 text-xs font-medium text-ink-primary shadow-sm"
        >
          <span className="h-2 w-2 shrink-0 rounded-full bg-diff-added-border" aria-hidden="true" />
          <span className="truncate">
            {locale === "zh" ? "画布提案幽灵预览" : "Proposal Ghost Preview"}
          </span>
          {approvalPreview.ghostNodes.length > 0 && (
            <span className="rounded-full bg-diff-added-bg px-1.5 py-0.5 font-mono text-[11px] font-semibold text-diff-added-ink">
              +{approvalPreview.ghostNodes.length}
            </span>
          )}
          {approvalPreview.updatingNodeIds.size > 0 && (
            <span className="rounded-full bg-warning-bg px-1.5 py-0.5 font-mono text-[11px] font-semibold text-warning-ink">
              ~{approvalPreview.updatingNodeIds.size}
            </span>
          )}
          {approvalPreview.removingNodeIds.size > 0 && (
            <span className="rounded-full bg-diff-removed-bg px-1.5 py-0.5 font-mono text-[11px] font-semibold text-diff-removed-ink">
              -{approvalPreview.removingNodeIds.size}
            </span>
          )}
          {approvalPreview.ghostEdges.length > 0 && (
            <span className="font-mono text-[11px] text-ink-muted">
              +{approvalPreview.ghostEdges.length} {locale === "zh" ? "连线" : "edges"}
            </span>
          )}
        </motion.div>
      )}

      {/* Link Mode Banner (hidden when EdgeRelationPopover occupies top-center slot) */}
      {linkSourceNodeId && !pendingLink && !editingEdgeId && (
        <motion.div
          initial={{ opacity: 0, y: -6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ ...SPRING_SNAPPY, opacity: FAST_TRANSITION }}
          className="absolute left-1/2 top-3.5 z-30 flex max-w-[calc(100%-24px)] -translate-x-1/2 items-center gap-2.5 rounded-full bg-accent-primary px-3.5 py-1.5 text-xs text-accent-primary-ink shadow-sm">
          <span className="truncate">
            {locale === "zh"
              ? `选择目标节点，从「${nodeTitleById.get(linkSourceNodeId) || linkSourceNodeId}」建立关系`
              : `Click target node to link from "${nodeTitleById.get(linkSourceNodeId) || linkSourceNodeId}"`}
          </span>
          <button
            type="button"
            onClick={() => {
              cancelLinkMode();
              setPendingLink(null);
            }}
            className="shrink-0 font-medium text-accent-primary-ink/80 hover:text-accent-primary-ink cursor-pointer"
          >
            Esc
          </button>
        </motion.div>
      )}

      {/* Edge Relation Picker / Editor Popover (contextually anchored near clicked edge) */}
      {pendingLink && (
        <EdgeRelationPopover
          srcNodeId={nodeTitleById.get(pendingLink.src) || pendingLink.src}
          dstNodeId={nodeTitleById.get(pendingLink.dst) || pendingLink.dst}
          anchor={pendingLink.anchor}
          locale={locale}
          onCancel={() => {
            setPendingLink(null);
            cancelLinkMode();
          }}
          onSelect={async (relation, rationale) => {
            const created = await linkEdge({
              srcNodeId: pendingLink.src,
              dstNodeId: pendingLink.dst,
              relation,
              rationale,
            });
            setPendingLink(null);
            if (created) {
              pushToast(t.edgeRelations[relation], "success");
            }
          }}
        />
      )}

      {!pendingLink && editingEdgeId && (() => {
        const targetEdge = detail.edges.find(
          (e) => e.id === editingEdgeId && e.status === "active"
        );
        if (!targetEdge) return null;
        const srcId = targetEdge.src_ref.split(":")[1] || targetEdge.src_ref;
        const dstId = targetEdge.dst_ref.split(":")[1] || targetEdge.dst_ref;
        const validIds = new Set(activeNodes.map((n) => n.id));
        const targetPair = undirectedPairKey(srcId, dstId);
        const peerEdges = detail.edges
          .filter((e) => {
            const parsed = parseIntraCanvasEdge(detail.canvas.id, e, validIds);
            return parsed !== null && undirectedPairKey(parsed.srcId, parsed.dstId) === targetPair;
          })
          .map((e) => {
            const parsed = parseIntraCanvasEdge(detail.canvas.id, e, validIds);
            const reverse = parsed !== null && parsed.srcId !== srcId;
            const relLabel = t.edgeRelations[e.relation] || e.relation;
            return {
              id: e.id,
              label: reverse ? `← ${relLabel}` : relLabel,
              isCurrent: e.id === targetEdge.id,
            };
          });
        return (
          <EdgeRelationPopover
            key={targetEdge.id}
            mode="edit"
            srcNodeId={nodeTitleById.get(srcId) || srcId}
            dstNodeId={nodeTitleById.get(dstId) || dstId}
            initialRelation={targetEdge.relation}
            initialRationale={targetEdge.rationale}
            peerEdges={peerEdges}
            anchor={edgeAnchor}
            onSwitchEdge={(nextId) => setEditingEdgeId(nextId)}
            locale={locale}
            onCancel={() => {
              setEditingEdgeId(null);
              setEdgeAnchor(null);
            }}
            onSelect={async (relation, rationale) => {
              const updated = await updateEdge(targetEdge.id, { relation, rationale });
              if (updated) {
                setEditingEdgeId(null);
                setEdgeAnchor(null);
                pushToast(t.edgeRelations[relation], "success");
              }
            }}
            onDelete={async () => {
              const nextPeer = peerEdges.find((peer) => peer.id !== targetEdge.id);
              const ok = await deleteEdge(targetEdge.id);
              if (ok) {
                setEditingEdgeId(nextPeer ? nextPeer.id : null);
                if (!nextPeer) setEdgeAnchor(null);
              }
            }}
          />
        );
      })()}

      {contextMenu && contextMenuItems.length > 0 && (
        <CanvasContextMenu
          x={contextMenu.x}
          y={contextMenu.y}
          ariaLabel={locale === "zh" ? "画布右键菜单" : "Canvas context menu"}
          items={contextMenuItems}
          onClose={() => setContextMenu(null)}
        />
      )}

      <BoardFlow {...model} />

      <BoardDock {...model} />
      </div>
    </div>
  );
}

export function CanvasBoard() {
  return (
    <ReactFlowProvider>
      <CanvasBoardInner />
    </ReactFlowProvider>
  );
}
