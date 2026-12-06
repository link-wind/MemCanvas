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

import { Badge, Button, cn, Input } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

export function CorpusProvenanceTab() {
  const locale = useWorkspaceStore((s) => s.locale);
  const client = useWorkspaceStore((s) => s.client);
  const documents = useWorkspaceStore((s) => s.documents);
  const artifacts = useWorkspaceStore((s) => s.artifacts);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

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
  const setActiveTab = useInspectorStore((s) => s.setActiveTab);
  const searchCorpus = useInspectorStore((s) => s.searchCorpus);
  const uploadDocument = useInspectorStore((s) => s.uploadDocument);
  const uploadWorkspaceArtifact = useInspectorStore((s) => s.uploadWorkspaceArtifact);
  const ingestArxiv = useInspectorStore((s) => s.ingestArxiv);

  const t = TRANSLATIONS[locale];
  const [arxivId, setArxivId] = useState("");
  const [fetchingArxiv, setFetchingArxiv] = useState(false);

  const canvasMountedCodeAndRepos = useMemo(() => {
    const items: Array<{
      nodeId: string;
      nodeTitle: string;
      type: string;
      title: string;
      uri: string;
    }> = [];
    for (const node of detail?.nodes ?? []) {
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
    if (ok) {
      setArxivId("");
    }
  };

  return (
    <div className="flex-1 overflow-y-auto divide-y divide-border-subtle">
      {/* 1. Workspace Hosted Artifacts (UI images, HTML prototypes, scripts, docs) */}
      <section className="space-y-2.5 px-4 py-3.5">
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-semibold text-ink-primary">
            {locale === "zh"
              ? `工作区产物 (${artifacts.length})`
              : `Workspace Artifacts (${artifacts.length})`}
          </span>
          <label className="inline-flex h-6 cursor-pointer items-center gap-1 rounded-sm border border-border-default bg-surface px-2 text-[11px] font-medium text-ink-primary transition-colors hover:bg-surface-subtle">
            <Upload size={11} aria-hidden="true" />
            <span>{locale === "zh" ? "上传产物" : "Upload"}</span>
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

        {artifacts.length === 0 ? (
          <p className="m-0 text-xs text-ink-faint">
            {locale === "zh"
              ? "上传 UI 原型图、HTML 交互页、实验图表或让 Agent 自动产出后将显示在此。"
              : "Upload UI mockups, HTML prototypes, experiment plots, or let the Agent generate them."}
          </p>
        ) : (
          <div className="space-y-2">
            {artifacts.map((art) => (
              <div
                key={art.uri}
                className="flex items-center gap-2.5 rounded-sm border border-border-subtle bg-surface-subtle p-2"
              >
                {art.type === "image" && client ? (
                  <div className="h-10 w-14 shrink-0 overflow-hidden rounded-sm border border-border-subtle bg-surface">
                    <img
                      src={client.artifactRawUrl(art.uri)}
                      alt={art.name}
                      loading="lazy"
                      className="h-full w-full object-cover"
                    />
                  </div>
                ) : (
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-sm border border-border-subtle bg-surface text-ink-muted">
                    {art.type === "html" ? (
                      <Globe size={15} className="text-accent-link" aria-hidden="true" />
                    ) : art.type === "code_ref" ? (
                      <Code2 size={15} className="text-module-ink" aria-hidden="true" />
                    ) : art.type === "image" ? (
                      <ImageIcon size={15} aria-hidden="true" />
                    ) : (
                      <FileText size={15} aria-hidden="true" />
                    )}
                  </div>
                )}

                <div className="min-w-0 flex-1">
                  <div className="truncate font-mono text-xs font-medium text-ink-primary">
                    {art.name}
                  </div>
                  <div className="mc-tabular text-[11px] text-ink-muted">
                    {art.type} · {(art.size_bytes / 1024).toFixed(1)} KB
                  </div>
                </div>

                <div className="flex shrink-0 flex-col gap-1">
                  <button
                    type="button"
                    onClick={async () => {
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
                      if (created) {
                        pushToast(
                          locale === "zh"
                            ? `已建产物节点 ${created.id}`
                            : `Created artifact node ${created.id}`,
                          "success"
                        );
                      }
                    }}
                    className="inline-flex items-center gap-0.5 rounded-sm border border-border-subtle bg-surface px-1.5 py-0.5 text-[10px] font-medium text-ink-secondary hover:border-border-strong hover:text-ink-primary cursor-pointer"
                  >
                    <Plus size={10} aria-hidden="true" />
                    <span>{locale === "zh" ? "建节点" : "Node"}</span>
                  </button>
                  {selectedNodeId && (
                    <button
                      type="button"
                      onClick={async () => {
                        const res = await attachNodeArtifact(selectedNodeId, {
                          type: art.type,
                          title: art.name,
                          uri: art.uri,
                          mime_type: art.mime_type,
                        });
                        if (res) {
                          pushToast(
                            locale === "zh"
                              ? `已挂载到 ${selectedNodeId}`
                              : `Attached to ${selectedNodeId}`,
                            "success"
                          );
                        }
                      }}
                      className="rounded-sm bg-module-bg px-1.5 py-0.5 text-[10px] font-medium text-module-ink hover:opacity-90 cursor-pointer"
                    >
                      {locale === "zh" ? "挂选中节点" : "Attach"}
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* 2. Active Canvas Code Refs & Open-Source Repos Index */}
      <section className="space-y-2 px-4 py-3.5">
        <div className="text-xs font-medium text-ink-muted">
          {locale === "zh"
            ? `画布源码与开源参照 (${canvasMountedCodeAndRepos.length})`
            : `Canvas Code & Repos (${canvasMountedCodeAndRepos.length})`}
        </div>
        {canvasMountedCodeAndRepos.length === 0 ? (
          <p className="m-0 text-xs text-ink-faint">—</p>
        ) : (
          <ul className="m-0 flex list-none flex-col gap-1.5 p-0" role="list">
            {canvasMountedCodeAndRepos.map((item, idx) => (
              <li key={`${item.nodeId}-${idx}`}>
                <button
                  type="button"
                  onClick={() => {
                    setSelectedNodeId(item.nodeId);
                    setActiveTab("inspector");
                  }}
                  className="flex w-full items-start gap-2 rounded-sm px-2 py-1.5 -mx-2 text-left transition-colors hover:bg-surface-subtle cursor-pointer"
                >
                  {item.type === "code_ref" ? (
                    <Code2 size={13} className="mt-0.5 shrink-0 text-module-ink" aria-hidden="true" />
                  ) : (
                    <GitBranch size={13} className="mt-0.5 shrink-0 text-ink-muted" aria-hidden="true" />
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-mono text-xs font-medium text-ink-primary">
                      {item.title}
                    </div>
                    <div className="truncate text-[11px] text-ink-muted">{item.nodeTitle}</div>
                  </div>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* 3. Documents, Papers & Provenance Search */}
      <section className="space-y-2.5 px-4 py-3.5">
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-medium text-ink-muted">
            {locale === "zh"
              ? `文档与论文语料 (${documents.length})`
              : `Docs & Papers (${documents.length})`}
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          <label htmlFor="corpus-search-input" className="sr-only">
            {t.corpusSearchPlaceholder}
          </label>
          <Input
            id="corpus-search-input"
            value={corpusQuery}
            onChange={(e) => setCorpusQuery(e.target.value)}
            placeholder={t.corpusSearchPlaceholder}
            onKeyDown={(e) => {
              if (e.key === "Enter") void searchCorpus(corpusQuery);
            }}
          />
          <Button
            variant="secondary"
            size="md"
            disabled={searchingCorpus || !corpusQuery.trim()}
            onClick={() => void searchCorpus(corpusQuery)}
            aria-label={t.searchBtn}
          >
            <Search size={14} aria-hidden="true" />
          </Button>
        </div>

        {/* Collapsible Document / arXiv Import */}
        <details className="mc-disclosure rounded-sm border border-border-subtle bg-surface-subtle">
          <summary className="flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-medium text-ink-secondary hover:text-ink-primary">
            <ChevronRight size={13} className="mc-chevron shrink-0 text-ink-muted" aria-hidden="true" />
            <span>{locale === "zh" ? "导入 PDF / Markdown / arXiv 论文" : "Import PDF / MD / arXiv"}</span>
          </summary>
          <div className="space-y-2 border-t border-border-subtle bg-surface p-2.5">
            <label className="flex h-7 w-full cursor-pointer items-center justify-center gap-1.5 rounded-sm border border-dashed border-border-default bg-surface-subtle text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink-primary">
              <Upload size={13} aria-hidden="true" />
              <span>{t.uploadPdfBtn}</span>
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
            <div className="flex items-center gap-1.5">
              <label htmlFor="arxiv-id-input" className="sr-only">
                {t.arxivPlaceholder}
              </label>
              <Input
                id="arxiv-id-input"
                value={arxivId}
                onChange={(e) => setArxivId(e.target.value)}
                placeholder={t.arxivPlaceholder}
                className="h-7 bg-surface"
              />
              <Button
                variant="primary"
                size="sm"
                disabled={fetchingArxiv || !arxivId.trim()}
                onClick={() => void handleFetchArxiv()}
              >
                <Download size={13} aria-hidden="true" />
                {fetchingArxiv ? t.fetchingArxivBtn : t.fetchArxivBtn}
              </Button>
            </div>
          </div>
        </details>

        {/* Active Provenance Reader (shown when resolvedSource exists) */}
        {resolvedSource && (
          <div className="space-y-2 rounded-sm border border-border-subtle bg-surface-subtle p-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="truncate text-xs font-semibold text-ink-primary">
                {resolvedSource.document.title}
              </span>
              <Badge tone="evidence" className="font-mono">
                {resolvedSource.target_chunk.doc_id}#{resolvedSource.target_chunk.chunk_id}
              </Badge>
            </div>
            <div className="space-y-1.5">
              {resolvedSource.context_chunks.map((ch) => {
                const isTarget = ch.chunk_id === resolvedSource.target_chunk.chunk_id;
                return (
                  <div
                    key={ch.chunk_id}
                    className={cn(
                      "rounded-sm p-2 text-xs leading-relaxed",
                      isTarget
                        ? "border-l-[2.5px] border-l-evidence-accent bg-evidence-bg text-[#0c4a6e]"
                        : "bg-surface text-ink-secondary"
                    )}
                  >
                    <p className="m-0">{ch.text}</p>
                  </div>
                );
              })}
            </div>
            <button
              type="button"
              onClick={async () => {
                const chunk = resolvedSource.target_chunk;
                const ref = `${chunk.doc_id}#${chunk.chunk_id}`;
                const created = await upsertNode({
                  kind: "evidence",
                  title: `${resolvedSource.document.title.slice(0, 40)} (${chunk.section})`,
                  content: chunk.text.slice(0, 320),
                  source_ref: ref,
                });
                if (created) pushToast(`${t.citeToCanvasBtn}: ${ref}`, "success");
              }}
              className="text-xs font-medium text-accent-link hover:text-accent-link-hover cursor-pointer"
            >
              + {t.citeToCanvasBtn}
            </button>
          </div>
        )}

        {/* Search Hits */}
        {corpusHits.length > 0 && (
          <div className="space-y-2">
            {corpusHits.map((hit) => (
              <div
                key={hit.source_ref}
                className="space-y-1.5 rounded-sm border border-border-subtle bg-surface-subtle p-2.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <code className="truncate font-mono text-[11px] text-ink-primary">
                    {hit.source_ref}
                  </code>
                  <Button
                    variant="secondary"
                    size="sm"
                    className="h-6 min-h-6 px-2 text-[11px]"
                    onClick={async () => {
                      const created = await upsertNode({
                        kind: "evidence",
                        title: `${hit.document.title.slice(0, 42)} (${hit.chunk.section})`,
                        content: hit.chunk.text.slice(0, 320),
                        source_ref: hit.source_ref,
                      });
                      if (created) pushToast(`${t.citeToCanvasBtn}: ${hit.source_ref}`, "success");
                    }}
                  >
                    {t.citeToCanvasBtn}
                  </Button>
                </div>
                <p className="m-0 line-clamp-3 text-xs leading-relaxed text-ink-secondary">
                  {hit.chunk.text}
                </p>
              </div>
            ))}
          </div>
        )}

        {/* Indexed Docs List */}
        {documents.length > 0 && (
          <ul className="m-0 flex list-none flex-col gap-1.5 p-0" role="list">
            {documents.map((d) => (
              <li key={d.id} className="flex items-start gap-2 rounded-sm py-1 text-xs">
                <BookText size={14} className="mt-0.5 shrink-0 text-ink-faint" aria-hidden="true" />
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium text-ink-primary">{d.title}</div>
                  <div className="mc-tabular text-[11px] text-ink-muted">
                    {d.id} · {d.source_type} · {d.page_count}p
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
