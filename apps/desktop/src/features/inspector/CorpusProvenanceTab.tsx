import {
  BookText,
  ChevronRight,
  Code2,
  Download,
  FileText,
  GitBranch,
  Globe,
  Image as ImageIcon,
  Plus,
  Search,
  Upload,
} from "lucide-react";
import { useMemo, useState } from "react";

import { Badge, Button, cn, Input, SegmentedControl } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { PdfProvenanceViewer } from "./PdfProvenanceViewer";

export function CorpusProvenanceTab() {
  const locale = useWorkspaceStore((s) => s.locale);
  const client = useWorkspaceStore((s) => s.client);
  const documents = useWorkspaceStore((s) => s.documents);
  const artifacts = useWorkspaceStore((s) => s.artifacts);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const setRightSidebarOpen = useWorkspaceStore((s) => s.setRightSidebarOpen);

  const detail = useCanvasStore((s) => s.detail);
  const selectedNodeId = useCanvasStore((s) => s.selectedNodeId);
  const setSelectedNodeId = useCanvasStore((s) => s.setSelectedNodeId);
  const upsertNode = useCanvasStore((s) => s.upsertNode);
  const attachNodeArtifact = useCanvasStore((s) => s.attachNodeArtifact);

  const resolvedSource = useInspectorStore((s) => s.resolvedSource);
  const corpusQuery = useInspectorStore((s) => s.corpusQuery);
  const corpusHits = useInspectorStore((s) => s.corpusHits);
  const searchingCorpus = useInspectorStore((s) => s.searchingCorpus);
  const setCorpusQuery = useInspectorStore((s) => s.setCorpusQuery);
  const setRightPanelMode = useInspectorStore((s) => s.setRightPanelMode);
  const searchCorpus = useInspectorStore((s) => s.searchCorpus);
  const uploadDocument = useInspectorStore((s) => s.uploadDocument);
  const uploadWorkspaceArtifact = useInspectorStore((s) => s.uploadWorkspaceArtifact);
  const ingestArxiv = useInspectorStore((s) => s.ingestArxiv);

  const t = TRANSLATIONS[locale];
  const [arxivId, setArxivId] = useState("");
  const [fetchingArxiv, setFetchingArxiv] = useState(false);
  const [provenanceView, setProvenanceView] = useState<"text" | "pdf">("text");
  const [previewPdfDocId, setPreviewPdfDocId] = useState<string | null>(null);

  const canvasMountedCodeAndRepos = useMemo(() => {
    const items: Array<{
      nodeId: string;
      nodeTitle: string;
      type: string;
      title: string;
      uri: string;
    }> = [];
    for (const node of detail?.nodes ?? []) {
      if (node.status === "archived") continue;
      for (const att of node.attachments ?? []) {
        if (att.type === "code_ref" || att.type === "repo" || att.type === "url") {
          items.push({
            nodeId: node.id,
            nodeTitle: node.title,
            type: att.type,
            title: att.title,
            uri: att.uri,
          });
        }
      }
    }
    return items;
  }, [detail]);

  const handleFetchArxiv = async () => {
    if (!arxivId.trim()) return;
    setFetchingArxiv(true);
    const ok = await ingestArxiv(arxivId);
    setFetchingArxiv(false);
    if (ok) setArxivId("");
  };

  return (
    <div className="flex-1 overflow-y-auto divide-y divide-border-subtle">
      {/* 1. Workspace Artifacts */}
      <section className="space-y-2.5 p-3">
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-medium text-ink-muted">
            {locale === "zh" ? "产物文件" : "Artifacts"}
          </span>
          <label className="inline-flex h-7 cursor-pointer items-center gap-1 rounded-sm border border-border-default bg-surface px-2.5 text-xs font-medium text-ink-primary transition-colors hover:bg-surface-subtle">
            <Upload size={13} aria-hidden="true" />
            <span>{locale === "zh" ? "上传" : "Upload"}</span>
            <input
              type="file"
              accept="image/*,.svg,.html,.htm,.md,.txt,.pdf,.json,.yaml,.yml,.csv,.py,.ts,.tsx,.js"
              className="hidden"
              onChange={async (e) => {
                const file = e.target.files?.[0];
                if (file) {
                  await uploadWorkspaceArtifact(file);
                  e.target.value = "";
                }
              }}
            />
          </label>
        </div>

        {artifacts.length > 0 && (
          <div className="space-y-1.5">
            {artifacts.map((art) => (
              <div
                key={art.uri}
                className="group flex items-center gap-2 rounded-sm border border-border-subtle bg-surface-subtle p-1.5 transition-colors hover:border-border-default"
              >
                {art.type === "image" && client ? (
                  <div className="h-8 w-11 shrink-0 overflow-hidden rounded-[4px] border border-border-subtle bg-surface">
                    <img
                      src={client.artifactRawUrl(art.uri)}
                      alt={art.name}
                      loading="lazy"
                      className="h-full w-full object-cover"
                    />
                  </div>
                ) : (
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[4px] border border-border-subtle bg-surface text-ink-muted">
                    {art.type === "html" ? (
                      <Globe size={13} className="text-accent-link" aria-hidden="true" />
                    ) : art.type === "code_ref" ? (
                      <Code2 size={13} className="text-module-ink" aria-hidden="true" />
                    ) : art.type === "image" ? (
                      <ImageIcon size={13} aria-hidden="true" />
                    ) : (
                      <FileText size={13} aria-hidden="true" />
                    )}
                  </div>
                )}

                <div className="min-w-0 flex-1">
                  <div className="truncate font-mono text-xs font-medium text-ink-primary">
                    {art.name}
                  </div>
                </div>

                <button
                  type="button"
                  title={
                    selectedNodeId
                      ? locale === "zh"
                        ? "挂载到当前选中节点"
                        : "Attach to selected node"
                      : locale === "zh"
                        ? "加入画布"
                        : "Add to canvas"
                  }
                  onClick={async () => {
                    if (selectedNodeId) {
                      const res = await attachNodeArtifact(selectedNodeId, {
                        type: art.type,
                        title: art.name,
                        uri: art.uri,
                        mime_type: art.mime_type,
                      });
                      if (res) pushToast(art.name, "success");
                    } else {
                      const created = await upsertNode({
                        kind: "artifact",
                        progress: "verified",
                        title: art.name,
                        content: "",
                        attachments: [
                          {
                            id: `att_${Date.now().toString(36)}`,
                            type: art.type,
                            title: art.name,
                            uri: art.uri,
                            mime_type: art.mime_type,
                          },
                        ],
                      });
                      if (created) pushToast(art.name, "success");
                    }
                  }}
                  className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-sm text-ink-muted hover:bg-surface hover:text-ink-primary cursor-pointer"
                >
                  <Plus size={12} aria-hidden="true" />
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* 2. Mounted Code & Repos */}
      {canvasMountedCodeAndRepos.length > 0 && (
        <section className="space-y-2 p-3">
          <div className="text-xs font-medium text-ink-muted">
            {locale === "zh" ? "源码与开源参照" : "Code & Repos"}
          </div>
          <ul className="m-0 flex list-none flex-col gap-1 p-0" role="list">
            {canvasMountedCodeAndRepos.map((item, idx) => (
              <li key={`${item.nodeId}-${idx}`}>
                <button
                  type="button"
                  onClick={() => {
                    setSelectedNodeId(item.nodeId);
                    setRightPanelMode("auto");
                    setRightSidebarOpen(true);
                  }}
                  className="flex w-full items-center gap-2 rounded-sm px-2 py-1.5 text-left transition-colors hover:bg-surface-subtle cursor-pointer"
                >
                  {item.type === "code_ref" ? (
                    <Code2 size={14} className="shrink-0 text-module-ink" aria-hidden="true" />
                  ) : (
                    <GitBranch size={14} className="shrink-0 text-ink-muted" aria-hidden="true" />
                  )}
                  <span className="min-w-0 flex-1 truncate font-mono text-xs text-ink-primary">
                    {item.title}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* 3. Docs, Papers & Provenance */}
      <section className="space-y-2.5 p-3">
        <div className="text-xs font-medium text-ink-muted">
          {locale === "zh" ? "文档与语料" : "Docs & Corpus"}
        </div>

        <div className="flex items-center gap-1">
          <label htmlFor="corpus-search-input" className="sr-only">
            {t.corpusSearchPlaceholder}
          </label>
          <Input
            id="corpus-search-input"
            value={corpusQuery}
            onChange={(e) => setCorpusQuery(e.target.value)}
            placeholder={locale === "zh" ? "检索文档..." : "Search docs..."}
            className="h-7 text-xs"
            onKeyDown={(e) => {
              if (e.key === "Enter") void searchCorpus(corpusQuery);
            }}
          />
          <Button
            variant="secondary"
            size="sm"
            disabled={searchingCorpus || !corpusQuery.trim()}
            onClick={() => void searchCorpus(corpusQuery)}
            aria-label={t.searchBtn}
            className="px-2"
          >
            <Search size={12} aria-hidden="true" />
          </Button>
        </div>

        <details className="mc-disclosure rounded-sm border border-border-subtle bg-surface-subtle">
          <summary className="flex items-center gap-1.5 px-2.5 py-2 text-xs font-medium text-ink-secondary hover:text-ink-primary">
            <ChevronRight size={13} className="mc-chevron shrink-0 text-ink-muted" aria-hidden="true" />
            <span>{locale === "zh" ? "导入 PDF / MD / arXiv" : "Import PDF / MD / arXiv"}</span>
          </summary>
          <div className="space-y-2 border-t border-border-subtle bg-surface p-2.5">
            <label className="flex h-8 w-full cursor-pointer items-center justify-center gap-1.5 rounded-sm border border-dashed border-border-default bg-surface-subtle text-xs font-medium text-ink-secondary hover:border-border-strong hover:text-ink-primary">
              <Upload size={13} aria-hidden="true" />
              <span>{locale === "zh" ? "选择本地文档" : "Upload file"}</span>
              <input
                type="file"
                accept=".pdf,.md,.txt"
                className="hidden"
                onChange={async (e) => {
                  const file = e.target.files?.[0];
                  if (file) {
                    await uploadDocument(file);
                    e.target.value = "";
                  }
                }}
              />
            </label>
            <div className="flex items-center gap-1">
              <Input
                value={arxivId}
                onChange={(e) => setArxivId(e.target.value)}
                placeholder="arXiv ID"
                className="h-7 text-xs"
              />
              <Button
                variant="primary"
                size="sm"
                disabled={fetchingArxiv || !arxivId.trim()}
                onClick={() => void handleFetchArxiv()}
                className="px-2"
              >
                <Download size={12} aria-hidden="true" />
              </Button>
            </div>
          </div>
        </details>

        {resolvedSource && (
          <div className="space-y-1.5 rounded-sm border border-border-subtle bg-surface-subtle p-2">
            <div className="flex items-center justify-between gap-1">
              <span className="truncate text-xs font-semibold text-ink-primary">
                {resolvedSource.document.title}
              </span>
              <Badge tone="evidence" className="font-mono">
                {resolvedSource.target_chunk.chunk_id}
              </Badge>
            </div>
            {client && (resolvedSource.document.source_type === "pdf" || resolvedSource.document.source_type === "arxiv") && (
              <SegmentedControl
                ariaLabel={locale === "zh" ? "出处视图" : "Provenance view"}
                size="xs"
                fullWidth
                value={provenanceView}
                onChange={setProvenanceView}
                options={[
                  { value: "text", label: locale === "zh" ? "文本段落" : "Text" },
                  {
                    value: "pdf",
                    label: locale === "zh"
                      ? `PDF 第 ${resolvedSource.target_chunk.page_no} 页`
                      : `PDF p.${resolvedSource.target_chunk.page_no}`,
                  },
                ]}
              />
            )}
            {provenanceView === "pdf" &&
            client &&
            (resolvedSource.document.source_type === "pdf" || resolvedSource.document.source_type === "arxiv") ? (
              <PdfProvenanceViewer
                client={client}
                docId={resolvedSource.document.id}
                initialPage={resolvedSource.target_chunk.page_no}
                highlightText={resolvedSource.target_chunk.text}
                locale={locale}
              />
            ) : (
              resolvedSource.context_chunks.map((ch) => {
                const isTarget = ch.chunk_id === resolvedSource.target_chunk.chunk_id;
                return (
                  <div
                    key={ch.chunk_id}
                    className={cn(
                      "rounded-sm p-2 text-xs leading-relaxed",
                      isTarget
                        ? "border-l-2 border-l-evidence-accent bg-evidence-bg text-[#0c4a6e]"
                        : "bg-surface text-ink-secondary"
                    )}
                  >
                    {ch.text}
                  </div>
                );
              })
            )}
          </div>
        )}

        {corpusHits.length > 0 && (
          <div className="space-y-1.5">
            {corpusHits.map((hit) => (
              <div
                key={hit.source_ref}
                className="space-y-1 rounded-sm border border-border-subtle bg-surface-subtle p-2"
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="truncate text-xs font-medium text-ink-primary">
                    {hit.document.title}
                  </span>
                  <button
                    type="button"
                    onClick={async () => {
                      const created = await upsertNode({
                        kind: "evidence",
                        title: `${hit.document.title.slice(0, 36)}`,
                        content: hit.chunk.text.slice(0, 320),
                        source_ref: hit.source_ref,
                      });
                      if (created) pushToast(hit.document.title, "success");
                    }}
                    className="shrink-0 text-xs font-medium text-accent-link hover:underline cursor-pointer"
                  >
                    + {locale === "zh" ? "引用" : "Cite"}
                  </button>
                </div>
                <p className="m-0 line-clamp-2 text-xs leading-snug text-ink-secondary">
                  {hit.chunk.text}
                </p>
              </div>
            ))}
          </div>
        )}

        {documents.length > 0 && (
          <div className="space-y-1.5">
            <ul className="m-0 flex list-none flex-col gap-1 p-0" role="list">
              {documents.map((d) => {
                const isPdf = d.source_type === "pdf" || d.source_type === "arxiv";
                const activePreview = previewPdfDocId === d.id;
                return (
                  <li key={d.id} className="flex items-center justify-between gap-1.5 py-0.5 text-xs text-ink-secondary">
                    <span className="flex min-w-0 items-center gap-1.5">
                      <BookText size={13} className="shrink-0 text-ink-faint" aria-hidden="true" />
                      <span className="truncate">{d.title}</span>
                    </span>
                    {isPdf && client && (
                      <button
                        type="button"
                        onClick={() => setPreviewPdfDocId(activePreview ? null : d.id)}
                        className="shrink-0 text-[11px] font-medium text-accent-link hover:underline cursor-pointer"
                      >
                        {activePreview ? (locale === "zh" ? "收起" : "Hide") : "PDF"}
                      </button>
                    )}
                  </li>
                );
              })}
            </ul>
            {previewPdfDocId && client && (
              <PdfProvenanceViewer
                client={client}
                docId={previewPdfDocId}
                initialPage={1}
                locale={locale}
              />
            )}
          </div>
        )}
      </section>
    </div>
  );
}
