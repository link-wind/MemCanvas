import type { NodeProgress } from "../../api/types";
import { CanvasBatchToolbar } from "./CanvasBatchToolbar";
import { CanvasBottomDock } from "./CanvasBottomDock";
import { ExpandCapsuleDrawer } from "./ExpandCapsuleDrawer";
import { ImpactRippleBanner } from "./ImpactRippleBanner";
import { type boardContextMenu } from "./boardContextMenu";

export function BoardDock(model: NonNullable<ReturnType<typeof boardContextMenu>>) {
  const {
    locale, canvases, pushToast, selectedNodeId, expandedResult, impactResult, setSelectedNodeId,
    upsertNode, archiveNode, updateNodeMetadata, compactSubcanvas, clearExpandedResult, runTraceImpact,
    clearImpact, startLinkMode, resolveSourceRef, openQuickAddNodeModal, openPackModal, readOnly,
    activeNodes, multiSelectedIds, clearMultiSelection, handleAutoLayout, nodeById,
    canCompactSelection,
  } = model;
  return (<>
      {/* Bottom Dock OR Batch Toolbar OR Impact Banner OR Expand Drawer (hidden in read-only Replay mode) */}
      {readOnly ? null : expandedResult ? (
        <ExpandCapsuleDrawer
          expandedResult={expandedResult}
          sourceCanvasTitle={canvases.find((c) => c.id === expandedResult.source_canvas_id)?.title}
          locale={locale}
          onOpenSourceRef={(ref) => void resolveSourceRef(ref)}
          onClose={clearExpandedResult}
        />
      ) : impactResult ? (
        <ImpactRippleBanner
          impact={impactResult}
          sourceTitle={
            (impactResult.source_node_id &&
              activeNodes.find((n) => n.id === impactResult.source_node_id)?.title) ||
            canvases.find((c) => c.id === impactResult.source_canvas_id)?.title
          }
          locale={locale}
          onExit={clearImpact}
        />
      ) : multiSelectedIds.length >= 2 ? (
        <CanvasBatchToolbar
          locale={locale}
          selectedCount={multiSelectedIds.length}
          canCompact={canCompactSelection}
          onCompact={async (title) => {
            const ok = await compactSubcanvas({
              node_ids: multiSelectedIds,
              subcanvas_title: title,
            });
            if (ok) {
              clearMultiSelection();
              pushToast(
                locale === "zh" ? `已折叠为子画布胶囊「${title}」` : `Packed into "${title}"`,
                "success"
              );
            }
          }}
          onBatchSetZone={async (zone) => {
            for (const nid of multiSelectedIds) {
              await updateNodeMetadata(nid, { zone });
            }
            pushToast(locale === "zh" ? "已更新所选节点分区" : "Updated zone for selected nodes", "success");
          }}
          onBatchSetProgress={async (progress: NodeProgress) => {
            for (const nid of multiSelectedIds) {
              const target = nodeById.get(nid);
              if (!target || target.kind === "capsule") continue;
              await upsertNode({
                node_id: target.id,
                kind: target.kind,
                title: target.title,
                content: target.content,
                source_ref: target.source_ref,
                progress,
                attachments: target.attachments,
              });
            }
            pushToast(locale === "zh" ? "已更新所选节点进度" : "Updated progress for selected nodes", "success");
          }}
          onBatchArchive={async () => {
            for (const nid of multiSelectedIds) {
              await archiveNode(nid);
            }
            clearMultiSelection();
            pushToast(
              locale === "zh" ? "已归档所选节点（⌘Z 可撤销）" : "Archived selected nodes (⌘Z to undo)",
              "info"
            );
          }}
          onClearSelection={() => {
            clearMultiSelection();
            setSelectedNodeId(null);
          }}
        />
      ) : (
        <CanvasBottomDock
          locale={locale}
          hasNodes={activeNodes.length > 0}
          onAddNode={openQuickAddNodeModal}
          onStartLink={() => {
            const src = selectedNodeId || activeNodes[0]?.id;
            if (src) startLinkMode(src);
          }}
          onAutoLayout={() => void handleAutoLayout()}
          onOpenPack={openPackModal}
          onTraceImpact={() => void runTraceImpact(selectedNodeId ?? undefined)}
        />
      )}
  </>);
}
