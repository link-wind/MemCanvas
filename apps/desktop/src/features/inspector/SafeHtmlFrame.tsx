import { useEffect, useState } from "react";

import type { MemCanvasApiClient } from "../../api/client";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

const STRICT_PREVIEW_CSP =
  "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; font-src data:; connect-src 'none'";

/** Inject a strict Content-Security-Policy meta tag so sandboxed HTML prototypes cannot make network calls. */
export function injectStrictPreviewCsp(html: string): string {
  const metaTag = `<meta http-equiv="Content-Security-Policy" content="${STRICT_PREVIEW_CSP}">`;
  if (/<head[\s>]/i.test(html)) {
    return html.replace(/<head([^>]*)>/i, `<head$1>${metaTag}`);
  }
  return `<!doctype html><html><head>${metaTag}</head><body>${html}</body></html>`;
}

interface SafeHtmlFrameProps {
  client: MemCanvasApiClient;
  uri: string;
  title: string;
  className?: string;
}

/**
 * Fetches an HTML artifact via Authorization header (never putting bearer tokens in iframe URLs)
 * and renders it inside a network-isolated sandboxed srcDoc iframe.
 */
export function SafeHtmlFrame({ client, uri, title, className }: SafeHtmlFrameProps) {
  const locale = useWorkspaceStore((s) => s.locale);
  const [srcDoc, setSrcDoc] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setSrcDoc(null);
    setError(null);
    client
      .fetchArtifactText(uri)
      .then((html) => {
        if (!cancelled) {
          setSrcDoc(injectStrictPreviewCsp(html));
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : String(err));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [client, uri]);

  if (error) {
    return (
      <div
        role="alert"
        className="flex h-32 items-center justify-center rounded-sm border border-danger-border bg-danger-bg px-3 text-xs text-danger-ink"
      >
        {error}
      </div>
    );
  }

  if (srcDoc === null) {
    return (
      <div
        role="status"
        className="flex h-32 items-center justify-center rounded-sm border border-border-subtle bg-surface-subtle text-xs text-ink-muted"
      >
        {locale === "zh" ? "正在加载预览…" : "Loading preview…"}
      </div>
    );
  }

  return (
    <iframe
      srcDoc={srcDoc}
      title={title}
      sandbox="allow-scripts"
      className={className}
    />
  );
}
