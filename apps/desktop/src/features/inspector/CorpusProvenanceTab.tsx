import { BookText, Download, Plus, Search, Upload } from "lucide-react";
import { useState } from "react";

import { Badge, Button, cn, Input } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

export function CorpusProvenanceTab() {
  const locale = useWorkspaceStore((s) => s.locale);
  const documents = useWorkspaceStore((s) => s.documents);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const upsertNode = useCanvasStore((s) => s.upsertNode);

  const resolvedSource = useInspectorStore((s) => s.resolvedSource);
  const corpusQuery = useInspectorStore((s) => s.corpusQuery);
  const corpusHits = useInspectorStore((s) => s.corpusHits);
  const searchingCorpus = useInspectorStore((s) => s.searchingCorpus);
  const setCorpusQuery = useInspectorStore((s) => s.setCorpusQuery);
  const searchCorpus = useInspectorStore((s) => s.searchCorpus);
  const uploadDocument = useInspectorStore((s) => s.uploadDocument);
  const ingestArxiv = useInspectorStore((s) => s.ingestArxiv);

  const t = TRANSLATIONS[locale];
  const [importOpen, setImportOpen] = useState(false);
  const [arxivId, setArxivId] = useState("");
  const [fetchingArxiv, setFetchingArxiv] = useState(false);

  const handleFetchArxiv = async () => {
    if (!arxivId.trim()) return;
    setFetchingArxiv(true);
    const ok = await ingestArxiv(arxivId);
    setFetchingArxiv(false);
    if (ok) {
      setArxivId("");
      setImportOpen(false);
    }
  };

  return (
    <div className="flex-1 overflow-y-auto divide-y divide-border-subtle">
      {/* Top Search & Collapsible Import Toggle */}
      <section className="space-y-2.5 px-4 py-3">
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
          <Button
            variant={importOpen ? "primary" : "secondary"}
            size="md"
            onClick={() => setImportOpen((v) => !v)}
          >
            <Plus size={14} aria-hidden="true" />
            <span>{t.corpusImportTitle}</span>
          </Button>
        </div>

        {/* Collapsible Import Drawer */}
        {importOpen && (
          <div className="space-y-2 rounded-sm border border-border-subtle bg-surface-subtle p-2.5">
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
            <label className="flex h-7 w-full cursor-pointer items-center justify-center gap-1.5 rounded-sm border border-dashed border-border-default bg-surface text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink-primary">
              <Upload size={13} aria-hidden="true" />
              <span>{t.uploadPdfBtn}</span>
              <input
                type="file"
                accept=".pdf,.md,.txt"
                className="hidden"
                onChange={async (e) => {
                  const file = e.target.files?.[0];
                  if (file) {
                    const ok = await uploadDocument(file);
                    if (ok) setImportOpen(false);
                    e.target.value = "";
                  }
                }}
              />
            </label>
          </div>
        )}
      </section>

      {/* Active Provenance Reader */}
      <section className="space-y-2.5 px-4 py-3.5">
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-medium text-ink-muted">{t.provenanceTitle}</span>
          {resolvedSource && (
            <Badge tone="evidence" className="font-mono">
              {resolvedSource.target_chunk.doc_id}#{resolvedSource.target_chunk.chunk_id}
            </Badge>
          )}
        </div>

        {resolvedSource ? (
          <div className="space-y-2.5">
            <div>
              <div className="text-xs font-semibold text-ink-primary leading-snug">
                {resolvedSource.document.title}
              </div>
              <div className="mt-0.5 text-[11px] text-ink-muted">
                {resolvedSource.document.id}
                {resolvedSource.document.authors.length > 0
                  ? ` · ${resolvedSource.document.authors.slice(0, 3).join(", ")}`
                  : ""}
              </div>
            </div>

            <div className="space-y-2">
              {resolvedSource.context_chunks.map((ch) => {
                const isTarget = ch.chunk_id === resolvedSource.target_chunk.chunk_id;
                return (
                  <div
                    key={ch.chunk_id}
                    className={cn(
                      "rounded-sm p-2.5 text-xs leading-relaxed",
                      isTarget
                        ? "border-l-[2.5px] border-l-evidence-accent bg-evidence-bg text-[#0c4a6e]"
                        : "bg-surface-subtle text-ink-secondary"
                    )}
                  >
                    <div className="mb-1 flex items-center justify-between gap-2 text-[11px] text-ink-muted">
                      <code className="font-mono">
                        {ch.doc_id}#{ch.chunk_id}
                      </code>
                      <span>
                        p.{ch.page_no} · {ch.section}
                      </span>
                    </div>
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
        ) : (
          <p className="m-0 text-xs leading-relaxed text-ink-muted">{t.provenanceHint}</p>
        )}
      </section>

      {/* Search Hits */}
      {corpusHits.length > 0 && (
        <section className="space-y-2.5 px-4 py-3.5">
          <div className="text-xs font-medium text-ink-muted">
            {t.searchBtn} ({corpusHits.length})
          </div>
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
        </section>
      )}

      {/* Indexed Papers List */}
      <section className="space-y-2 px-4 py-3.5">
        <div className="text-xs font-medium text-ink-muted">
          {t.ingestedDocs(documents.length)}
        </div>
        {documents.length === 0 ? (
          <p className="m-0 text-xs text-ink-faint">—</p>
        ) : (
          <ul className="m-0 flex list-none flex-col gap-1.5 p-0" role="list">
            {documents.map((d) => (
              <li
                key={d.id}
                className="flex items-start gap-2 rounded-sm py-1 text-xs"
              >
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
