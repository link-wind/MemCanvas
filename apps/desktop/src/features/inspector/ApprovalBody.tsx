import { Code2, ExternalLink, FileCode2, Globe, Maximize2, Pencil, Trash2 } from "lucide-react";
import type { NodeKind } from "../../api/types";
import { Badge, cn, Dialog, Input, SegmentedControl, Textarea } from "../../components/ui";
import { injectStrictPreviewCsp } from "./SafeHtmlFrame";
import { type useApprovalReview } from "./useApprovalReview";
import { GraphApproval } from "./GraphApproval";

function formatByteSize(text: string): string {
  const bytes = new TextEncoder().encode(text).length;
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(1)} KB`;
}

export function ApprovalBody(model: ReturnType<typeof useApprovalReview>) {
  const {
    pending, locale, t, canvases, showJson, artifactTab, setArtifactTab, lightboxOpen, setLightboxOpen,
    editingRow, setEditingRow, activeNodeOverrides, updateNodeOverride, nodeTitleById, args, codex,
  } = model;

    if (showJson) {
      return (
        <pre className="m-0 max-h-[210px] overflow-auto rounded-sm border border-border-subtle bg-surface p-2.5 font-mono text-xs leading-relaxed text-ink-primary">
          {JSON.stringify(args, null, 2)}
        </pre>
      );
    }

    if (codex) {
      const { command, reason, changes, cwd, workdir, ...extra } = args;
      const directories = [...new Set([cwd, workdir].filter(Boolean).map(String))];
      return (
        <div className="space-y-2 text-xs">
          {!!reason && <p className="whitespace-pre-wrap break-words">{String(reason)}</p>}
          {command != null && <pre className="m-0 whitespace-pre-wrap break-all rounded-sm bg-surface p-2 font-mono">
            {typeof command === "string" ? command : JSON.stringify(command, null, 2)}
          </pre>}
          {changes != null && <pre className="m-0 whitespace-pre-wrap break-all rounded-sm bg-surface p-2 font-mono">
            {JSON.stringify(changes, null, 2)}
          </pre>}
          {directories.map(dir => <p key={dir} className="break-all text-ink-secondary">
            {locale === "zh" ? "工作目录" : "Working directory"} · <code>{dir}</code>
          </p>)}
          {!!Object.keys(extra).length &&
            <pre className="m-0 whitespace-pre-wrap break-all text-ink-secondary">{JSON.stringify(extra, null, 2)}</pre>}
        </div>
      );
    }

    // 1. attach_artifact structured preview (with live sandboxed HTML / SVG preview!)
    if (pending.name === "attach_artifact") {
      const attType = String(args.type ?? "doc");
      const title = String(args.title ?? "");
      const filename = String(args.filename ?? args.uri ?? "");
      const contentText = typeof args.content_text === "string" ? args.content_text : "";
      const uri = typeof args.uri === "string" ? args.uri : "";
      const isHtmlPreview = attType === "html" && contentText.trim().length > 0;
      const isSvgPreview =
        attType === "image" && contentText.trim().toLowerCase().includes("<svg");
      const hasLivePreview = isHtmlPreview || isSvgPreview;

      const svgDataUrl = isSvgPreview
        ? `data:image/svg+xml;charset=utf-8,${encodeURIComponent(contentText)}`
        : "";

      return (
        <div className="space-y-2">
          <div className="flex items-center justify-between gap-2 rounded-sm border border-border-subtle bg-surface px-2.5 py-2">
            <div className="flex min-w-0 items-center gap-2">
              {attType === "html" ? (
                <Globe size={14} className="shrink-0 text-accent-link" aria-hidden="true" />
              ) : attType === "code_ref" ? (
                <Code2 size={14} className="shrink-0 text-module-ink" aria-hidden="true" />
              ) : (
                <FileCode2 size={14} className="shrink-0 text-artifact-ink" aria-hidden="true" />
              )}
              <div className="min-w-0">
                <div className="truncate text-[13px] font-medium text-ink-primary">{title}</div>
                {filename && (
                  <div className="truncate font-mono text-xs text-ink-muted">
                    {filename}
                    {contentText ? ` · ${formatByteSize(contentText)}` : ""}
                  </div>
                )}
              </div>
            </div>
            {hasLivePreview && (
              <button
                type="button"
                onClick={() => setLightboxOpen(true)}
                title={locale === "zh" ? "放大预览" : "Expand preview"}
                className="shrink-0 rounded-sm p-1.5 text-ink-muted hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
              >
                <Maximize2 size={14} aria-hidden="true" />
              </button>
            )}
          </div>

          {hasLivePreview && (
            <div className="space-y-2">
              <SegmentedControl
                ariaLabel="Artifact preview mode"
                size="xs"
                value={artifactTab}
                onChange={setArtifactTab}
                options={[
                  { value: "preview", label: locale === "zh" ? "实时预览" : "Preview" },
                  { value: "source", label: locale === "zh" ? "源码" : "Source" },
                ]}
              />
              {artifactTab === "preview" ? (
                isHtmlPreview ? (
                  <iframe
                    srcDoc={injectStrictPreviewCsp(contentText)}
                    title={title || "HTML preview"}
                    sandbox="allow-scripts"
                    className="h-44 w-full rounded-sm border border-border-subtle bg-surface"
                  />
                ) : (
                  <div className="overflow-hidden rounded-sm border border-border-subtle bg-surface p-2">
                    <img
                      src={svgDataUrl}
                      alt={title}
                      className="max-h-44 w-full object-contain"
                    />
                  </div>
                )
              ) : (
                <pre className="m-0 max-h-40 overflow-auto rounded-sm border border-border-subtle bg-surface p-2.5 font-mono text-xs leading-relaxed text-ink-secondary">
                  {contentText.slice(0, 4000)}
                  {contentText.length > 4000 ? "\n… (已截断)" : ""}
                </pre>
              )}
            </div>
          )}

          {!hasLivePreview && uri && (
            <div className="flex items-center gap-1.5 rounded-sm border border-border-subtle bg-surface px-2.5 py-1.5 font-mono text-xs text-ink-secondary">
              <ExternalLink size={12} className="shrink-0 text-ink-muted" aria-hidden="true" />
              <span className="truncate">
                {uri}
                {args.line_start && args.line_end
                  ? `:${String(args.line_start)}-${String(args.line_end)}`
                  : ""}
              </span>
            </div>
          )}

          {!hasLivePreview && typeof args.excerpt === "string" && args.excerpt.trim() && (
            <pre className="m-0 max-h-28 overflow-auto rounded-sm border border-border-subtle bg-surface p-2 font-mono text-xs text-ink-secondary">
              {args.excerpt}
            </pre>
          )}

          {hasLivePreview && (
            <Dialog
              open={lightboxOpen}
              onClose={() => setLightboxOpen(false)}
              title={title || filename}
              size="lg"
            >
              {isHtmlPreview ? (
                <iframe
                  srcDoc={injectStrictPreviewCsp(contentText)}
                  title={title || "HTML preview"}
                  sandbox="allow-scripts"
                  className="h-[70vh] w-full rounded-sm border border-border-subtle bg-surface"
                />
              ) : (
                <img
                  src={svgDataUrl}
                  alt={title}
                  className="max-h-[75vh] w-full rounded-sm border border-border-subtle bg-surface object-contain"
                />
              )}
            </Dialog>
          )}
        </div>
      );
    }

    if (pending.name === "mutate_graph") return <GraphApproval {...model} />;
    // 3. upsert_node (supports Edit-in-Place with live canvas ghost preview)
    if (pending.name === "upsert_node") {
      const ov = activeNodeOverrides[0];
      const kind = (ov?.kind ?? (typeof args.kind === "string" ? args.kind : "module")) as NodeKind;
      const title = ov?.title ?? String(args.title ?? "");
      const content = ov?.content ?? (typeof args.content === "string" ? args.content : "");
      const isEditing = editingRow === 0;
      return (
        <div className="space-y-1.5 rounded-sm border border-border-subtle bg-surface p-2.5">
          <div className="flex items-center gap-2">
            <Badge tone={kind}>{t.nodeKinds[kind] || kind}</Badge>
            <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-ink-primary">
              {title}
            </span>
            <button
              type="button"
              onClick={() => setEditingRow(isEditing ? null : 0)}
              aria-label={locale === "zh" ? "微调提案节点" : "Edit proposed node"}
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
          {isEditing ? (
            <div className="space-y-1.5 border-t border-border-subtle pt-2">
              <Input
                fieldSize="sm"
                aria-label={locale === "zh" ? "提案节点标题" : "Proposed node title"}
                value={title}
                onChange={(e) => updateNodeOverride(0, { title: e.target.value })}
              />
              <Textarea
                rows={2}
                aria-label={locale === "zh" ? "提案节点内容" : "Proposed node content"}
                value={content}
                onChange={(e) => updateNodeOverride(0, { content: e.target.value })}
              />
            </div>
          ) : (
            content.trim() && (
              <p className="m-0 line-clamp-4 text-xs leading-relaxed text-ink-secondary">
                {content}
              </p>
            )
          )}
        </div>
      );
    }

    // 3b. compact_subcanvas preview
    if (pending.name === "compact_subcanvas") {
      const ids = Array.isArray(args.node_ids) ? args.node_ids.map(String) : [];
      return (
        <div className="space-y-2 rounded-sm border border-capsule-border bg-capsule-bg/35 p-2.5 text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="font-semibold text-ink-primary">
              {String(args.subcanvas_title || (locale === "zh" ? "新建子画布胶囊" : "New sub-canvas Capsule"))}
            </span>
            <Badge tone="capsule">
              {ids.length} {locale === "zh" ? "个节点" : "nodes"}
            </Badge>
          </div>
          {typeof args.purpose === "string" && args.purpose.trim() && (
            <p className="m-0 text-ink-secondary">{args.purpose}</p>
          )}
          {ids.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {ids.map((id) => (
                <span
                  key={id}
                  className="rounded-sm border border-border-default bg-surface px-2 py-0.5 text-xs text-ink-primary"
                >
                  {nodeTitleById.get(id) || id}
                </span>
              ))}
            </div>
          )}
        </div>
      );
    }

    if (pending.name === "delete_canvas") {
      const cid = String(args.canvas_id ?? "");
      const target = canvases.find((c) => c.id === cid);
      return (
        <div className="space-y-1.5 rounded-sm border border-danger-border/70 bg-danger-bg/50 p-2.5 text-xs text-danger-ink">
          <div className="flex items-center gap-2 font-semibold">
            <Trash2 size={13} className="shrink-0" aria-hidden="true" />
            <span>{target ? target.title : cid}</span>
          </div>
          <p className="m-0 text-ink-secondary">
            {locale === "zh"
              ? "将从工作区删除该画布及其未被引用的内部节点与快照。"
              : "Deletes this canvas and its unreferenced nodes/snapshots from the workspace."}
          </p>
        </div>
      );
    }

    // 4. Generic readable key-value summary for create_canvas / pack_canvas / link_nodes / others
    const entries = Object.entries(args).filter(([, v]) => v !== undefined && v !== null && v !== "");
    return (
      <div className="space-y-1.5 rounded-sm border border-border-subtle bg-surface p-2.5 text-xs">
        {entries.map(([k, v]) => (
          <div key={k} className="flex items-start gap-2">
            <span className="shrink-0 font-mono text-ink-muted">{k}</span>
            <span className="min-w-0 flex-1 break-words text-ink-primary">
              {typeof v === "string"
                ? v.slice(0, 200)
                : JSON.stringify(v).slice(0, 200)}
            </span>
          </div>
        ))}
      </div>
    );
}
