import {
  Background,
  BackgroundVariant,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlow,
  type Edge,
  type Node,
  type NodeChange,
  applyNodeChanges,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { LayoutGrid, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { CanvasDetailResponse, EdgeRelation, ExpandResult } from "../../api/types";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";
import { CanvasNodeCard, type CanvasFlowNodeData } from "./CanvasNodeCard";
import { computeAutoLayout } from "./layout";

interface CanvasBoardProps {
  detail: CanvasDetailResponse;
  locale: Locale;
  selectedNodeId: string | null;
  highlightedNodeIds: Set<string>;
  expandedResult: ExpandResult | null;
  onSelectNode: (nodeId: string | null) => void;
  onSavePositions: (
    items: Array<{ node_id: string; x: number; y: number; pinned_by_user: boolean }>
  ) => void;
  onExpandCapsule: (capsuleId: string) => void;
  onOpenSourceRef: (sourceRef: string) => void;
  onCloseExpand: () => void;
}

const EDGE_COLORS: Record<EdgeRelation, { stroke: string; dashed?: boolean; animated?: boolean }> = {
  contradicts: { stroke: "#ef4444", dashed: true, animated: true },
  qualifies: { stroke: "#f59e0b", dashed: true },
  supports: { stroke: "#10b981" },
  supersedes: { stroke: "#f97316", dashed: true },
  depends_on: { stroke: "#6366f1" },
  cites: { stroke: "#64748b" },
};

const nodeTypes = { memNode: CanvasNodeCard };

export function CanvasBoard({
  detail,
  locale,
  selectedNodeId,
  highlightedNodeIds,
  expandedResult,
  onSelectNode,
  onSavePositions,
  onExpandCapsule,
  onOpenSourceRef,
  onCloseExpand,
}: CanvasBoardProps) {
  const t = TRANSLATIONS[locale];
  const [flowNodes, setFlowNodes] = useState<Node<CanvasFlowNodeData>[]>([]);
  const saveTimerRef = useRef<number | null>(null);
  const pendingMovesRef = useRef<Map<string, { x: number; y: number }>>(new Map());

  useEffect(() => {
    let cancelled = false;
    const viewMap = new Map(detail.view_states.map((v) => [v.node_id, v]));
    const missingAny = detail.nodes.some((n) => !viewMap.has(n.id));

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
        return {
          id: n.id,
          type: "memNode",
          position: pos,
          selected: n.id === selectedNodeId,
          data: {
            node: n,
            capsule: capId ? detail.imported_capsules[capId] : undefined,
            highlighted: highlightedNodeIds.has(n.id),
            locale,
            onExpandCapsule,
            onOpenSourceRef,
          },
        };
      });
      setFlowNodes(built);
    };
    void buildNodes();
    return () => {
      cancelled = true;
    };
  }, [detail, locale, selectedNodeId, highlightedNodeIds, onExpandCapsule, onOpenSourceRef]);

  const flowEdges: Edge[] = useMemo(() => {
    const validIds = new Set(detail.nodes.map((n) => n.id));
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
        const style = EDGE_COLORS[e.relation] || { stroke: "#64748b" };
        result.push({
          id: e.id,
          source: srcId,
          target: dstId,
          label: t.edgeRelations[e.relation] || e.relation,
          animated: Boolean(style.animated),
          markerEnd: { type: MarkerType.ArrowClosed, color: style.stroke },
          style: {
            stroke: style.stroke,
            strokeWidth: e.relation === "contradicts" ? 2.2 : 1.6,
            strokeDasharray: style.dashed ? "6 4" : undefined,
          },
          labelStyle: { fill: "#cbd5e1", fontSize: 10.5, fontWeight: 600 },
          labelBgStyle: { fill: "#0f172a", fillOpacity: 0.92 },
          labelBgPadding: [5, 2],
        });
      }
    }
    return result;
  }, [detail, t]);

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
          onSavePositions(items);
        }, 280);
      }
    },
    [onSavePositions]
  );

  const handleAutoLayout = async () => {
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
    onSavePositions(
      Object.entries(positions).map(([node_id, pt]) => ({
        node_id,
        x: pt.x,
        y: pt.y,
        pinned_by_user: false,
      }))
    );
  };

  return (
    <div className="mc-canvas-wrapper">
      <div className="mc-canvas-toolbar">
        <div>
          <span className="mc-toolbar-title">{detail.canvas.title}</span>
          <span className="mc-toolbar-meta">
            {t.toolbarMeta(
              detail.canvas.working_rev,
              detail.canvas.latest_version,
              detail.nodes.length,
              detail.edges.length
            )}
          </span>
        </div>
        <button type="button" className="mc-btn-secondary" onClick={handleAutoLayout}>
          <LayoutGrid size={13} />
          {t.autoLayout}
        </button>
      </div>

      <ReactFlow
        nodes={flowNodes}
        edges={flowEdges}
        nodeTypes={nodeTypes}
        onNodesChange={handleNodesChange}
        onNodeClick={(_, node) => onSelectNode(node.id)}
        onPaneClick={() => onSelectNode(null)}
        fitView
        minZoom={0.25}
        maxZoom={1.8}
        proOptions={{ hideAttribution: true }}
      >
        <Background variant={BackgroundVariant.Dots} gap={22} size={1.2} color="#1e293b" />
        <Controls />
        <MiniMap
          pannable
          zoomable
          nodeColor={(n) => {
            const k = (n.data as CanvasFlowNodeData)?.node?.kind;
            if (k === "capsule") return "#818cf8";
            if (k === "evidence") return "#38bdf8";
            if (k === "decision") return "#a855f7";
            if (k === "question") return "#f59e0b";
            return "#34d399";
          }}
          maskColor="rgba(2, 6, 23, 0.72)"
        />
      </ReactFlow>

      {expandedResult && (
        <div className="mc-expand-drawer">
          <div className="mc-expand-drawer-header">
            <div>
              <strong>{t.expandDrawerTitle}</strong> {expandedResult.source_canvas_id}@v
              {expandedResult.source_version}{" "}
              <span className="mc-muted">
                （
                {t.expandDrawerMeta(
                  expandedResult.depth_reached,
                  expandedResult.estimated_tokens,
                  expandedResult.token_budget,
                  expandedResult.nodes.length
                )}
                ）
              </span>
            </div>
            <button type="button" className="mc-icon-btn" onClick={onCloseExpand}>
              <X size={15} />
            </button>
          </div>
          <div className="mc-expand-drawer-body">
            <div className="mc-expand-grid">
              {expandedResult.nodes.map((n) => (
                <div key={`${n.canvas_id}:${n.id}`} className="mc-mini-card">
                  <div className="mc-mini-card-head">
                    <span className={`mc-kind-badge badge-${n.kind}`}>
                      {t.nodeKinds[n.kind]}
                    </span>
                    {n.source_ref && (
                      <button
                        type="button"
                        className="mc-source-pill mc-source-clickable"
                        onClick={() => onOpenSourceRef(n.source_ref!)}
                      >
                        {n.source_ref}
                      </button>
                    )}
                  </div>
                  <div className="mc-mini-card-title">{n.title}</div>
                  <div className="mc-mini-card-body">{n.content}</div>
                </div>
              ))}
            </div>
            {expandedResult.edges.length > 0 && (
              <div className="mc-expand-relations">
                <div className="mc-section-label">{t.internalRelations}</div>
                {expandedResult.edges.map((e) => (
                  <div key={e.id} className={`mc-rel-row rel-${e.relation}`}>
                    <code>{e.src_ref.split(":")[1]}</code> --[
                    {t.edgeRelations[e.relation] || e.relation}]--&gt;{" "}
                    <code>{e.dst_ref.split(":")[1]}</code>
                    {e.rationale && <span className="mc-muted"> · {e.rationale}</span>}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
