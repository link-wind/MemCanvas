import { ChevronLeft, ChevronRight, ZoomIn, ZoomOut } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import type { MemCanvasApiClient } from "../../api/client";
import { Badge, Button, IconButton } from "../../components/ui";

interface PdfProvenanceViewerProps {
  client: MemCanvasApiClient;
  docId: string;
  initialPage?: number;
  highlightText?: string;
  locale: "zh" | "en";
}

interface PdfPageLike {
  getViewport: (params: { scale: number }) => { width: number; height: number };
  render: (params: {
    canvasContext: CanvasRenderingContext2D;
    viewport: { width: number; height: number };
    canvas?: HTMLCanvasElement;
  }) => { promise: Promise<void>; cancel?: () => void };
  getTextContent?: () => Promise<{ items: Array<{ str?: string }> }>;
}

interface PdfDocLike {
  numPages: number;
  getPage: (pageNo: number) => Promise<PdfPageLike>;
  destroy?: () => Promise<void> | void;
}

function extractHighlightTerms(text: string): string[] {
  const words = text
    .toLowerCase()
    .split(/[^a-z0-9\u4e00-\u9fff]+/i)
    .filter((w) => w.length >= 3);
  return [...new Set(words)].slice(0, 8);
}

export function PdfProvenanceViewer({
  client,
  docId,
  initialPage = 1,
  highlightText = "",
  locale,
}: PdfProvenanceViewerProps) {
  const zh = locale === "zh";
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const pdfDocRef = useRef<PdfDocLike | null>(null);
  const [pageCount, setPageCount] = useState(0);
  const [pageNo, setPageNo] = useState(Math.max(1, initialPage));
  const [scale, setScale] = useState(1.1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [matchedTermCount, setMatchedTermCount] = useState<number | null>(null);
  const [docReadySeq, setDocReadySeq] = useState(0);

  const terms = useMemo(() => extractHighlightTerms(highlightText), [highlightText]);

  useEffect(() => {
    setPageNo(Math.max(1, initialPage));
  }, [initialPage, docId]);

  useEffect(() => {
    let active = true;
    let loadingTask: { promise: Promise<PdfDocLike>; destroy?: () => Promise<void> | void } | null = null;
    setLoading(true);
    setError("");
    setMatchedTermCount(null);

    void (async () => {
      try {
        const [buffer, pdfjs] = await Promise.all([
          client.fetchCorpusDocumentBytes(docId),
          import("pdfjs-dist"),
        ]);
        if (!active) return;
        if (pdfjs.GlobalWorkerOptions && !pdfjs.GlobalWorkerOptions.workerSrc) {
          pdfjs.GlobalWorkerOptions.workerSrc = new URL(
            "pdfjs-dist/build/pdf.worker.min.mjs",
            import.meta.url
          ).toString();
        }
        loadingTask = pdfjs.getDocument({ data: new Uint8Array(buffer) }) as unknown as {
          promise: Promise<PdfDocLike>;
          destroy?: () => Promise<void> | void;
        };
        const pdfDoc = await loadingTask.promise;
        if (!active) {
          await pdfDoc.destroy?.();
          return;
        }
        pdfDocRef.current = pdfDoc;
        setPageCount(pdfDoc.numPages);
        setPageNo((prev) => Math.min(Math.max(1, prev), Math.max(1, pdfDoc.numPages)));
        setDocReadySeq((s) => s + 1);
      } catch (err) {
        if (!active) return;
        setError(err instanceof Error ? err.message : String(err));
      } finally {
        if (active) setLoading(false);
      }
    })();

    return () => {
      active = false;
      void loadingTask?.destroy?.();
      void pdfDocRef.current?.destroy?.();
      pdfDocRef.current = null;
    };
  }, [client, docId]);

  useEffect(() => {
    const pdfDoc = pdfDocRef.current;
    const canvas = canvasRef.current;
    if (!pdfDoc || !canvas || pageCount === 0) return;

    let cancelled = false;
    let renderTask: { promise: Promise<void>; cancel?: () => void } | null = null;

    void (async () => {
      try {
        const clamped = Math.min(Math.max(1, pageNo), pdfDoc.numPages);
        const page = await pdfDoc.getPage(clamped);
        if (cancelled) return;
        const dpr = typeof window !== "undefined" ? Math.min(window.devicePixelRatio || 1, 2) : 1;
        const viewport = page.getViewport({ scale });
        const renderViewport = page.getViewport({ scale: scale * dpr });
        canvas.width = Math.ceil(renderViewport.width);
        canvas.height = Math.ceil(renderViewport.height);
        canvas.style.width = `${Math.ceil(viewport.width)}px`;
        canvas.style.height = `${Math.ceil(viewport.height)}px`;

        const ctx = canvas.getContext("2d");
        if (ctx) {
          renderTask = page.render({ canvasContext: ctx, viewport: renderViewport, canvas });
          await renderTask.promise;
        }
        if (cancelled) return;

        if (terms.length > 0 && page.getTextContent) {
          const textContent = await page.getTextContent();
          if (cancelled) return;
          const joined = textContent.items.map((item) => item.str ?? "").join(" ").toLowerCase();
          const hits = terms.filter((term) => joined.includes(term)).length;
          setMatchedTermCount(hits);
        } else {
          setMatchedTermCount(null);
        }
      } catch (err) {
        if (!cancelled && !(err instanceof Error && err.name === "RenderingCancelledException")) {
          setError(err instanceof Error ? err.message : String(err));
        }
      }
    })();

    return () => {
      cancelled = true;
      renderTask?.cancel?.();
    };
  }, [docReadySeq, pageCount, pageNo, scale, terms]);

  return (
    <div className="space-y-2 rounded-sm border border-border-subtle bg-surface p-2">
      <div className="flex flex-wrap items-center justify-between gap-1.5 text-xs text-ink-secondary">
        <div className="flex items-center gap-1">
          <IconButton
            size="sm"
            aria-label={zh ? "上一页" : "Previous page"}
            disabled={loading || pageNo <= 1}
            onClick={() => setPageNo((p) => Math.max(1, p - 1))}
          >
            <ChevronLeft size={13} aria-hidden="true" />
          </IconButton>
          <span className="font-mono text-[11px]">
            {pageCount > 0 ? `${pageNo} / ${pageCount}` : `p.${pageNo}`}
          </span>
          <IconButton
            size="sm"
            aria-label={zh ? "下一页" : "Next page"}
            disabled={loading || pageCount === 0 || pageNo >= pageCount}
            onClick={() => setPageNo((p) => Math.min(pageCount, p + 1))}
          >
            <ChevronRight size={13} aria-hidden="true" />
          </IconButton>
        </div>

        <div className="flex items-center gap-1">
          {matchedTermCount !== null && matchedTermCount > 0 && (
            <Badge tone="evidence">
              {zh ? `命中 ${matchedTermCount} 词` : `${matchedTermCount} matched`}
            </Badge>
          )}
          <IconButton
            size="sm"
            aria-label={zh ? "缩小" : "Zoom out"}
            disabled={scale <= 0.75}
            onClick={() => setScale((s) => Math.max(0.75, Number((s - 0.2).toFixed(2))))}
          >
            <ZoomOut size={13} aria-hidden="true" />
          </IconButton>
          <Button
            size="sm"
            variant="ghost"
            className="h-6 min-h-6 px-1.5 font-mono text-[11px]"
            onClick={() => setScale(1.1)}
          >
            {Math.round(scale * 100)}%
          </Button>
          <IconButton
            size="sm"
            aria-label={zh ? "放大" : "Zoom in"}
            disabled={scale >= 2.1}
            onClick={() => setScale((s) => Math.min(2.1, Number((s + 0.2).toFixed(2))))}
          >
            <ZoomIn size={13} aria-hidden="true" />
          </IconButton>
        </div>
      </div>

      {highlightText.trim() && (
        <div className="rounded-sm border-l-2 border-l-evidence-accent bg-evidence-bg px-2 py-1 text-[11px] leading-snug text-[#0c4a6e]">
          <span className="line-clamp-2">{highlightText.trim()}</span>
        </div>
      )}

      {loading && (
        <p role="status" className="m-0 py-6 text-center text-xs text-ink-muted">
          {zh ? "正在渲染 PDF 页面…" : "Rendering PDF page…"}
        </p>
      )}
      {error && (
        <p role="alert" className="m-0 break-words rounded-sm bg-danger-bg p-2 text-xs text-danger-ink">
          {error}
        </p>
      )}
      <div className="max-h-96 overflow-auto rounded-sm border border-border-subtle bg-surface-subtle p-1">
        <canvas ref={canvasRef} aria-label={zh ? "PDF 原页预览" : "PDF page preview"} className="mx-auto block" />
      </div>
    </div>
  );
}
