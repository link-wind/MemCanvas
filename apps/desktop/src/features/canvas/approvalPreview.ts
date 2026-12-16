import type { EdgeRelation, NodeKind, NodeModel, PendingApprovalItem } from "../../api/types";
import type { Locale } from "../../i18n/translations";

export interface ApprovalNodeDraftOverride {
  title?: string;
  kind?: NodeKind;
  content?: string;
  excluded?: boolean;
}

export interface ApprovalDraftEdits {
  approvalId: string;
  nodesByIndex: Record<number, ApprovalNodeDraftOverride>;
}

export interface ApprovalGhostNode {
  id: string;
  node: NodeModel;
  position: { x: number; y: number };
}

export interface ApprovalGhostEdge {
  id: string;
  source: string;
  target: string;
  relation: EdgeRelation;
}

export interface ApprovalGhostPreview {
  ghostNodes: ApprovalGhostNode[];
  ghostEdges: ApprovalGhostEdge[];
  updatingNodeIds: Set<string>;
  removingNodeIds: Set<string>;
}

const VALID_KINDS = new Set<NodeKind>([
  "module",
  "artifact",
  "reference",
  "evidence",
  "claim",
  "decision",
  "question",
  "capsule",
]);

const VALID_RELATIONS = new Set<EdgeRelation>([
  "supports",
  "contradicts",
  "qualifies",
  "depends_on",
  "implements",
  "references",
  "cites",
  "supersedes",
]);

function normalizeKind(raw: unknown): NodeKind {
  return typeof raw === "string" && VALID_KINDS.has(raw as NodeKind)
    ? (raw as NodeKind)
    : "module";
}

function normalizeRelation(raw: unknown): EdgeRelation {
  return typeof raw === "string" && VALID_RELATIONS.has(raw as EdgeRelation)
    ? (raw as EdgeRelation)
    : "references";
}

function stripCanvasPrefix(raw: unknown): string {
  if (typeof raw !== "string") return "";
  const trimmed = raw.trim();
  if (!trimmed) return "";
  return trimmed.includes(":") ? trimmed.split(":")[1] : trimmed;
}

export function countApprovalEdits(edits: ApprovalDraftEdits | null, approvalId: string): number {
  if (!edits || edits.approvalId !== approvalId) return 0;
  let count = 0;
  for (const override of Object.values(edits.nodesByIndex)) {
    if (
      override.excluded ||
      override.title !== undefined ||
      override.kind !== undefined ||
      override.content !== undefined
    ) {
      count += 1;
    }
  }
  return count;
}

