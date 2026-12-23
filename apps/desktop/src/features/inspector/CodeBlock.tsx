import { Check, Copy, WrapText } from "lucide-react";
import { memo, useEffect, useState, type ReactNode } from "react";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { loadHighlight, type Highlight, type Token } from "./codeHighlight";

const CodeLine = memo(function CodeLine({ tokens }: { tokens: Token[] }) {
  return <>{tokens.map((token, i) =>
    <span key={i} style={{ color: token.color }}>{token.content}</span>)}</>;
});

function Syntax({ lang, raw }: { lang: string; raw: string }) {
  const [highlight, setHighlight] = useState<Highlight>();
  useEffect(() => {
    let active = true;
    void loadHighlight(lang).then(fn => {
      if (active && fn) setHighlight(() => fn);
    }).catch(() => { /* Keep the plain source when a local chunk is unavailable. */ });
    return () => { active = false; };
  }, [lang]);
  if (!highlight) return raw;
  try {
    return highlight(raw).map((tokens, i) =>
      <span key={i} className="mc-code-line">{i > 0 && "\n"}<CodeLine tokens={tokens} /></span>);
  } catch {
    return raw;
  }
}

export function CodeBlock({ children, className }: { children: ReactNode; className?: string }) {
  const zh = useWorkspaceStore(s => s.locale === "zh");
  const [copied, setCopied] = useState(false);
  const [wrap, setWrap] = useState(false);
  const [hidden, setHidden] = useState(false);
  const raw = String(children ?? "").replace(/\n$/, "");
  const lang = className?.replace(/^language-/, "").toLowerCase() ?? "";
  const mermaid = lang === "mermaid";
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 1500);
    return () => clearTimeout(timer);
  }, [copied]);
  async function copy() {
    try {
      await navigator.clipboard.writeText(raw);
      setCopied(true);
    } catch { /* The source is still selectable in restricted contexts. */ }
  }

  return <div className="mc-code-block my-2.5 min-w-0 overflow-hidden rounded-md border border-border-subtle bg-surface">
    <div className="flex flex-wrap items-center gap-2 border-b border-border-subtle bg-surface-subtle px-2.5 py-1 text-xs text-ink-muted">
      <span className="mr-auto truncate font-mono">{lang || "code"}</span>
      {mermaid && <button type="button" aria-expanded={!hidden} onClick={() => setHidden(!hidden)}>
        {zh ? "图表源码" : "Diagram source"}
      </button>}
      <button type="button" className="inline-flex items-center gap-1 rounded px-1 py-0.5 aria-pressed:bg-surface-active"
        aria-pressed={wrap} onClick={() => setWrap(!wrap)}>
        <WrapText size={13} aria-hidden />{zh ? "折行" : "Wrap"}
      </button>
      <button type="button" onClick={() => void copy()} className="inline-flex items-center gap-1 px-1 py-0.5">
        {copied ? <Check size={12} aria-hidden /> : <Copy size={12} aria-hidden />}
        {copied ? zh ? "已复制" : "Copied" : zh ? "复制" : "Copy"}
      </button>
    </div>
    <pre hidden={mermaid && hidden} className="m-0 max-h-72 overflow-auto p-3 font-mono text-[12.5px] leading-[19px] text-ink-primary"
      style={{ whiteSpace: wrap ? "pre-wrap" : "pre", overflowWrap: "anywhere" }}>
      <code><Syntax key={lang} raw={raw} lang={lang} /></code>
    </pre>
  </div>;
}
