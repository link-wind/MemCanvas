import { MarkerType, type Edge } from "@xyflow/react";
import { useCallback, useMemo, useRef } from "react";
import { panoramaZone, rootDimensions } from "./panoramaProjection";
import { summarizeEdgeRationale } from "./SmartAvoidEdge";
import { bundleCanvasEdges } from "./edgeBundling";
import { computeArchitecturalZones, computeBlueprintZoneFrames, getNodeZone, isStructuralNode } from "./layout";
import { SECONDARY_RELATIONS, EDGE_STYLE_MAP, prefersReducedMotion } from "./boardStyles";
import { type useBoardNodes } from "./useBoardNodes";

export function useBoardEdges(model: NonNullable<ReturnType<typeof useBoardNodes>>) {
  const {
    detail, selectedNodeId, impactResult, cancelLinkMode, isReplay, projecting, readOnly, sourceEdges,
    activeNodes, t, flowNodes, setPendingLink, setEditingEdgeId, setEdgeAnchor, setContextMenu,
    lastPointerRef, clientToViewportPoint,
  } = model;
  const blueprintZones = useMemo(() => {
    if (flowNodes.length === 0) return [];
    const boxes = flowNodes.map((fn) => {
      const node = fn.data.node;
      return {
        zone: projecting ? panoramaZone(fn) : getNodeZone(node),
        x: fn.position.x,
        y: fn.position.y,
        ...rootDimensions(fn),
      };
    });
    return computeBlueprintZoneFrames(boxes);
  }, [flowNodes, projecting]);

  const zoneGuide = useMemo(() => {
    if (blueprintZones.length > 0 || flowNodes.length < 2) return null;
    const boxes = flowNodes.map((fn) => {
      const node = fn.data.node;
      return {
        id: fn.id,
        kind: node.kind,
        x: fn.position.x,
        y: fn.position.y,
        ...rootDimensions(fn),
      };
    });
    return computeArchitecturalZones(boxes);
  }, [blueprintZones.length, flowNodes]);

  const handleSelectEdge = useCallback(
    (edgeId: string, clientPt?: { x: number; y: number }) => {
      setPendingLink(null);
      cancelLinkMode();
      setContextMenu(null);
      setEdgeAnchor(clientToViewportPoint(clientPt ?? lastPointerRef.current));
      setEditingEdgeId(edgeId);
    },
    [cancelLinkMode, clientToViewportPoint]
  );

  // Stage 1 (Topology & Styling): depends ONLY on graph semantics, never recomputed during node drag.
  const edgeTopology = useMemo(() => {
    if (!detail) return null;
    const nodeById = new Map(activeNodes.map((n) => [n.id, n]));
    const validIds = new Set(activeNodes.map((n) => n.id));
    const impactEdgeIds = new Set(impactResult?.affected_edge_ids ?? []);
    const hasImpact = !isReplay && Boolean(impactResult);
    const bundled = bundleCanvasEdges(detail.canvas.id, sourceEdges, validIds);
    const focusedNodeId = hasImpact ? null : selectedNodeId;
    const dense = bundled.length >= 12;
    const reducedMotion = prefersReducedMotion();

    const items = bundled
      .map((bundle) => {
        const srcNode = nodeById.get(bundle.source);
        const dstNode = nodeById.get(bundle.target);
        if (!srcNode || !dstNode) return null;
        const primaryRel = bundle.primary.relation;
        const cfg = EDGE_STYLE_MAP[primaryRel] || EDGE_STYLE_MAP.cites;
        const isImpactEdge =
          hasImpact && bundle.items.some((item) => impactEdgeIds.has(item.edge.id));
        const incident = bundle.source === focusedNodeId || bundle.target === focusedNodeId;
        const dimEdge = hasImpact ? !isImpactEdge : Boolean(focusedNodeId) && !incident;
        const strokeWidth = primaryRel === "contradicts" || isImpactEdge ? 1.85 : 1.35;
        let opacity = 0.9;
        if (hasImpact) {
          opacity = isImpactEdge ? 0.9 : 0.2;
        } else if (focusedNodeId) {
          opacity = incident ? 1 : 0.16;
        } else if (dense) {
          // A merged wire still carries a backbone relation even if its primary is secondary.
          opacity = bundle.items.every(({ edge }) => SECONDARY_RELATIONS.has(edge.relation)) ? 0.55 : 0.88;
        }
        const labelItems = bundle.items.map((item) => {
          const itemCfg = EDGE_STYLE_MAP[item.edge.relation] || EDGE_STYLE_MAP.cites;
          return {
            edgeId: item.edge.id,
            text: t.edgeRelations[item.edge.relation] || item.edge.relation,
            ink: itemCfg.labelInk,
            bg: itemCfg.labelBg,
            direction: item.direction,
          };
        });
        const persistentLabel =
          bundle.items.length > 1 ||
          primaryRel === "contradicts" ||
          primaryRel === "qualifies" ||
          primaryRel === "supersedes";
        const phrase = persistentLabel ? "" : summarizeEdgeRationale(bundle.primary.rationale);
        const relation = labelItems.map((item) => item.text).join(" · ");
        const markerType = cfg.marker ?? MarkerType.ArrowClosed;
        const strokeColor = isImpactEdge ? "var(--color-impact-hit-border)" : cfg.stroke;
        return {
          bundle,
          srcNode,
          dstNode,
          cfg,
          isImpactEdge,
          dimEdge,
          labelItems,
          labelText: phrase ? `${relation} · ${phrase}` : relation,
          showLabel: persistentLabel || incident,
          animated: !reducedMotion && (Boolean(cfg.animated) || isImpactEdge),
          markerStart: bundle.bidirectional
            ? { type: markerType, width: 14, height: 14, color: strokeColor }
            : undefined,
          markerEnd: { type: markerType, width: 14, height: 14, color: strokeColor },
          style: {
            stroke: strokeColor,
            strokeWidth: incident ? Math.max(strokeWidth, 2) : strokeWidth,
            strokeDasharray: cfg.dasharray,
            opacity,
          },
        };
      })
      .filter((x): x is NonNullable<typeof x> => x !== null);

    return { items };
  }, [detail, activeNodes, sourceEdges, isReplay, impactResult, selectedNodeId, t]);

  const anyDragging = useMemo(() => flowNodes.some((n) => n.dragging), [flowNodes]);
  const lastPlacedEdgesRef = useRef<{ topology: typeof edgeTopology; edges: Edge[] }>({
    topology: null,
    edges: [],
  });

  // Stage 2 (Geometric Handle Placement): frozen during active drag for 60fps large-graph dragging,
  // recalculated cleanly once on drag end or topology update.
  const flowEdges: Edge[] = useMemo(() => {
    if (!edgeTopology) return [];
    if (anyDragging && lastPlacedEdgesRef.current.topology === edgeTopology) {
      return lastPlacedEdgesRef.current.edges;
    }

    const boxById = new Map<
      string,
      { x: number; y: number; width: number; height: number; cx: number; cy: number }
    >();
    for (const fn of flowNodes) {
      const { width, height } = rootDimensions(fn);
      boxById.set(fn.id, {
        x: fn.position.x,
        y: fn.position.y,
        width,
        height,
        cx: fn.position.x + width / 2,
        cy: fn.position.y + height / 2,
      });
    }

    const placedBundles: Array<{
      item: (typeof edgeTopology.items)[number];
      sourceHandle: string;
      targetHandle: string;
      isHorizontal: boolean;
      canUseBezier: boolean;
    }> = [];

    for (const item of edgeTopology.items) {
      const { bundle, srcNode, dstNode } = item;
      const srcBox = boxById.get(bundle.source);
      const dstBox = boxById.get(bundle.target);
      let sourceHandle = "bottom-src";
      let targetHandle = "top-tgt";
      let isHorizontal = false;
      let canUseBezier = false;

      if (srcBox && dstBox) {
        const srcZone = getNodeZone(srcNode);
        const dstZone = getNodeZone(dstNode);
        const crossBlueprintCol =
          Boolean(srcZone && dstZone && srcZone !== dstZone) &&
          srcZone !== "crosscutting" &&
          dstZone !== "crosscutting";
        const crossZone = crossBlueprintCol || isStructuralNode(srcNode) !== isStructuralNode(dstNode);
        const hGap = Math.max(
          dstBox.x - (srcBox.x + srcBox.width),
          srcBox.x - (dstBox.x + dstBox.width)
        );
        const sameRow =
          hGap >= 56 &&
          Math.abs(dstBox.cy - srcBox.cy) < Math.min(srcBox.height, dstBox.height) * 0.75;
        isHorizontal = (crossZone && hGap >= 36) || sameRow;

        if (isHorizontal) {
          const goingRight = dstBox.cx >= srcBox.cx;
          sourceHandle = goingRight ? "right-src" : "left-src";
          targetHandle = goingRight ? "left-tgt" : "right-tgt";

          const skipsCore =
            (srcZone === "entry" && dstZone === "external") ||
            (srcZone === "external" && dstZone === "entry");
          // A horizontal Bézier stays inside the rectangle spanned by its two ports.
          const left = goingRight ? srcBox : dstBox;
          const right = goingRight ? dstBox : srcBox;
          const top = Math.min(left.cy, right.cy);
          const bottom = Math.max(left.cy, right.cy);
          canUseBezier = !skipsCore;
          if (canUseBezier) {
            for (const box of boxById.values()) {
              if (box === left || box === right) continue;
              if (box.x < right.x && box.x + box.width > left.x + left.width &&
                  box.y <= bottom && box.y + box.height >= top) {
                canUseBezier = false;
                break;
              }
            }
          }
        } else {
          const goingUp = srcBox.cy > dstBox.cy + 20;
          sourceHandle = goingUp ? "top-src" : "bottom-src";
          targetHandle = goingUp ? "bottom-tgt" : "top-tgt";
        }
      }

      placedBundles.push({ item, sourceHandle, targetHandle, isHorizontal, canUseBezier });
    }

    // Group outgoing & incoming bundled wires per (node, handle) so lanes stagger cleanly.
    const outgoingGroups = new Map<string, Array<{ eId: string; sortCoord: number }>>();
    const incomingGroups = new Map<string, Array<{ eId: string; sortCoord: number }>>();
    for (const placed of placedBundles) {
      const { bundle } = placed.item;
      const srcBox = boxById.get(bundle.source);
      const dstBox = boxById.get(bundle.target);
      const outKey = `${bundle.source}:${placed.sourceHandle}`;
      const outList = outgoingGroups.get(outKey) ?? [];
      outList.push({
        eId: bundle.id,
        sortCoord: placed.isHorizontal ? (dstBox?.cy ?? 0) : (dstBox?.cx ?? 0),
      });
      outgoingGroups.set(outKey, outList);

      const inKey = `${bundle.target}:${placed.targetHandle}`;
      const inList = incomingGroups.get(inKey) ?? [];
      inList.push({
        eId: bundle.id,
        sortCoord: placed.isHorizontal ? (srcBox?.cy ?? 0) : (srcBox?.cx ?? 0),
      });
      incomingGroups.set(inKey, inList);
    }

    const laneMeta = new Map<string, { laneIndex: number; laneCount: number }>();
    for (const group of outgoingGroups.values()) {
      group.sort((a, b) => a.sortCoord - b.sortCoord);
      group.forEach((entry, idx) => {
        laneMeta.set(entry.eId, { laneIndex: idx, laneCount: group.length });
      });
    }
    for (const group of incomingGroups.values()) {
      if (group.length <= 1) continue;
      group.sort((a, b) => a.sortCoord - b.sortCoord);
      group.forEach((entry, idx) => {
        const cur = laneMeta.get(entry.eId);
        if (!cur || group.length > cur.laneCount) {
          laneMeta.set(entry.eId, { laneIndex: idx, laneCount: group.length });
        }
      });
    }

    const result: Edge[] = placedBundles.map(({ item, sourceHandle, targetHandle, canUseBezier }) => {
      const lane = laneMeta.get(item.bundle.id) ?? { laneIndex: 0, laneCount: 1 };
      return {
        id: item.bundle.id,
        type: "smartAvoid",
        source: item.bundle.source,
        target: item.bundle.target,
        sourceHandle,
        targetHandle,
        animated: item.animated,
        markerStart: item.markerStart,
        markerEnd: item.markerEnd,
        style: item.style,
        data: {
          labelText: item.labelText,
          labelInk: item.cfg.labelInk,
          labelBg: item.cfg.labelBg,
          labelItems: item.labelItems,
          bidirectional: item.bundle.bidirectional,
          dimmed: item.dimEdge,
          laneIndex: lane.laneIndex,
          laneCount: lane.laneCount,
          curveMode: canUseBezier && lane.laneCount === 1 ? "bezier" : "ortho",
          showLabel: item.showLabel,
          onSelectEdge: readOnly ? undefined : handleSelectEdge,
        },
      };
    });

    lastPlacedEdgesRef.current = { topology: edgeTopology, edges: result };
    return result;
  }, [edgeTopology, anyDragging, flowNodes, readOnly, handleSelectEdge]);

  return { ...model, blueprintZones, zoneGuide, handleSelectEdge, anyDragging, flowEdges };
}
