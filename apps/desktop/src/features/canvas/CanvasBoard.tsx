import {
  Background,
  BackgroundVariant,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlow,
  type Connection,
  type Edge,
  type Node,
  type NodeChange,
  applyNodeChanges,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Link2, Maximize2, Pencil, Zap } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { EdgeRelation } from "../../api/types";
import { Button } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { CanvasBottomDock } from "./CanvasBottomDock";
import {
  CanvasNodeCard,
  type CanvasFlowNodeData,
  type NodeImpactRole,
} from "./CanvasNodeCard";
import { EdgeRelationPopover } from "./EdgeRelationPopover";
import { ExpandCapsuleDrawer } from "./ExpandCapsuleDrawer";
import { ImpactRippleBanner } from "./ImpactRippleBanner";
import { computeAutoLayout } from "./layout";

const EDGE_STYLE_MAP: Record<
  EdgeRelation,
  { stroke: string; labelInk: string; labelBg: string; dashed?: boolean; animated?: boolean }
> = {
  contradicts: {
    stroke: "#ef4444",
    labelInk: "#dc2626",
    labelBg: "#fef2f2",
    dashed: true,
    animated: true,
  },
  qualifies: {
    stroke: "#d97706",
    labelInk: "#b45309",
    labelBg: "#fffbeb",
    dashed: true,
  },
  supports: {
    stroke: "#10b981",
    labelInk: "#047857",
    labelBg: "#ecfdf5",
  },
  supersedes: {
    stroke: "#f59e0b",
    labelInk: "#b45309",
    labelBg: "#fffbeb",
    dashed: true,
  },
  depends_on: {
    stroke: "#6366f1",
    labelInk: "#4338ca",
    labelBg: "#eef2ff",
  },
  implements: {
    stroke: "#10b981",
    labelInk: "#047857",
    labelBg: "#ecfdf5",
  },
  references: {
    stroke: "#64748b",
    labelInk: "#334155",
    labelBg: "#f1f5f9",
  },
  cites: {
    stroke: "#94a3b8",
    labelInk: "#4b5563",
    labelBg: "#ffffff",
  },
};

const nodeTypes = { memNode: CanvasNodeCard };