export function formatApprovalEditsReason(
  pending: PendingApprovalItem,
  edits: ApprovalDraftEdits | null,
  locale: Locale
): string {
  if (!edits || edits.approvalId !== pending.approval_id) return "";
  const args = pending.args || {};
  const lines: string[] = [];

  if (pending.name === "mutate_graph") {
    const rawNodes = Array.isArray(args.upsert_nodes)
      ? (args.upsert_nodes as Array<Record<string, unknown>>)
      : [];
    rawNodes.forEach((raw, idx) => {
      const ov = edits.nodesByIndex[idx];
      if (!ov) return;
      const origTitle = String(raw.title ?? `#${idx + 1}`);
      if (ov.excluded) {
        lines.push(
          locale === "zh"
            ? `- 跳过节点「${origTitle}」（不要创建/修改此项）`
            : `- Skip node "${origTitle}" (do not create/update this item)`
        );
        return;
      }
      const changes: string[] = [];
      if (ov.title !== undefined && ov.title.trim() && ov.title.trim() !== origTitle) {
        changes.push(locale === "zh" ? `标题改为「${ov.title.trim()}」` : `title -> "${ov.title.trim()}"`);
      }
      if (ov.kind !== undefined && ov.kind !== normalizeKind(raw.kind)) {
        changes.push(locale === "zh" ? `类型改为 ${ov.kind}` : `kind -> ${ov.kind}`);
      }
      if (ov.content !== undefined && ov.content !== String(raw.content ?? "")) {
        changes.push(locale === "zh" ? `正文改为：${ov.content}` : `content -> ${ov.content}`);
      }
      if (changes.length > 0) {
        lines.push(`- [${origTitle}]: ${changes.join("; ")}`);
      }
    });
  } else if (pending.name === "upsert_node") {
    const ov = edits.nodesByIndex[0];
    if (ov) {
      const origTitle = String(args.title ?? "");
      if (ov.title !== undefined && ov.title.trim() && ov.title.trim() !== origTitle) {
        lines.push(locale === "zh" ? `- 标题改为「${ov.title.trim()}」` : `- title -> "${ov.title.trim()}"`);
      }
      if (ov.kind !== undefined && ov.kind !== normalizeKind(args.kind)) {
        lines.push(locale === "zh" ? `- 类型改为 ${ov.kind}` : `- kind -> ${ov.kind}`);
      }
      if (ov.content !== undefined && ov.content !== String(args.content ?? "")) {
        lines.push(locale === "zh" ? `- 正文改为：${ov.content}` : `- content -> ${ov.content}`);
      }
    }
  }

  if (lines.length === 0) return "";
  const header =
    locale === "zh"
      ? "请按以下人工微调重新提交本次画布修改："
      : "Please re-propose this canvas mutation with these user edits:";
  return `${header}\n${lines.join("\n")}`;
}

