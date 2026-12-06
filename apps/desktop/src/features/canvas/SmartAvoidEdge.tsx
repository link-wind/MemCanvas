import { memo } from "react";
import {
  BaseEdge,
  EdgeLabelRenderer,
  getSmoothStepPath,
  Position,
  useNodes,
  type EdgeProps,
} from "@xyflow/react";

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

export interface SmartAvoidEdgeData extends Record<string, unknown> {
  labelText?: string;
  labelInk?: string;
  labelBg?: string;
  dimmed?: boolean;
  laneIndex?: number;
  laneCount?: number;
}

const OBSTACLE_PAD = 20;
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

function segmentOverlapLength(a: Point2D, b: Point2D, rect: NodeBox): number {
  const rx1 = rect.x;
  const rx2 = rect.x + rect.width;
  const ry1 = rect.y;
  const ry2 = rect.y + rect.height;

  if (Math.abs(a.y - b.y) < 0.5) {
    const y = a.y;
    if (y <= ry1 || y >= ry2) return 0;
    const minX = Math.min(a.x, b.x);
    const maxX = Math.max(a.x, b.x);
    return Math.max(0, Math.min(maxX, rx2) - Math.max(minX, rx1));
  }
  if (Math.abs(a.x - b.x) < 0.5) {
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
    if (prev && Math.hypot(pt.x - prev.x, pt.y - prev.y) < 0.5) continue;
    out.push(pt);
    while (out.length >= 3) {
      const a = out[out.length - 3];
      const b = out[out.length - 2];
      const c = out[out.length - 1];
      const sameX = Math.abs(a.x - b.x) < 0.5 && Math.abs(b.x - c.x) < 0.5;
      const sameY = Math.abs(a.y - b.y) < 0.5 && Math.abs(b.y - c.y) < 0.5;
      if (sameX || sameY) {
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
): number {
  let overlap = 0;
  for (let i = 1; i < pts.length; i++) {
    for (const r of blockingRects) {
      overlap += segmentOverlapLength(pts[i - 1], pts[i], r);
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
  return overlap * 1000 + labelPenalty + manhattanLength(pts) + pts.length * 8;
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
  const exitDir = sourcePosition === Position.Top ? -1 : 1;
  const entryDir = targetPosition === Position.Bottom ? 1 : -1;

  const pStart: Point2D = { x: sourceX, y: sourceY };
  const pEnd: Point2D = { x: targetX, y: targetY };
  const exitY = sourceY + exitDir * STUB_LEN + (exitDir > 0 ? Math.abs(laneOffset) * 0.25 : -Math.abs(laneOffset) * 0.25);
  const entryY = targetY + entryDir * STUB_LEN + (entryDir < 0 ? -Math.abs(laneOffset) * 0.25 : Math.abs(laneOffset) * 0.25);

  const blockingRects = nodeBoxes
    .filter((b) => b.id !== sourceId && b.id !== targetId)
    .map((b) => inflateBox(b, OBSTACLE_PAD));
  const endpointRects = nodeBoxes
    .filter((b) => b.id === sourceId || b.id === targetId)
    .map((b) => inflateBox(b, 8));
  const allPaddedRects = [...blockingRects, ...endpointRects];

  const candidates: Point2D[][] = [];

  // 1. Standard 3-segment smoothstep candidates at varying midY fractions
  const minY = Math.min(exitY, entryY);
  const maxY = Math.max(exitY, entryY);
  if (Math.abs(sourceX - targetX) < 1) {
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

  let bestWaypoints = candidates[0];
  let bestScore = Infinity;

  for (const raw of candidates) {
    const pts = simplifyPolyline(raw);
    const labelPt = pickLabelPoint(pts, allPaddedRects, laneOffset);
    const sc = scoreCandidate(pts, labelPt, blockingRects, endpointRects);
    if (sc < bestScore) {
      bestScore = sc;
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

export const SmartAvoidEdge = memo(function SmartAvoidEdge({
  id,
  source,
  target,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  style,
  markerEnd,
  data,
}: EdgeProps) {
  const nodes = useNodes();
  const edgeData = (data ?? {}) as SmartAvoidEdgeData;
  const anyDragging = nodes.some((n) => n.dragging);

  let edgePath: string;
  let labelX: number;
  let labelY: number;

  if (anyDragging) {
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
  } else {
    const nodeBoxes: NodeBox[] = nodes.map((n) => {
      const isCapsule = (n.data?.node as { kind?: string } | undefined)?.kind === "capsule";
      const width = n.measured?.width ?? (isCapsule ? 316 : 288);
      const height = n.measured?.height ?? 180;
      return {
        id: n.id,
        x: n.position.x,
        y: n.position.y,
        width,
        height,
      };
    });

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

  return (
    <>
      <BaseEdge id={id} path={edgePath} style={style} markerEnd={markerEnd} />
      {edgeData.labelText && (
        <EdgeLabelRenderer>
          <div
            style={{
              position: "absolute",
              transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
              pointerEvents: "all",
              color: edgeData.labelInk ?? "#334155",
              backgroundColor: edgeData.labelBg ?? "#ffffff",
              opacity: edgeData.dimmed ? 0.16 : 0.96,
              border: "1px solid #e2e8f0",
              borderRadius: 999,
              padding: "2px 8px",
              fontSize: 12,
              fontWeight: 500,
              lineHeight: "16px",
              boxShadow: "0 1px 2px rgba(15, 23, 42, 0.05)",
              whiteSpace: "nowrap",
            }}
            className="nodrag nopan select-none"
          >
            {edgeData.labelText}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  );
});