export function CanvasBoard() {
  const locale = useWorkspaceStore((s) => s.locale);
  const client = useWorkspaceStore((s) => s.client);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const setRightSidebarOpen = useWorkspaceStore((s) => s.setRightSidebarOpen);

  const detail = useCanvasStore((s) => s.detail);
  const lintResult = useCanvasStore((s) => s.lintResult);
  const selectedNodeId = useCanvasStore((s) => s.selectedNodeId);
  const highlightedNodeIds = useCanvasStore((s) => s.highlightedNodeIds);
  const expandedResult = useCanvasStore((s) => s.expandedResult);
  const impactResult = useCanvasStore((s) => s.impactResult);
  const linkSourceNodeId = useCanvasStore((s) => s.linkSourceNodeId);

  const setSelectedNodeId = useCanvasStore((s) => s.setSelectedNodeId);
  const saveViewStates = useCanvasStore((s) => s.saveViewStates);
  const expandCapsule = useCanvasStore((s) => s.expandCapsule);
  const clearExpandedResult = useCanvasStore((s) => s.clearExpandedResult);
  const runTraceImpact = useCanvasStore((s) => s.runTraceImpact);
  const clearImpact = useCanvasStore((s) => s.clearImpact);
  const startLinkMode = useCanvasStore((s) => s.startLinkMode);
  const cancelLinkMode = useCanvasStore((s) => s.cancelLinkMode);
  const linkEdge = useCanvasStore((s) => s.linkEdge);

  const resolveSourceRef = useInspectorStore((s) => s.resolveSourceRef);
  const setActiveTab = useInspectorStore((s) => s.setActiveTab);

  const openQuickAddNodeModal = useModalStore((s) => s.openQuickAddNodeModal);
  const openPackModal = useModalStore((s) => s.openPackModal);

  const t = TRANSLATIONS[locale];
  const [flowNodes, setFlowNodes] = useState<Node<CanvasFlowNodeData>[]>([]);
  const [pendingLink, setPendingLink] = useState<{ src: string; dst: string } | null>(null);
  const saveTimerRef = useRef<number | null>(null);
  const pendingMovesRef = useRef<Map<string, { x: number; y: number }>>(new Map());

  const selectedNode = useMemo(
    () => detail?.nodes.find((n) => n.id === selectedNodeId) ?? null,
    [detail, selectedNodeId]
  );

  const selectedCapsuleId = useMemo(() => {
    if (!selectedNode || selectedNode.kind !== "capsule") return null;
    return typeof selectedNode.metadata.capsule_id === "string"
      ? selectedNode.metadata.capsule_id
      : null;
  }, [selectedNode]);

  useEffect(() => {
    if (!detail) {
      setFlowNodes([]);
      return;
    }
    let cancelled = false;
    const viewMap = new Map(detail.view_states.map((v) => [v.node_id, v]));
    const missingAny = detail.nodes.some((n) => !viewMap.has(n.id));
    const impactHits = new Set(impactResult?.affected_node_ids ?? []);
    const staleSet = new Set(lintResult?.stale_artifact_node_ids ?? []);

    const buildNodes = async () => {
      let autoPos: Record<string, { x: number; y: number }> = {};
      if (missingAny && detail.nodes.length > 0) {
        autoPos = await computeAutoLayout(
          detail.canvas.id,
          detail.nodes,
          detail.edges,
          detail.view_states,
          false
        );
      }
      if (cancelled) return;

      const built: Node<CanvasFlowNodeData>[] = detail.nodes.map((n, idx) => {
        const vs = viewMap.get(n.id);
        const pos = vs
          ? { x: vs.x, y: vs.y }
          : autoPos[n.id] || { x: 60 + (idx % 3) * 320, y: 60 + Math.floor(idx / 3) * 210 };
        const capId =
          typeof n.metadata.capsule_id === "string" ? n.metadata.capsule_id : undefined;

        let impactRole: NodeImpactRole = "none";
        if (impactResult && impactResult.source_node_id) {
          if (n.id === impactResult.source_node_id) impactRole = "source";
          else if (impactHits.has(n.id)) impactRole = "hit";
          else impactRole = "dimmed";
        }

        return {
          id: n.id,
          type: "memNode",
          position: pos,
          selected: n.id === selectedNodeId,
          data: {
            node: n,
            capsule: capId ? detail.imported_capsules[capId] : undefined,
            highlighted: highlightedNodeIds.has(n.id),
            impactRole,
            isStale: staleSet.has(n.id),
            isLinkSource: linkSourceNodeId === n.id,
            isLinkTarget: Boolean(linkSourceNodeId) && linkSourceNodeId !== n.id,
            locale,
            resolveArtifactUrl: client ? (uri) => client.artifactRawUrl(uri) : undefined,
            onExpandCapsule: (cid) => void expandCapsule(cid),
            onOpenSourceRef: (ref) => void resolveSourceRef(ref),
            onInspectNode: (nid) => {
              setSelectedNodeId(nid);
              setActiveTab("inspector");
              setRightSidebarOpen(true);
            },
          },
        };
      });
      setFlowNodes(built);
    };
    void buildNodes();
    return () => {
      cancelled = true;
    };
  }, [
    detail,
    lintResult,
    client,
    locale,
    selectedNodeId,
    highlightedNodeIds,
    impactResult,
    linkSourceNodeId,
    expandCapsule,
    resolveSourceRef,
    setSelectedNodeId,
    setActiveTab,
    setRightSidebarOpen,
  ]);

  const flowEdges: Edge[] = useMemo(() => {
    if (!detail) return [];
    const validIds = new Set(detail.nodes.map((n) => n.id));
    const posById = new Map<string, { x: number; y: number }>();
    for (const fn of flowNodes) {
      posById.set(fn.id, fn.position);
    }
    const impactEdgeIds = new Set(impactResult?.affected_edge_ids ?? []);
    const hasImpact = Boolean(impactResult);
    const result: Edge[] = [];

    for (const e of detail.edges) {
      const srcParts = e.src_ref.split(":");
      const dstParts = e.dst_ref.split(":");
      const srcCanvas = srcParts[0]?.split("@")[0];
      const dstCanvas = dstParts[0]?.split("@")[0];
      const srcId = srcParts[1];
      const dstId = dstParts[1];
      if (
        srcCanvas === detail.canvas.id &&
        dstCanvas === detail.canvas.id &&
        validIds.has(srcId) &&
        validIds.has(dstId)
      ) {
        const cfg = EDGE_STYLE_MAP[e.relation] || EDGE_STYLE_MAP.cites;
        const isImpactEdge = hasImpact && impactEdgeIds.has(e.id);
        const dimEdge = hasImpact && !isImpactEdge;
        const srcPos = posById.get(srcId);
        const dstPos = posById.get(dstId);
        const goingUp = Boolean(srcPos && dstPos && srcPos.y > dstPos.y + 20);

        result.push({
          id: e.id,
          source: srcId,
          target: dstId,
          sourceHandle: goingUp ? "top-src" : "bottom-src",
          targetHandle: goingUp ? "bottom-tgt" : "top-tgt",
          label: t.edgeRelations[e.relation] || e.relation,
          animated: Boolean(cfg.animated) || isImpactEdge,
          markerEnd: { type: MarkerType.ArrowClosed, color: cfg.stroke },
          style: {
            stroke: cfg.stroke,
            strokeWidth: e.relation === "contradicts" || isImpactEdge ? 2.1 : 1.5,
            strokeDasharray: cfg.dashed ? "5 4" : undefined,
            opacity: dimEdge ? 0.16 : 1,
          },
          labelStyle: {
            fill: cfg.labelInk,
            fontSize: 11,
            fontWeight: 600,
            opacity: dimEdge ? 0.2 : 1,
          },
          labelBgStyle: {
            fill: cfg.labelBg,
            fillOpacity: dimEdge ? 0.2 : 0.96,
            stroke: "#e5e7eb",
            strokeWidth: 0.75,
          },
          labelBgPadding: [6, 3],
          labelBgBorderRadius: 999,
        });
      }
    }
    return result;
  }, [detail, flowNodes, impactResult, t]);

  const handleNodesChange = useCallback(
    (changes: NodeChange<Node<CanvasFlowNodeData>>[]) => {
      setFlowNodes((curr) => applyNodeChanges(changes, curr));
      for (const ch of changes) {
        if (ch.type === "position" && ch.position && ch.dragging === false) {
          pendingMovesRef.current.set(ch.id, {
            x: Math.round(ch.position.x),
            y: Math.round(ch.position.y),
          });
        }
      }
      if (pendingMovesRef.current.size > 0) {
        if (saveTimerRef.current !== null) window.clearTimeout(saveTimerRef.current);
        saveTimerRef.current = window.setTimeout(() => {
          const items = Array.from(pendingMovesRef.current.entries()).map(([node_id, pt]) => ({
            node_id,
            x: pt.x,
            y: pt.y,
            pinned_by_user: true,
          }));
          pendingMovesRef.current.clear();
          void saveViewStates(items);
        }, 280);
      }
    },
    [saveViewStates]
  );

  const handleConnect = useCallback((conn: Connection) => {
    if (conn.source && conn.target && conn.source !== conn.target) {
      setPendingLink({ src: conn.source, dst: conn.target });
    }
  }, []);

  const handleAutoLayout = async () => {
    if (!detail) return;
    const positions = await computeAutoLayout(
      detail.canvas.id,
      detail.nodes,
      detail.edges,
      detail.view_states,
      true
    );
    setFlowNodes((curr) =>
      curr.map((n) => (positions[n.id] ? { ...n, position: positions[n.id] } : n))
    );
    await saveViewStates(
      Object.entries(positions).map(([node_id, pt]) => ({
        node_id,
        x: pt.x,
        y: pt.y,
        pinned_by_user: false,
      }))
    );
    pushToast(t.autoLayout, "info");
  };

  if (!detail) return null;

  return (
    <div className="relative h-full w-full bg-surface-subtle">
      {/* Contextual Top Bar: Link Mode Banner OR Selected Node Quick Actions */}
      {linkSourceNodeId ? (
        <div className="absolute left-1/2 top-3.5 z-30 flex -translate-x-1/2 items-center gap-2.5 rounded-full bg-accent-primary px-3.5 py-1.5 text-xs text-white shadow-sm">
          <span>{t.linkModeBanner(linkSourceNodeId)}</span>
          <button
            type="button"
            onClick={() => {
              cancelLinkMode();
              setPendingLink(null);
            }}
            className="font-medium text-ink-faint hover:text-white cursor-pointer"
          >
            {t.cancel} (Esc)
          </button>
        </div>
      ) : (
        selectedNode && (
          <div className="absolute left-4 top-3.5 z-20 flex items-center gap-1 rounded-md border border-border-default bg-surface p-1 shadow-sm">
            <span className="px-2 font-mono text-[11px] font-medium text-ink-muted">
              {selectedNode.id}
            </span>
            <div className="h-3.5 w-px bg-border-subtle" aria-hidden="true" />
            <Button
              variant="ghost"
              size="sm"
              className="h-6 min-h-6 px-2"
              onClick={() => startLinkMode(selectedNode.id)}
            >
              <Link2 size={12} aria-hidden="true" />
              {t.linkMode}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 min-h-6 px-2 text-danger-ink hover:bg-danger-bg hover:text-danger-ink"
              onClick={() => void runTraceImpact(selectedNode.id)}
            >
              <Zap size={12} aria-hidden="true" />
              {t.traceImpact}
            </Button>
            {selectedCapsuleId && (
              <Button
                variant="ghost"
                size="sm"
                className="h-6 min-h-6 px-2 text-capsule-ink hover:bg-capsule-bg hover:text-capsule-ink"
                onClick={() => void expandCapsule(selectedCapsuleId)}
              >
                <Maximize2 size={12} aria-hidden="true" />
                {t.expandBtn}
              </Button>
            )}
            <Button
              variant="ghost"
              size="sm"
              className="h-6 min-h-6 px-2"
              onClick={() => {
                setActiveTab("inspector");
                setRightSidebarOpen(true);
              }}
            >
              <Pencil size={12} aria-hidden="true" />
              {t.tabInspector}
            </Button>
          </div>
        )
      )}

      {/* Compact Canvas Counter + Live Code Drift Alert (Top-Right) */}
      <div className="absolute right-4 top-3.5 z-10 flex items-center gap-2">
        {lintResult && lintResult.stale_artifact_node_ids.length > 0 && (
          <button
            type="button"
            onClick={() => void runTraceImpact(lintResult.stale_artifact_node_ids[0])}
            className="inline-flex items-center gap-1.5 rounded-md border border-danger-border bg-danger-bg px-2.5 py-1 text-[11px] font-semibold text-danger-ink shadow-xs transition-colors hover:border-danger-ink cursor-pointer"
          >
            <Zap size={12} aria-hidden="true" />
            <span>
              {locale === "zh"
                ? `代码漂移 (${lintResult.stale_artifact_node_ids.length}) · 查波及`
                : `Code drift (${lintResult.stale_artifact_node_ids.length}) · Trace`}
            </span>
          </button>
        )}
        <div className="pointer-events-none mc-tabular hidden rounded-md border border-border-subtle bg-surface px-2.5 py-1 text-[11px] text-ink-muted shadow-xs md:block">
          {detail.nodes.length} {locale === "zh" ? "节点" : "nodes"} · {detail.edges.length}{" "}
          {locale === "zh" ? "边" : "edges"}
        </div>
      </div>

      {/* Edge Relation Picker Popover */}
      {pendingLink && (
        <EdgeRelationPopover
          srcNodeId={pendingLink.src}
          dstNodeId={pendingLink.dst}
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
              pushToast(
                `${pendingLink.src} --[${t.edgeRelations[relation]}]--> ${pendingLink.dst}`,
                "success"
              );
            }
          }}
        />
      )}

      <ReactFlow
        key={detail.canvas.id}
        nodes={flowNodes}
        edges={flowEdges}
        nodeTypes={nodeTypes}
        onNodesChange={handleNodesChange}
        onConnect={handleConnect}
        onNodeClick={(_, node) => {
          if (linkSourceNodeId) {
            if (linkSourceNodeId !== node.id) {
              setPendingLink({ src: linkSourceNodeId, dst: node.id });
            }
            return;
          }
          setSelectedNodeId(node.id);
        }}
        onPaneClick={() => {
          setSelectedNodeId(null);
          setPendingLink(null);
          cancelLinkMode();
        }}
        fitView
        fitViewOptions={{ padding: 0.18 }}
        minZoom={0.25}
        maxZoom={1.8}
        proOptions={{ hideAttribution: true }}
      >
        <Background variant={BackgroundVariant.Dots} gap={20} size={1.15} color="#d5dae2" />
        <Controls position="bottom-left" />
        <MiniMap
          pannable
          zoomable
          position="bottom-right"
          nodeColor={(n) => {
            const k = (n.data as CanvasFlowNodeData)?.node?.kind;
            if (k === "capsule") return "#818cf8";
            if (k === "module") return "#3b82f6";
            if (k === "artifact") return "#10b981";
            if (k === "reference") return "#64748b";
            if (k === "evidence") return "#38bdf8";
            if (k === "decision") return "#a78bfa";
            if (k === "question") return "#fbbf24";
            return "#34d399";
          }}
          maskColor="rgba(248, 249, 251, 0.72)"
        />
      </ReactFlow>

      {/* Bottom Dock OR Impact Banner OR Expand Drawer */}
      {expandedResult ? (
        <ExpandCapsuleDrawer
          expandedResult={expandedResult}
          locale={locale}
          onOpenSourceRef={(ref) => void resolveSourceRef(ref)}
          onClose={clearExpandedResult}
        />
      ) : impactResult ? (
        <ImpactRippleBanner impact={impactResult} locale={locale} onExit={clearImpact} />
      ) : (
        <CanvasBottomDock
          locale={locale}
          hasNodes={detail.nodes.length > 0}
          onAddNode={openQuickAddNodeModal}
          onStartLink={() => {
            const src = selectedNodeId || detail.nodes[0]?.id;
            if (src) startLinkMode(src);
          }}
          onAutoLayout={() => void handleAutoLayout()}
          onOpenPack={openPackModal}
          onTraceImpact={() => void runTraceImpact(selectedNodeId ?? undefined)}
        />
      )}
    </div>
  );
}
