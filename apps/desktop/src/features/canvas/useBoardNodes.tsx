import { type Node } from "@xyflow/react";
import { useEffect } from "react";
import { capsuleIdForNode, useCanvasStore } from "../../stores/useCanvasStore";
import {
  type CanvasFlowNodeData, type NodeCompileState, type NodeImpactRole, type ReplayDiffStatus,
} from "./CanvasNodeCard";
import { computeAutoLayout } from "./layout";
import { type useBoardViewport } from "./useBoardViewport";

export function useBoardNodes(model: NonNullable<ReturnType<typeof useBoardViewport>>) {
  const {
    locale, canvases, client, pushToast, setRightSidebarOpen, detail, applyingHistory, lintResult,
    replaySnapshot, loadingReplay, selectedNodeId, impactResult, linkSourceNodeId, setSelectedNodeId,
    saveViewStates, archiveNode, toggleNodePinToContext, expandCapsule, runTraceImpact, startLinkMode,
    activeCompileHighlight, resolveSourceRef, askAgentAboutNode, setRightPanelMode, toggleUnfold,
    availableIds, isReplay, projecting, readOnly, openCapsule, sourceEdges, activeNodes,
    hiddenCountsByNodeId, approvalTargetIds, setBaseNodes, capsuleDimensions, multiSelectedIds,
    autoPosCacheRef, lastAutoLaidOutSigRef, topologySig, handleDropFileOnNode,
  } = model;
  useEffect(() => {
    if (!detail) {
      setBaseNodes([]);
      return;
    }
    let cancelled = false;
    const viewMap = new Map(detail.view_states.map((v) => [v.node_id, v]));
    const missingNodes = activeNodes.filter(
      (n) => !viewMap.has(n.id) && !autoPosCacheRef.current.has(n.id)
    );
    const hasUnpinned = activeNodes.some((n) => !viewMap.get(n.id)?.pinned_by_user);
    const prevSig = lastAutoLaidOutSigRef.current;
    const topologyChanged = Boolean(topologySig) && prevSig !== topologySig;

    if (applyingHistory) {
      lastAutoLaidOutSigRef.current = topologySig;
    }

    const shouldAutoLayout =
      !projecting && !loadingReplay && !applyingHistory &&
      activeNodes.length > 0 &&
      (missingNodes.length > 0 || (!isReplay && topologyChanged && hasUnpinned));

    if (!shouldAutoLayout && !applyingHistory && !projecting && !loadingReplay) {
      lastAutoLaidOutSigRef.current = topologySig;
    }

    const impactHits = new Set(impactResult?.affected_node_ids ?? []);
    const impactSources = new Set(impactResult?.source_node_ids ??
      (impactResult?.source_node_id ? [impactResult.source_node_id] : []));
    const staleSet = new Set(lintResult?.stale_artifact_node_ids ?? []);
    const replayAdded = new Set(replaySnapshot?.diff.added_node_ids ?? []);
    const replayModified = new Set(replaySnapshot?.diff.modified_node_ids ?? []);

    const buildNodes = async () => {
      let autoPos: Record<string, { x: number; y: number }> = {};
      if (shouldAutoLayout) {
        try {
          autoPos = await computeAutoLayout(
            detail.canvas.id,
            activeNodes,
            sourceEdges,
            detail.view_states,
            false,
            capsuleDimensions
          );
        } catch (error) {
          if (!cancelled) console.warn("Canvas auto-layout failed", error);
        }
        if (cancelled) return;
      }

      const { detail: latestDetail, isApplyingHistory } = useCanvasStore.getState();
      if (!isReplay && shouldAutoLayout && (
        latestDetail?.canvas.id !== detail.canvas.id ||
        latestDetail.canvas.working_rev !== detail.canvas.working_rev ||
        isApplyingHistory
      )) return;
      const latestViewStates =
        latestDetail?.canvas.id === detail.canvas.id ? latestDetail.view_states : detail.view_states;
      const latestViewMap = new Map(latestViewStates.map((v) => [v.node_id, v]));

      if (!isReplay && shouldAutoLayout && Object.keys(autoPos).length > 0) {
        lastAutoLaidOutSigRef.current = topologySig;
        const toPersist: Array<{
          node_id: string;
          x: number;
          y: number;
          pinned_by_user: boolean;
        }> = [];
        for (const n of activeNodes) {
          const vs = latestViewMap.get(n.id);
          if (vs?.pinned_by_user) continue;
          const pt = autoPos[n.id];
          if (!pt) continue;
          const shifted = !vs || pt.x !== vs.x || pt.y !== vs.y;
          if (shifted) {
            autoPosCacheRef.current.set(n.id, pt);
            toPersist.push({
              node_id: n.id,
              x: pt.x,
              y: pt.y,
              pinned_by_user: false,
            });
          }
        }
        if (toPersist.length > 0) {
          void saveViewStates(toPersist, { recordHistory: false, onlyUnpinned: true });
        }
      }
      if (cancelled) return;

      const built: Node<CanvasFlowNodeData>[] = activeNodes.map((n, idx) => {
        const vs = latestViewMap.get(n.id);
        const autoPt = !vs?.pinned_by_user ? autoPos[n.id] : undefined;
        const cached = autoPosCacheRef.current.get(n.id);
        const pos = vs
          ? isReplay
            ? { x: vs.x, y: vs.y }
            : autoPt || { x: vs.x, y: vs.y }
          : autoPt || cached || { x: 60 + (idx % 3) * 320, y: 60 + Math.floor(idx / 3) * 220 };
        const capId = capsuleIdForNode(detail, n);
        const importedCapsule = capId ? detail.imported_capsules[capId] : undefined;
        const capsuleSourceTitle = importedCapsule
          ? canvases.find((c) => c.id === importedCapsule.source_canvas_id)?.title
          : undefined;

        let impactRole: NodeImpactRole = "none";
        if (!isReplay && impactResult && impactResult.source_node_id) {
          if (impactSources.has(n.id)) impactRole = "source";
          else if (impactHits.has(n.id)) impactRole = "hit";
          else impactRole = "dimmed";
        }

        let compileState: NodeCompileState | undefined;
        if (!isReplay && activeCompileHighlight && activeCompileHighlight.canvasId === detail.canvas.id) {
          if (activeCompileHighlight.hintCapsuleNodeIds.includes(n.id)) {
            compileState = "hint";
          } else if (activeCompileHighlight.includedIds.includes(n.id)) {
            compileState = "included";
          } else if (activeCompileHighlight.omittedIds.includes(n.id)) {
            compileState = "omitted";
          }
        }

        const replayDiffStatus: ReplayDiffStatus = replayAdded.has(n.id)
          ? "added"
          : replayModified.has(n.id)
            ? "modified"
            : "existing";
        const hiddenCounts = hiddenCountsByNodeId.get(n.id);

        const isMulti = multiSelectedIds.length > 1;
        const isNodeSelected = isMulti
          ? multiSelectedIds.includes(n.id)
          : n.id === selectedNodeId;

        return {
          id: n.id,
          type: "memNode",
          position: pos,
          selected: isNodeSelected,
          data: {
            node: n,
            capsule: importedCapsule,
            capsulePreview: !isReplay && capId ? detail.imported_capsule_previews?.[capId] : undefined,
            onToggleUnfoldCapsule: availableIds.includes(n.id) ? toggleUnfold : undefined,
            onOpenCapsuleChildNode: openCapsule,
            onOpenCapsule: openCapsule,
            capsuleSourceTitle,
            isApprovalTarget: !isReplay && approvalTargetIds.has(n.id),
            impactRole,
            compileState,
            isStale: !isReplay && staleSet.has(n.id),
            isLinkSource: !isReplay && linkSourceNodeId === n.id,
            isLinkTarget: !isReplay && Boolean(linkSourceNodeId) && linkSourceNodeId !== n.id,
            isMultiSelected: isMulti,
            isPinnedToContext: Boolean(vs?.pinned_to_context),
            replayMode: isReplay,
            replayDiffStatus,
            highlightExtensionPoints: true,
            dimPlannedNodes: true,
            hiddenEvidenceCount: hiddenCounts?.evidence ?? 0,
            hiddenCaveatCount: hiddenCounts?.caveat ?? 0,
            locale,
            resolveArtifactUrl: client ? (uri) => client.artifactRawUrl(uri) : undefined,
            onExpandCapsule: projecting ? undefined : (cid) => void expandCapsule(cid),
            onOpenSourceRef: (ref) => void resolveSourceRef(ref),
            onInspectNode: (nid) => {
              setSelectedNodeId(nid);
              setRightPanelMode("auto");
              setRightSidebarOpen(true);
            },
            onStartLinkFromNode: readOnly ? undefined : (nid) => startLinkMode(nid),
            onAskAgentAboutNode: (title, nid) => {
              askAgentAboutNode(title, nid);
              setRightSidebarOpen(true);
            },
            onTraceImpactNode: readOnly ? undefined : (nid) => void runTraceImpact(nid),
            onTogglePinNode: readOnly ? undefined : (nid) => void toggleNodePinToContext(nid),
            onArchiveNode: readOnly
              ? undefined
              : (nid) => {
                  void archiveNode(nid).then((ok) => {
                    if (ok) {
                      pushToast(
                        locale === "zh" ? "已归档节点（⌘Z 可撤销）" : "Node archived (⌘Z to undo)",
                        "info"
                      );
                    }
                  });
                },
            onDropFileOnNode: readOnly ? undefined : (nid, file) => void handleDropFileOnNode(nid, file),
          },
        };
      });
      // View-state saves can rebuild the controlled nodes immediately after a
      // ResizeObserver update. Dropping measured here hides unchanged cards
      // indefinitely because their DOM size won't trigger a second observation.
      setBaseNodes((current) => {
        const previous = new Map(current.map((node) => [node.id, node]));
        return built.map((node) => {
          const prior = previous.get(node.id);
          return prior?.measured && prior.data.node.canvas_id === node.data.node.canvas_id
            ? { ...node, measured: prior.measured }
            : node;
        });
      });
    };
    void buildNodes();
    return () => {
      cancelled = true;
    };
  }, [
    detail,
    activeNodes,
    sourceEdges,
    replaySnapshot,
    isReplay,
    hiddenCountsByNodeId,
    capsuleDimensions,
    projecting,
    loadingReplay,
    readOnly,
    toggleUnfold,
    availableIds,
    openCapsule,
    topologySig,
    applyingHistory,
    approvalTargetIds,
    lintResult,
    client,
    canvases,
    locale,
    selectedNodeId,
    multiSelectedIds,
    impactResult,
    activeCompileHighlight,
    linkSourceNodeId,
    expandCapsule,
    resolveSourceRef,
    askAgentAboutNode,
    startLinkMode,
    runTraceImpact,
    toggleNodePinToContext,
    archiveNode,
    pushToast,
    setSelectedNodeId,
    setRightPanelMode,
    setRightSidebarOpen,
    handleDropFileOnNode,
    saveViewStates,
  ]);

  return model;
}
