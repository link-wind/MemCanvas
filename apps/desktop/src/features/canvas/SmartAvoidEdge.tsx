import { createContext, memo, useContext, useState } from "react";
import {
  BaseEdge,
  EdgeLabelRenderer,
  getBezierPath,
  getSmoothStepPath,
  getStraightPath,
  Position,
  useNodes,
  type EdgeProps,
} from "@xyflow/react";

export function summarizeEdgeRationale(rationale: string, maxChars = 16): string {
  const clean = (rationale ?? "").trim().replace(/[\s；。;，,：:.!?！？…]+$/u, "");
  if (maxChars <= 0) return "";
  if (Array.from(clean).length <= maxChars) return clean;
  const clause = clean.split(/[；。;，,：\n]/u, 1)[0].trim() || clean;
  const chars = Array.from(clause);
  return chars.length > maxChars ? chars.slice(0, maxChars).join("").trimEnd() + "…" : clause;
}

export interface EdgeRoutingSnapshot {
  nodeBoxes: NodeBox[];
  anyDragging: boolean;
}

export const CanvasEdgeRoutingContext = createContext<EdgeRoutingSnapshot | null>(null);

export interface NodeBox {
  id: string;
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface Point2D {
  x: number;
  y: number;
}

export interface SmartAvoidEdgeLabelItem {
  edgeId: string;
  text: string;
  ink: string;
  bg: string;
  direction?: "forward" | "reverse";
}

export interface SmartAvoidEdgeData extends Record<string, unknown> {
  labelText?: string;
  labelInk?: string;
  labelBg?: string;
  labelItems?: SmartAvoidEdgeLabelItem[];
  bidirectional?: boolean;
  dimmed?: boolean;
  laneIndex?: number;
  laneCount?: number;
  curveMode?: "bezier" | "ortho";
  showLabel?: boolean;
  onSelectEdge?: (edgeId: string, anchor?: { x: number; y: number }) => void;
}

const OBSTACLE_PAD = 20;
const ENDPOINT_PAD = 8;
const STUB_LEN = 26;
const CORNER_RADIUS = 12;

function inflateBox(box: NodeBox, pad: number): NodeBox {
  return {
    id: box.id,
    x: box.x - pad,
    y: box.y - pad,
    width: box.width + pad * 2,
    height: box.height + pad * 2,
  };
}

// Largest uniform padding that leaves the point outside the rectangle.
function portClearance(point: Point2D, box: NodeBox): number {
  return Math.max(
    0, box.x - point.x, point.x - box.x - box.width,
    box.y - point.y, point.y - box.y - box.height
  );
}

function segmentOverlapLength(a: Point2D, b: Point2D, rect: NodeBox): number {
  const rx1 = rect.x;
  const rx2 = rect.x + rect.width;
  const ry1 = rect.y;
  const ry2 = rect.y + rect.height;

  if (a.y === b.y) {
    const y = a.y;
    if (y <= ry1 || y >= ry2) return 0;
    const minX = Math.min(a.x, b.x);
    const maxX = Math.max(a.x, b.x);
    return Math.max(0, Math.min(maxX, rx2) - Math.max(minX, rx1));
  }
  if (a.x === b.x) {
    const x = a.x;
    if (x <= rx1 || x >= rx2) return 0;
    const minY = Math.min(a.y, b.y);
    const maxY = Math.max(a.y, b.y);
    return Math.max(0, Math.min(maxY, ry2) - Math.max(minY, ry1));
  }
  return 0;
}

function pointInsideRect(pt: Point2D, rect: NodeBox): boolean {
  return (
    pt.x >= rect.x &&
    pt.x <= rect.x + rect.width &&
    pt.y >= rect.y &&
    pt.y <= rect.y + rect.height
  );
}

function simplifyPolyline(pts: Point2D[]): Point2D[] {
  const out: Point2D[] = [];
  for (const pt of pts) {
    const prev = out[out.length - 1];
    if (prev && pt.x === prev.x && pt.y === prev.y) continue;
    out.push(pt);
    while (out.length >= 3) {
      const a = out[out.length - 3];
      const b = out[out.length - 2];
      const c = out[out.length - 1];
      const sameX = a.x === b.x && b.x === c.x;
      const sameY = a.y === b.y && b.y === c.y;
      if ((sameX && (b.y - a.y) * (c.y - b.y) > 0) ||
          (sameY && (b.x - a.x) * (c.x - b.x) > 0)) {
        out.splice(out.length - 2, 1);
      } else {
        break;
      }
    }
  }
  return out;
}

export function buildRoundedOrthoPath(rawPoints: Point2D[], radius = CORNER_RADIUS): string {
  const pts = simplifyPolyline(rawPoints);
  if (pts.length === 0) return "";
  if (pts.length === 1) return `M ${pts[0].x} ${pts[0].y}`;
  if (pts.length === 2) {
    return `M ${pts[0].x} ${pts[0].y} L ${pts[1].x} ${pts[1].y}`;
  }

  let d = `M ${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)}`;
  for (let i = 1; i < pts.length - 1; i++) {
    const prev = pts[i - 1];
    const curr = pts[i];
    const next = pts[i + 1];

    const v1x = curr.x - prev.x;
    const v1y = curr.y - prev.y;
    const v2x = next.x - curr.x;
    const v2y = next.y - curr.y;

    const len1 = Math.hypot(v1x, v1y);
    const len2 = Math.hypot(v2x, v2y);
    const r = Math.min(radius, len1 / 2, len2 / 2);

    if (r < 0.5) {
      d += ` L ${curr.x.toFixed(1)} ${curr.y.toFixed(1)}`;
      continue;
    }

    const enterX = curr.x - (v1x / len1) * r;
    const enterY = curr.y - (v1y / len1) * r;
    const exitX = curr.x + (v2x / len2) * r;
    const exitY = curr.y + (v2y / len2) * r;

    d += ` L ${enterX.toFixed(1)} ${enterY.toFixed(1)}`;
    d += ` Q ${curr.x.toFixed(1)} ${curr.y.toFixed(1)} ${exitX.toFixed(1)} ${exitY.toFixed(1)}`;
  }

  const last = pts[pts.length - 1];
  d += ` L ${last.x.toFixed(1)} ${last.y.toFixed(1)}`;
  return d;
}

function manhattanLength(pts: Point2D[]): number {
  let len = 0;
  for (let i = 1; i < pts.length; i++) {
    len += Math.abs(pts[i].x - pts[i - 1].x) + Math.abs(pts[i].y - pts[i - 1].y);
  }
  return len;
}

function scoreCandidate(
  pts: Point2D[],
  labelPt: Point2D,
  blockingRects: NodeBox[],
  endpointRects: NodeBox[]
) {
  let overlap = 0;
  let blocked = false;
  for (let i = 1; i < pts.length; i++) {
    for (const r of blockingRects) {
      const length = segmentOverlapLength(pts[i - 1], pts[i], r);
      if (length > 0) blocked = true;
      overlap += length;
    }
    // Skip first/last stub when checking endpoint self-overlap
    if (i > 1 && i < pts.length - 1) {
      for (const r of endpointRects) {
        overlap += segmentOverlapLength(pts[i - 1], pts[i], r);
      }
    }
  }
  let labelPenalty = 0;
  for (const r of [...blockingRects, ...endpointRects]) {
    if (pointInsideRect(labelPt, r)) labelPenalty += 5000;
  }
  return { blocked, score: overlap * 1000 + labelPenalty + manhattanLength(pts) + pts.length * 8 };
}

function pickLabelPoint(
  pts: Point2D[],
  allRects: NodeBox[],
  laneOffset: number
): Point2D {
  if (pts.length < 2) return pts[0] ?? { x: 0, y: 0 };

  // Prefer the longest middle segment that stays outside all node boxes
  let bestPt: Point2D | null = null;
  let bestScore = -Infinity;

  for (let i = 1; i < pts.length; i++) {
    const a = pts[i - 1];
    const b = pts[i];
    const segLen = Math.hypot(b.x - a.x, b.y - a.y);
    const isStub = (i === 1 || i === pts.length - 1) && pts.length > 2 && segLen <= STUB_LEN + 4;
    if (isStub) continue;

    // Sample midpoint plus slight stagger along segment for parallel edge separation
    const t = Math.max(0.28, Math.min(0.72, 0.5 + laneOffset * 0.004));
    const pt = {
      x: a.x + (b.x - a.x) * t,
      y: a.y + (b.y - a.y) * t,
    };
    const inside = allRects.some((r) => pointInsideRect(pt, r));
    const score = (inside ? -10000 : 0) + segLen;
    if (score > bestScore) {
      bestScore = score;
      bestPt = pt;
    }
  }

  if (bestPt) return bestPt;
  const first = pts[0];
  const last = pts[pts.length - 1];
  return { x: (first.x + last.x) / 2, y: (first.y + last.y) / 2 };
}

export interface RoutedEdgeResult {
  path: string;
  labelX: number;
  labelY: number;
  waypoints: Point2D[];
}

export function computeObstacleAvoidRoute(params: {
  sourceId: string;
  targetId: string;
  sourceX: number;
  sourceY: number;
  targetX: number;
  targetY: number;
  sourcePosition?: Position;
  targetPosition?: Position;
  nodeBoxes: NodeBox[];
  laneIndex?: number;
  laneCount?: number;
}): RoutedEdgeResult {
  const {
    sourceId,
    targetId,
    sourceX,
    sourceY,
    targetX,
    targetY,
    sourcePosition = Position.Bottom,
    targetPosition = Position.Top,
    nodeBoxes,
    laneIndex = 0,
    laneCount = 1,
  } = params;

  const laneOffset = laneCount > 1 ? (laneIndex - (laneCount - 1) / 2) * 18 : 0;
  const pStart: Point2D = { x: sourceX, y: sourceY };
  const pEnd: Point2D = { x: targetX, y: targetY };

  const isHorizontal =
    (sourcePosition === Position.Left || sourcePosition === Position.Right) &&
    (targetPosition === Position.Left || targetPosition === Position.Right);

  const blockingRects = nodeBoxes
    .filter((b) => b.id !== sourceId && b.id !== targetId)
    .map((box) => {
      // Leave room for a turn even when a manually placed card nearly touches a port.
      const pad = isHorizontal
        ? Math.min(OBSTACLE_PAD, portClearance(pStart, box) / 2, portClearance(pEnd, box) / 2)
        : OBSTACLE_PAD;
      return inflateBox(box, pad);
    });
  const endpointRects = nodeBoxes
    .filter((b) => b.id === sourceId || b.id === targetId)
    .map((b) => inflateBox(b, ENDPOINT_PAD));
  const allPaddedRects = [...blockingRects, ...endpointRects];

  const candidates: Point2D[][] = [];
  if (isHorizontal) {
    const exitDirX = sourcePosition === Position.Left ? -1 : 1;
    const entryDirX = targetPosition === Position.Right ? 1 : -1;
    const portGap = (targetX - sourceX) * exitDirX;
    const facingEachOther = exitDirX !== entryDirX && portGap > 0;
    // Keep signed lane order even for symmetric pairs. Compress the whole fan
    // in narrow gutters instead of clamping multiple lanes onto one coordinate.
    const lane = laneOffset / Math.max(36, (laneCount - 1) * 9);
    const stubX = (point: Point2D, direction: number) => {
      let min = ENDPOINT_PAD;
      let max = facingEachOther ? portGap / 2 : Infinity;
      let portGapLimit = max;
      for (const rect of blockingRects) {
        const nearSide = direction > 0 ? rect.x : rect.x + rect.width;
        const gap = (nearSide - point.x) * direction;
        // An adjacent card in the same column can overhang this port.
        if (gap <= 0) {
          min = Math.max(min, gap + rect.width);
        } else {
          max = Math.min(max, gap);
          if (point.y > rect.y && point.y < rect.y + rect.height) {
            portGapLimit = Math.min(portGapLimit, gap);
          }
        }
      }
      if (min >= max) {
        min = Math.min(ENDPOINT_PAD, portGapLimit / 2);
        max = portGapLimit;
      }
      const center = Math.min(min + STUB_LEN - ENDPOINT_PAD, (min + max) / 2);
      const spread = Math.min(14, (max - min) * 0.4);
      return point.x + direction * (center + lane * spread);
    };
    const exitX = stubX(pStart, exitDirX);
    const entryX = stubX(pEnd, entryDirX);

    // 1. Direct or 3-segment horizontal smoothstep routes through the inter-zone gutter
    if (sourceY === targetY && facingEachOther) {
      candidates.push([pStart, pEnd]);
    }
    if (facingEachOther) {
      const midOffset = lane * Math.min(24, Math.abs(entryX - exitX) * 0.2);
      for (const frac of [0.5, 0.36, 0.64, 0.24, 0.76]) {
        const midX = exitX + (entryX - exitX) * frac + midOffset;
        candidates.push([
          pStart,
          { x: midX, y: sourceY },
          { x: midX, y: targetY },
          pEnd,
        ]);
      }
    }

    // 2. Corridor-avoiding 5-segment horizontal routes through clear vertical gaps or outer margins
    const spanMinX = Math.min(exitX, entryX);
    const spanMaxX = Math.max(exitX, entryX);
    const relevantObstacles = allPaddedRects.filter(
      (b) => b.x + b.width > spanMinX && b.x < spanMaxX
    );

    const yIntervals = relevantObstacles
      .map((b) => ({ top: b.y, bottom: b.y + b.height }))
      .sort((a, b) => a.top - b.top);

    const mergedY: Array<{ top: number; bottom: number }> = [];
    for (const iv of yIntervals) {
      const last = mergedY[mergedY.length - 1];
      if (last && iv.top <= last.bottom) {
        last.bottom = Math.max(last.bottom, iv.bottom);
      } else {
        mergedY.push({ ...iv });
      }
    }

    const corridorYs: number[] = [];
    if (mergedY.length === 0) {
      corridorYs.push((sourceY + targetY) / 2 + STUB_LEN + lane * 18);
    } else {
      // Nest the outermost bypasses closest to their ports on both sides.
      const clearance = 24 - lane * 18;
      corridorYs.push(mergedY[0].top - clearance, mergedY[mergedY.length - 1].bottom + clearance);
      for (let i = 0; i < mergedY.length - 1; i++) {
        const gapStart = mergedY[i].bottom;
        const gapEnd = mergedY[i + 1].top;
        const halfGap = (gapEnd - gapStart) / 2;
        corridorYs.push(gapStart + halfGap + lane * Math.min(18, halfGap * 0.8));
      }
    }

    for (const cy of corridorYs) {
      candidates.push([
        pStart,
        { x: exitX, y: sourceY },
        { x: exitX, y: cy },
        { x: entryX, y: cy },
        { x: entryX, y: targetY },
        pEnd,
      ]);
    }
  } else {
    const exitDir = sourcePosition === Position.Top ? -1 : 1;
    const entryDir = targetPosition === Position.Bottom ? 1 : -1;
    const exitY =
      sourceY + exitDir * STUB_LEN + (exitDir > 0 ? Math.abs(laneOffset) * 0.25 : -Math.abs(laneOffset) * 0.25);
    const entryY =
      targetY + entryDir * STUB_LEN + (entryDir < 0 ? -Math.abs(laneOffset) * 0.25 : Math.abs(laneOffset) * 0.25);

    // 1. Standard 3-segment smoothstep candidates at varying midY fractions
    const minY = Math.min(exitY, entryY);
    const maxY = Math.max(exitY, entryY);
    if (sourceX === targetX) {
      candidates.push([pStart, pEnd]);
    }
    for (const frac of [0.5, 0.35, 0.65, 0.24, 0.76]) {
      const midY = exitY + (entryY - exitY) * frac + laneOffset * 0.6;
      candidates.push([
        pStart,
        { x: sourceX, y: midY },
        { x: targetX, y: midY },
        pEnd,
      ]);
    }

    // 2. Corridor-avoiding 5-segment routes through clear horizontal gaps or outer margins
    const spanMinY = Math.min(minY, sourceY, targetY) - 24;
    const spanMaxY = Math.max(maxY, sourceY, targetY) + 24;
    const relevantObstacles = nodeBoxes
      .filter((b) => b.y + b.height >= spanMinY && b.y <= spanMaxY)
      .map((b) => inflateBox(b, OBSTACLE_PAD));

    const intervals = relevantObstacles
      .map((b) => ({ left: b.x, right: b.x + b.width }))
      .sort((a, b) => a.left - b.left);

    const merged: Array<{ left: number; right: number }> = [];
    for (const iv of intervals) {
      const last = merged[merged.length - 1];
      if (last && iv.left <= last.right) {
        last.right = Math.max(last.right, iv.right);
      } else {
        merged.push({ ...iv });
      }
    }

    const corridorXs = new Set<number>();
    if (merged.length > 0) {
      corridorXs.add(merged[0].left - 26 - Math.abs(laneOffset));
      corridorXs.add(merged[merged.length - 1].right + 26 + Math.abs(laneOffset));
      for (let i = 0; i < merged.length - 1; i++) {
        const gapStart = merged[i].right;
        const gapEnd = merged[i + 1].left;
        if (gapEnd - gapStart >= 14) {
          const clamped = Math.max(
            gapStart + 6,
            Math.min(gapEnd - 6, (gapStart + gapEnd) / 2 + laneOffset * 0.45)
          );
          corridorXs.add(clamped);
        }
      }
    }

    // Also add side corridors outside source & target individually in case of vertical feedback edges
    for (const r of relevantObstacles) {
      corridorXs.add(r.x - 16 - Math.abs(laneOffset) * 0.4);
      corridorXs.add(r.x + r.width + 16 + Math.abs(laneOffset) * 0.4);
    }

    for (const cx of corridorXs) {
      candidates.push([
        pStart,
        { x: sourceX, y: exitY },
        { x: cx, y: exitY },
        { x: cx, y: entryY },
        { x: targetX, y: entryY },
        pEnd,
      ]);
    }
  }

  let bestWaypoints = candidates[0];
  let bestScore = Infinity;
  let bestBlocked = true;

  for (const raw of candidates) {
    const pts = simplifyPolyline(raw);
    const labelPt = pickLabelPoint(pts, allPaddedRects, laneOffset);
    const { blocked, score } = scoreCandidate(pts, labelPt, blockingRects, endpointRects);
    // A shorter route or a better label must never win over a clear path.
    if (blocked && !bestBlocked) continue;
    if (blocked !== bestBlocked || score < bestScore) {
      bestBlocked = blocked;
      bestScore = score;
      bestWaypoints = pts;
    }
  }

  const labelPt = pickLabelPoint(bestWaypoints, allPaddedRects, laneOffset);
  return {
    path: buildRoundedOrthoPath(bestWaypoints, CORNER_RADIUS),
    labelX: labelPt.x,
    labelY: labelPt.y,
    waypoints: bestWaypoints,
  };
}

const LARGE_GRAPH_DRAG_THRESHOLD = 40;

const SmartAvoidEdgeInner = memo(function SmartAvoidEdgeInner({
  id,
  source,
  target,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  selected,
  style,
  markerStart,
  markerEnd,
  data,
  routingCtx,
}: EdgeProps & { routingCtx: EdgeRoutingSnapshot }) {
  const [hovered, setHovered] = useState(false);
  const edgeData = (data ?? {}) as SmartAvoidEdgeData;
  const { anyDragging, nodeBoxes } = routingCtx;

  let edgePath: string;
  let labelX: number;
  let labelY: number;

  if (edgeData.curveMode === "bezier") {
    const [bPath, bx, by] = getBezierPath({
      sourceX,
      sourceY,
      sourcePosition,
      targetX,
      targetY,
      targetPosition,
      curvature: 0.32,
    });
    edgePath = bPath;
    labelX = bx;
    labelY = by;
  } else if (anyDragging) {
    if (nodeBoxes.length >= LARGE_GRAPH_DRAG_THRESHOLD) {
      const [straightPath, sx, sy] = getStraightPath({
        sourceX,
        sourceY,
        targetX,
        targetY,
      });
      edgePath = straightPath;
      labelX = sx;
      labelY = sy;
    } else {
      const [fastPath, fastLx, fastLy] = getSmoothStepPath({
        sourceX,
        sourceY,
        sourcePosition,
        targetX,
        targetY,
        targetPosition,
        borderRadius: CORNER_RADIUS,
      });
      edgePath = fastPath;
      labelX = fastLx;
      labelY = fastLy;
    }
  } else {
    const routed = computeObstacleAvoidRoute({
      sourceId: source,
      targetId: target,
      sourceX,
      sourceY,
      targetX,
      targetY,
      sourcePosition,
      targetPosition,
      nodeBoxes,
      laneIndex: edgeData.laneIndex ?? 0,
      laneCount: edgeData.laneCount ?? 1,
    });
    edgePath = routed.path;
    labelX = routed.labelX;
    labelY = routed.labelY;
  }

  const labelItems = edgeData.labelItems;
  const hasMergedLabels = Boolean(labelItems && labelItems.length > 1);
  const revealedByInteraction = Boolean(hovered || selected);
  const shouldRenderLabel =
    (edgeData.showLabel !== false || revealedByInteraction) &&
    (hasMergedLabels || Boolean(edgeData.labelText));

  return (
    <g
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      <BaseEdge
        id={id}
        path={edgePath}
        style={
          selected || hovered
            ? {
                ...style,
                strokeWidth: Math.max(Number(style?.strokeWidth ?? 1.5), 2),
                opacity: edgeData.dimmed ? 0.55 : 1,
              }
            : style
        }
        interactionWidth={18}
        markerStart={markerStart}
        markerEnd={markerEnd}
      />
      {shouldRenderLabel && (
        <EdgeLabelRenderer>
          {hasMergedLabels && labelItems ? (
            <div
              onMouseEnter={() => setHovered(true)}
              onMouseLeave={() => setHovered(false)}
              style={{
                position: "absolute",
                transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
                pointerEvents: "all",
                backgroundColor: "var(--color-surface)",
                opacity: edgeData.dimmed && !revealedByInteraction ? 0.32 : 1,
                border: "1px solid var(--color-border-default)",
                borderRadius: 5,
                padding: "2px 4px",
                whiteSpace: "nowrap",
              }}
              className="nodrag nopan inline-flex items-center gap-1 shadow-xs select-none"
            >
              {labelItems.map((item, idx) => (
                <span key={item.edgeId} className="inline-flex items-center gap-1">
                  {idx > 0 && (
                    <span className="text-[10px] text-ink-muted" aria-hidden="true">
                      ·
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      edgeData.onSelectEdge?.(item.edgeId, { x: e.clientX, y: e.clientY });
                    }}
                    style={{
                      color: item.ink,
                      backgroundColor: item.bg || "var(--color-surface-subtle)",
                      borderRadius: 3,
                      padding: "1px 5px",
                      fontSize: 11,
                      fontWeight: 500,
                      lineHeight: "15px",
                    }}
                    className="cursor-pointer border-0 transition-colors hover:brightness-95"
                  >
                    {edgeData.bidirectional || revealedByInteraction
                      ? `${item.direction === "reverse" ? "← " : "→ "}${item.text}`
                      : item.text}
                  </button>
                </span>
              ))}
            </div>
          ) : (
            <button
              type="button"
              onMouseEnter={() => setHovered(true)}
              onMouseLeave={() => setHovered(false)}
              onClick={(e) => {
                e.stopPropagation();
                edgeData.onSelectEdge?.(labelItems?.[0]?.edgeId ?? id, { x: e.clientX, y: e.clientY });
              }}
              style={{
                position: "absolute",
                transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
                pointerEvents: "all",
                color: edgeData.labelInk ?? "var(--color-ink-secondary)",
                backgroundColor: edgeData.labelBg ?? "var(--color-surface-subtle)",
                opacity: edgeData.dimmed && !revealedByInteraction ? 0.32 : 1,
                border: "1px solid var(--color-border-default)",
                borderRadius: 4,
                padding: "1px 6px",
                fontSize: 11,
                fontWeight: 500,
                lineHeight: "16px",
                whiteSpace: "nowrap",
              }}
              className="nodrag nopan cursor-pointer shadow-xs select-none transition-colors hover:brightness-95"
            >
              {revealedByInteraction && labelItems?.[0]
                ? `${labelItems[0].direction === "reverse" ? "← " : "→ "}${edgeData.labelText}`
                : edgeData.labelText}
            </button>
          )}
        </EdgeLabelRenderer>
      )}
    </g>
  );
});

/** Fallback wrapper used only when SmartAvoidEdge is rendered outside CanvasEdgeRoutingContext. */
function SmartAvoidEdgeWithFallbackNodes(props: EdgeProps) {
  const fallbackNodes = useNodes();
  const anyDragging = fallbackNodes.some((n) => n.dragging);
  const nodeBoxes: NodeBox[] = fallbackNodes.map((n) => {
    const isCapsule = (n.data?.node as { kind?: string } | undefined)?.kind === "capsule";
    return {
      id: n.id,
      x: n.position.x,
      y: n.position.y,
      width: n.measured?.width ?? (isCapsule ? 316 : 288),
      height: n.measured?.height ?? 180,
    };
  });
  return <SmartAvoidEdgeInner {...props} routingCtx={{ nodeBoxes, anyDragging }} />;
}

export const SmartAvoidEdge = memo(function SmartAvoidEdge(props: EdgeProps) {
  const routingCtx = useContext(CanvasEdgeRoutingContext);
  if (routingCtx) {
    return <SmartAvoidEdgeInner {...props} routingCtx={routingCtx} />;
  }
  return <SmartAvoidEdgeWithFallbackNodes {...props} />;
});
