import { Code2, ExternalLink, GitBranch, Globe, Image as ImageIcon, Maximize2, RefreshCw, Trash2 } from "lucide-react";
import { Badge, Button, cn } from "../../components/ui";
import { isTauriRuntime, openExternalUrl, openProjectPdf } from "../../platform/bridge";
import { SafeHtmlFrame } from "./SafeHtmlFrame";
import { type useNodeInspector } from "./useNodeInspector";

export function AttachmentList(model: NonNullable<ReturnType<typeof useNodeInspector>>) {
  const {
    locale, client, gitBound, workspaceDir, pushToast, detachNodeArtifact, isReplay, selectedNode,
    codePreviews, loadingCodeId, symbolImpacts, loadingSymbolId, setLightboxAtt, attachments,
    staleFindings, handlePreviewCode, handleInspectSymbols, handleRefreshCodeFingerprint,
  } = model;
  return (<>
          {attachments.map((att) => {
            const rawUrl = client ? client.artifactRawUrl(att.uri) : "";
            const codePrev = codePreviews[att.id];
            const isDriftFinding = staleFindings.some((f) => f.attachment_id === att.id);

            return (
              <div
                key={att.id}
                className="space-y-2 rounded-sm border border-border-subtle bg-surface-subtle p-2.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2">
                    {att.type === "image" ? (
                      <ImageIcon size={14} className="shrink-0 text-artifact-ink" aria-hidden="true" />
                    ) : att.type === "html" ? (
                      <Globe size={14} className="shrink-0 text-accent-link" aria-hidden="true" />
                    ) : att.type === "code_ref" ? (
                      <Code2 size={14} className="shrink-0 text-module-ink" aria-hidden="true" />
                    ) : (
                      <GitBranch size={14} className="shrink-0 text-ink-muted" aria-hidden="true" />
                    )}
                    <span className="truncate font-mono text-[13px] font-medium text-ink-primary">
                      {att.title}
                    </span>
                  </div>

                  <div className="flex shrink-0 items-center gap-1">
                    {(att.type === "image" || att.type === "html") && (
                      <button
                        type="button"
                        onClick={() => setLightboxAtt(att)}
                        title={locale === "zh" ? "放大" : "Expand"}
                        className="rounded-sm p-1.5 text-ink-muted hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
                      >
                        <Maximize2 size={14} aria-hidden="true" />
                      </button>
                    )}
                    {!isReplay && (
                      <button
                        type="button"
                        aria-label={locale === "zh" ? "解除挂载附件" : "Detach attachment"}
                        onClick={() => void detachNodeArtifact(selectedNode.id, att.id)}
                        className="rounded-sm p-1.5 text-ink-muted hover:bg-danger-bg hover:text-danger-ink cursor-pointer"
                      >
                        <Trash2 size={14} aria-hidden="true" />
                      </button>
                    )}
                  </div>
                </div>

                {att.type === "image" && rawUrl && (
                  <button
                    type="button"
                    onClick={() => setLightboxAtt(att)}
                    className="block w-full overflow-hidden rounded-sm border border-border-subtle bg-surface cursor-pointer"
                  >
                    <div className="aspect-[16/10] w-full">
                      <img
                        src={rawUrl}
                        alt={att.title}
                        loading="lazy"
                        className="h-full w-full object-contain bg-surface"
                      />
                    </div>
                  </button>
                )}

                {att.type === "html" && client && (
                  <SafeHtmlFrame
                    client={client}
                    uri={att.uri}
                    title={att.title}
                    className="h-52 w-full rounded-sm border border-border-subtle bg-surface"
                  />
                )}

                {att.type === "code_ref" && (
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between gap-2 text-xs text-ink-muted">
                      <span className="truncate font-mono" title={att.uri}>
                        {att.uri}
                        {att.line_start && att.line_end
                          ? `:${att.line_start}-${att.line_end}`
                          : ""}
                      </span>
                      <div className="flex shrink-0 items-center gap-1">
                        {gitBound && (
                          <Button
                            variant="ghost"
                            size="xs"
                            disabled={loadingSymbolId === att.id}
                            onClick={() => void handleInspectSymbols(att)}
                          >
                            {loadingSymbolId === att.id
                              ? "..."
                              : locale === "zh"
                                ? "符号"
                                : "Symbols"}
                          </Button>
                        )}
                        <Button
                          variant="secondary"
                          size="xs"
                          disabled={loadingCodeId === att.id}
                          onClick={() => void handlePreviewCode(att)}
                        >
                          {loadingCodeId === att.id
                            ? "..."
                            : codePrev
                              ? locale === "zh"
                                ? "刷新"
                                : "Refresh"
                              : locale === "zh"
                                ? "源码"
                                : "Code"}
                        </Button>
                      </div>
                    </div>

                    {symbolImpacts[att.id] && (
                      <div className="space-y-1.5 rounded-sm border border-border-subtle bg-surface p-2 text-xs">
                        <div className="flex flex-wrap items-center justify-between gap-1">
                          <span className="font-medium text-ink-primary">
                            {locale === "zh"
                              ? `定义符号 (${symbolImpacts[att.id].matched_symbols.length})`
                              : `Symbols (${symbolImpacts[att.id].matched_symbols.length})`}
                          </span>
                          <span className="text-[11px] text-ink-muted">
                            {locale === "zh"
                              ? `直接调用方 ${symbolImpacts[att.id].direct_importers.length} · 传递影响 ${symbolImpacts[att.id].transitive_importers.length}`
                              : `${symbolImpacts[att.id].direct_importers.length} callers · ${symbolImpacts[att.id].transitive_importers.length} transitive`}
                          </span>
                        </div>
                        {symbolImpacts[att.id].matched_symbols.length > 0 && (
                          <div className="flex flex-wrap gap-1">
                            {symbolImpacts[att.id].matched_symbols.slice(0, 12).map((sym) => (
                              <Badge key={`${sym.name}:${sym.line_start}`} className="font-mono text-[11px]">
                                {sym.name}
                                <span className="ml-1 opacity-65">L{sym.line_start}</span>
                              </Badge>
                            ))}
                          </div>
                        )}
                        {symbolImpacts[att.id].direct_importers.length > 0 && (
                          <div className="text-[11px] text-ink-secondary">
                            <span className="font-medium">
                              {locale === "zh" ? "引用方：" : "Imported by: "}
                            </span>
                            <span className="font-mono">
                              {symbolImpacts[att.id].direct_importers.slice(0, 6).join(", ")}
                            </span>
                          </div>
                        )}
                      </div>
                    )}

                    {codePrev ? (
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <Badge
                            tone={
                              codePrev.drift_status === "ok"
                                ? "success"
                                : codePrev.drift_status === "untracked"
                                  ? "neutral"
                                  : "danger"
                            }
                          >
                            {codePrev.drift_status === "ok"
                              ? locale === "zh"
                                ? "指纹同步"
                                : "Synced"
                              : codePrev.drift_status === "stale"
                                ? locale === "zh"
                                  ? "已漂移"
                                  : "Stale"
                                : codePrev.drift_status === "untracked"
                                  ? locale === "zh"
                                    ? "未记录指纹"
                                    : "Untracked"
                                  : locale === "zh"
                                    ? "缺失"
                                    : "Missing"}
                          </Badge>
                          {!isReplay &&
                            (codePrev.drift_status === "stale" ||
                            codePrev.drift_status === "untracked") &&
                            codePrev.sha256 && (
                            <button
                              type="button"
                              onClick={() => void handleRefreshCodeFingerprint(att, codePrev)}
                              className="inline-flex items-center gap-1 text-xs font-medium text-accent-link hover:underline cursor-pointer"
                            >
                              <RefreshCw size={12} aria-hidden="true" />
                              <span>{locale === "zh" ? "同步指纹" : "Sync"}</span>
                            </button>
                          )}
                        </div>
                        {codePrev.exists && (
                          <pre className="m-0 max-h-48 overflow-auto rounded-sm border border-border-subtle bg-surface p-2.5 font-mono text-xs leading-relaxed text-ink-primary">
                            {codePrev.content}
                          </pre>
                        )}
                      </div>
                    ) : (
                      <div className="space-y-1">
                        {isReplay && att.sha256 && (
                          <div className="flex items-center gap-1.5 text-[11px] text-warning-ink">
                            <Badge tone="warning">
                              {locale === "zh" ? "快照冻结片段" : "Frozen Snapshot"}
                            </Badge>
                            <span className="font-mono opacity-80">
                              sha256:{att.sha256.slice(0, 10)}
                            </span>
                          </div>
                        )}
                        {att.excerpt && (
                          <pre
                            className={cn(
                              "m-0 max-h-36 overflow-auto rounded-sm border p-2.5 font-mono text-xs leading-relaxed",
                              isDriftFinding && !isReplay
                                ? "border-danger-border bg-danger-bg text-danger-ink"
                                : "border-border-subtle bg-surface text-ink-secondary"
                            )}
                          >
                            {att.excerpt}
                          </pre>
                        )}
                      </div>
                    )}
                  </div>
                )}

                {att.type === "doc" && att.uri.startsWith("artifacts/") && /\.pdf$/i.test(att.uri) && client ? (
                  <Button size="sm" onClick={() => {
                    void openProjectPdf(workspaceDir, att.uri, () => client.fetchArtifactBlob(att.uri)).catch((err: unknown) => {
                      pushToast(err instanceof Error ? err.message : String(err), "error");
                    });
                  }}>
                    <ExternalLink size={12} aria-hidden="true" />
                    {locale === "zh" ? "打开 PDF" : "Open PDF"}
                  </Button>
                ) : (att.type === "repo" || att.type === "url" || att.type === "doc") && (
                  <a
                    href={att.uri.startsWith("http") ? att.uri : rawUrl}
                    target="_blank"
                    rel="noreferrer"
                    onClick={(ev) => {
                      const targetHref = att.uri.startsWith("http") ? att.uri : rawUrl;
                      if (targetHref && /^https?:\/\//i.test(targetHref) && isTauriRuntime()) {
                        ev.preventDefault();
                        void openExternalUrl(targetHref);
                      }
                    }}
                    className="inline-flex max-w-full items-center gap-1 truncate font-mono text-xs text-accent-link hover:underline"
                  >
                    <ExternalLink size={12} className="shrink-0" aria-hidden="true" />
                    <span className="truncate">{att.uri}</span>
                  </a>
                )}
              </div>
            );
          })}
  </>);
}