export function deriveApprovalGhostPreview(params: {
  pending: PendingApprovalItem | null;
  approvalCanvasId: string | undefined;
  canvasId: string;
  activeNodes: NodeModel[];
  existingPositions: Map<string, { x: number; y: number; width: number; height: number }>;
  edits: ApprovalDraftEdits | null;
}): ApprovalGhostPreview {
  const empty: ApprovalGhostPreview = {
    ghostNodes: [],
    ghostEdges: [],
    updatingNodeIds: new Set(),
    removingNodeIds: new Set(),
  };
  const { pending, approvalCanvasId, canvasId, activeNodes, existingPositions, edits } = params;
  if (!pending || approvalCanvasId !== canvasId) return empty;

  const args = pending.args || {};
  const existingIds = new Set(activeNodes.map((n) => n.id));
  const activeEdits = edits?.approvalId === pending.approval_id ? edits.nodesByIndex : {};

  // Compute safe placement anchor to the right of existing graph bounds
  let maxX = 80;
  let minY = 80;
  let hasBoxes = false;
  for (const box of existingPositions.values()) {
    if (!hasBoxes) {
      maxX = box.x + box.width;
      minY = box.y;
      hasBoxes = true;
    } else {
      maxX = Math.max(maxX, box.x + box.width);
      minY = Math.min(minY, box.y);
    }
  }
  const anchorX = hasBoxes ? maxX + 96 : 120;
  const anchorY = hasBoxes ? minY : 120;

  const ghostNodes: ApprovalGhostNode[] = [];
  const ghostEdges: ApprovalGhostEdge[] = [];
  const updatingNodeIds = new Set<string>();
  const removingNodeIds = new Set<string>();
  const tempIdToGhostId = new Map<string, string>();
  const excludedTempIds = new Set<string>();

  const pushGhostNode = (idx: number, raw: Record<string, unknown>) => {
    const ov = activeEdits[idx];
    const tempId = typeof raw.temp_id === "string" ? raw.temp_id.trim() : "";
    if (ov?.excluded) {
      if (tempId) {
        excludedTempIds.add(tempId);
        excludedTempIds.add(tempId.replace(/^\$/, ""));
      }
      return;
    }
    const existingId = stripCanvasPrefix(raw.node_id);
    if (existingId && existingIds.has(existingId)) {
      updatingNodeIds.add(existingId);
      return;
    }
    const ghostId = `__ghost_${pending.approval_id}_${idx}`;
    const col = ghostNodes.length % 2;
    const row = Math.floor(ghostNodes.length / 2);
    const kind = ov?.kind ?? normalizeKind(raw.kind);
    const title = (ov?.title ?? String(raw.title ?? "")).trim() || `Proposed ${kind}`;
    const content = ov?.content ?? (typeof raw.content === "string" ? raw.content : "");

    if (tempId) {
      tempIdToGhostId.set(tempId, ghostId);
      tempIdToGhostId.set(tempId.replace(/^\$/, ""), ghostId);
      tempIdToGhostId.set(`$${tempId.replace(/^\$/, "")}`, ghostId);
    }

    ghostNodes.push({
      id: ghostId,
      position: { x: anchorX + col * 316, y: anchorY + row * 184 },
      node: {
        id: ghostId,
        canvas_id: canvasId,
        kind,
        title,
        content,
        source_ref: null,
        status: "proposed",
        metadata: typeof raw.zone === "string" ? { zone: raw.zone } : {},
      },
    });
  };

  if (pending.name === "mutate_graph") {
    const rawNodes = Array.isArray(args.upsert_nodes)
      ? (args.upsert_nodes as Array<Record<string, unknown>>)
      : [];
    rawNodes.forEach((raw, idx) => pushGhostNode(idx, raw));

    if (Array.isArray(args.archive_node_ids)) {
      for (const rawId of args.archive_node_ids) {
        const id = stripCanvasPrefix(rawId);
        if (id && existingIds.has(id)) removingNodeIds.add(id);
      }
    }

    const rawEdges = Array.isArray(args.link_edges)
      ? (args.link_edges as Array<Record<string, unknown>>)
      : [];
    rawEdges.forEach((raw, idx) => {
      const resolveEnd = (val: unknown): string | null => {
        if (typeof val !== "string" || !val.trim()) return null;
        const cleaned = val.trim();
        if (excludedTempIds.has(cleaned) || excludedTempIds.has(cleaned.replace(/^\$/, ""))) {
          return null;
        }
        const ghostTarget =
          tempIdToGhostId.get(cleaned) ?? tempIdToGhostId.get(cleaned.replace(/^\$/, ""));
        if (ghostTarget) return ghostTarget;
        const bare = stripCanvasPrefix(cleaned);
        return existingIds.has(bare) ? bare : null;
      };
      const source = resolveEnd(raw.src);
      const target = resolveEnd(raw.dst);
      if (source && target && source !== target) {
        ghostEdges.push({
          id: `__ghost_edge_${pending.approval_id}_${idx}`,
          source,
          target,
          relation: normalizeRelation(raw.relation),
        });
      }
    });
  } else if (pending.name === "upsert_node") {
    pushGhostNode(0, args);
  } else if (pending.name === "link_nodes") {
    const rawEdges = Array.isArray(args.edges)
      ? (args.edges as Array<Record<string, unknown>>)
      : [];
    rawEdges.forEach((raw, idx) => {
      const source = stripCanvasPrefix(raw.src_ref ?? raw.src);
      const target = stripCanvasPrefix(raw.dst_ref ?? raw.dst);
      if (existingIds.has(source) && existingIds.has(target) && source !== target) {
        ghostEdges.push({
          id: `__ghost_edge_${pending.approval_id}_${idx}`,
          source,
          target,
          relation: normalizeRelation(raw.relation),
        });
      }
    });
  } else if (pending.name === "attach_artifact") {
    const nid = stripCanvasPrefix(args.node_id);
    if (nid && existingIds.has(nid)) updatingNodeIds.add(nid);
  } else if (pending.name === "compact_subcanvas") {
    if (Array.isArray(args.node_ids)) {
      for (const rawId of args.node_ids) {
        const nid = stripCanvasPrefix(rawId);
        if (nid && existingIds.has(nid)) updatingNodeIds.add(nid);
      }
    }
  }

  return { ghostNodes, ghostEdges, updatingNodeIds, removingNodeIds };
}
