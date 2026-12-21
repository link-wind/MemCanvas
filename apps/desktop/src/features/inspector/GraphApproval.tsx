import { ArrowRight, Pencil, Trash2 } from "lucide-react";
import type { NodeKind } from "../../api/types";
import { Badge, cn, Input, SelectMenu, Textarea } from "../../components/ui";
import { type useApprovalReview } from "./useApprovalReview";

function resolveDisplayName(
  raw: unknown,
  nodeTitleById: Map<string, string>,
  tempTitleById: Map<string, string>
): string {
  if (typeof raw !== "string" || !raw.trim()) return "—";
  const cleaned = raw.trim();
  if (tempTitleById.has(cleaned)) return tempTitleById.get(cleaned)!;
  if (tempTitleById.has(`$${cleaned}`)) return tempTitleById.get(`$${cleaned}`)!;
  const bare = cleaned.includes(":") ? cleaned.split(":")[1] : cleaned;
  return nodeTitleById.get(bare) || tempTitleById.get(bare) || bare;
}

export function GraphApproval(model: ReturnType<typeof useApprovalReview>) {
  const {
    locale, t, setHoveredNodeId, expandedRow, setExpandedRow, editingRow, setEditingRow,
    activeNodeOverrides, updateNodeOverride, nodeTitleById, args,
  } = model;
      const rawNodes = Array.isArray(args.upsert_nodes)
        ? (args.upsert_nodes as Array<Record<string, unknown>>)
        : [];
      const rawEdges = Array.isArray(args.link_edges)
        ? (args.link_edges as Array<Record<string, unknown>>)
        : [];
      const archiveIds = Array.isArray(args.archive_node_ids)
        ? args.archive_node_ids.map(String)
        : [];

      const tempTitleById = new Map<string, string>();
      for (const n of rawNodes) {
        const title = String(n.title ?? "");
        if (typeof n.temp_id === "string" && n.temp_id.trim()) {
          tempTitleById.set(n.temp_id.trim(), title);
          tempTitleById.set(n.temp_id.trim().replace(/^\$/, ""), title);
        }
        if (typeof n.node_id === "string" && n.node_id.trim()) {
          tempTitleById.set(n.node_id.trim(), title);
        }
      }

      return (
        <div className="space-y-2.5">
          {rawNodes.length > 0 && (
            <div className="space-y-1">
              {rawNodes.map((n, idx) => {
                const nid = typeof n.node_id === "string" ? n.node_id : "";
                const isUpdate = Boolean(nid && nodeTitleById.has(nid));
                const ov = activeNodeOverrides[idx];
                const isExcluded = Boolean(ov?.excluded);
                const kind = (ov?.kind ?? (typeof n.kind === "string" ? n.kind : "module")) as NodeKind;
                const title = ov?.title ?? String(n.title ?? "");
                const content = ov?.content ?? (typeof n.content === "string" ? n.content : "");
                const isOpen = expandedRow === idx;
                const isEditing = editingRow === idx;
                const isModified = Boolean(
                  ov &&
                    (ov.excluded ||
                      ov.title !== undefined ||
                      ov.kind !== undefined ||
                      ov.content !== undefined)
                );
                return (
                  <div
                    key={idx}
                    onMouseEnter={() => {
                      if (isUpdate) setHoveredNodeId(nid);
                    }}
                    onMouseLeave={() => setHoveredNodeId(null)}
                    className={cn(
                      "rounded-sm border bg-surface px-2.5 py-1.5 transition-colors",
                      isExcluded
                        ? "border-dashed border-border-subtle opacity-55"
                        : isModified
                          ? "border-accent-link/70"
                          : "border-border-subtle"
                    )}
                  >
                    <div className="flex items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={!isExcluded}
                        aria-label={
                          locale === "zh"
                            ? `包含提案节点 ${title || idx + 1}`
                            : `Include proposed node ${title || idx + 1}`
                        }
                        onChange={(e) =>
                          updateNodeOverride(idx, { excluded: !e.target.checked })
                        }
                        className="h-3.5 w-3.5 shrink-0 cursor-pointer accent-accent-link"
                      />
                      <button
                        type="button"
                        onClick={() => setExpandedRow(isOpen ? null : idx)}
                        className="flex min-w-0 flex-1 items-center gap-2 text-left cursor-pointer"
                      >
                        <span
                          className={cn(
                            "inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-sm font-mono text-xs font-bold",
                            isUpdate
                              ? "bg-evidence-bg text-accent-link"
                              : "bg-artifact-bg text-artifact-ink"
                          )}
                        >
                          {isUpdate ? "~" : "+"}
                        </span>
                        <Badge tone={kind} className="shrink-0">
                          {t.nodeKinds[kind] || kind}
                        </Badge>
                        <span
                          className={cn(
                            "min-w-0 flex-1 truncate text-[13px] font-medium text-ink-primary",
                            isExcluded && "line-through text-ink-muted"
                          )}
                        >
                          {title}
                        </span>
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditingRow(isEditing ? null : idx)}
                        aria-label={
                          locale === "zh"
                            ? `微调提案节点 ${title || idx + 1}`
                            : `Edit proposed node ${title || idx + 1}`
                        }
                        title={locale === "zh" ? "就地微调参数（画布幽灵预览同步更新）" : "Edit in place (live canvas ghost preview)"}
                        className={cn(
                          "shrink-0 rounded-sm p-1 transition-colors cursor-pointer",
                          isEditing
                            ? "bg-surface-active text-accent-link"
                            : "text-ink-muted hover:bg-surface-muted hover:text-ink-primary"
                        )}
                      >
                        <Pencil size={12} aria-hidden="true" />
                      </button>
                    </div>
                    {isEditing && !isExcluded && (
                      <div className="mt-2 space-y-1.5 border-t border-border-subtle pt-2">
                        <div className="flex items-center gap-1.5">
                          <Input
                            fieldSize="sm"
                            aria-label={locale === "zh" ? "提案节点标题" : "Proposed node title"}
                            value={title}
                            onChange={(e) => updateNodeOverride(idx, { title: e.target.value })}
                            className="flex-1"
                          />
                          <SelectMenu
                            ariaLabel={locale === "zh" ? "提案节点类型" : "Proposed node kind"}
                            size="sm"
                            value={kind}
                            onSelect={(next) =>
                              updateNodeOverride(idx, { kind: next as NodeKind })
                            }
                            options={(
                              [
                                "module",
                                "decision",
                                "evidence",
                                "artifact",
                                "claim",
                                "question",
                                "reference",
                              ] as NodeKind[]
                            ).map((k) => ({ value: k, label: t.nodeKinds[k] }))}
                          />
                        </div>
                        <Textarea
                          rows={2}
                          aria-label={locale === "zh" ? "提案节点内容" : "Proposed node content"}
                          value={content}
                          onChange={(e) => updateNodeOverride(idx, { content: e.target.value })}
                          placeholder={locale === "zh" ? "节点摘要或说明…" : "Node summary…"}
                        />
                      </div>
                    )}
                    {!isEditing && isOpen && content && (
                      <p className="m-0 mt-1.5 border-t border-border-subtle pt-1.5 text-xs leading-relaxed text-ink-secondary">
                        {content}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {archiveIds.length > 0 && (
            <div className="space-y-1">
              {archiveIds.map((aid) => (
                <div
                  key={aid}
                  className="flex items-center gap-2 rounded-sm border border-danger-border/60 bg-danger-bg/60 px-2.5 py-1.5 text-xs text-danger-ink"
                >
                  <Trash2 size={12} className="shrink-0" aria-hidden="true" />
                  <span className="truncate font-medium">
                    {locale === "zh" ? "删除节点：" : "Remove: "}
                    {nodeTitleById.get(aid) || aid}
                  </span>
                </div>
              ))}
            </div>
          )}

          {rawEdges.length > 0 && (
            <div className="space-y-1 border-t border-border-subtle pt-2">
              {rawEdges.map((e, idx) => {
                const rel = String(e.relation ?? "cites") as keyof typeof t.edgeRelations;
                return (
                  <div
                    key={idx}
                    className="flex items-center gap-1.5 text-xs text-ink-secondary"
                  >
                    <span className="max-w-[120px] truncate font-medium text-ink-primary">
                      {resolveDisplayName(e.src, nodeTitleById, tempTitleById)}
                    </span>
                    <ArrowRight size={12} className="shrink-0 text-ink-faint" aria-hidden="true" />
                    <span className="max-w-[120px] truncate font-medium text-ink-primary">
                      {resolveDisplayName(e.dst, nodeTitleById, tempTitleById)}
                    </span>
                    <Badge tone="neutral" className="ml-auto shrink-0">
                      {t.edgeRelations[rel] || rel}
                    </Badge>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      );
}
