import { Check, Copy, CornerDownRight } from "lucide-react";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { repoLinks } from "../chat/RepoLink";
import { memo, useEffect, useRef, useMemo, useState, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import type { NodeModel } from "../../api/types";
import { cn } from "../../components/ui";
import { isTauriRuntime, openExternalUrl } from "../../platform/bridge";

interface MarkdownViewProps {
  content: string;
  streaming?: boolean;
  nodes?: NodeModel[];
  onFocusNode?: (nodeId: string) => void;
  onHoverNode?: (nodeId: string | null) => void;
  className?: string;
}

/**
 * Convert `[node_id]` citations outside fenced/inline code into internal markdown links
 * `[Node Title](#mc-node:<node_id>)` so ReactMarkdown renders them as clickable jump chips.
 */
function linkifyNodeRefs(markdown: string, nodes: NodeModel[]): string {
  if (!markdown || nodes.length === 0) return markdown;
  const nodeMap = new Map(nodes.map((n) => [n.id, n]));
  // Split around fenced/inline code and LaTeX math spans so code & equations stay untouched.
  const segments = markdown.split(/(```[\s\S]*?```|`[^`\n]+`|\$\$[\s\S]*?\$\$|\$[^$\n]+\$)/g);
  return segments
    .map((seg, idx) => {
      if (idx % 2 === 1) return seg;
      return seg.replace(/\[([A-Za-z0-9_-]{2,48})\](?!\()/g, (match, id: string) => {
        const target = nodeMap.get(id);
        if (!target) return match;
        const safeLabel = target.title.replace(/[\[\]]/g, "");
        return `[${safeLabel}](#mc-node:${encodeURIComponent(id)})`;
      });
    })
    .join("");
}

function CodeBlock({ children, className }: { children: ReactNode; className?: string }) {
  const [copied, setCopied] = useState(false);
  const raw = String(children ?? "").replace(/\n$/, "");
  const lang = className?.replace(/^language-/, "") ?? "";

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(raw);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard unavailable in restricted context
    }
  };

  return (
    <div className="my-2.5 overflow-hidden rounded-md border border-border-subtle bg-surface">
      <div className="flex items-center justify-between border-b border-border-subtle bg-surface-subtle px-2.5 py-1 text-xs text-ink-muted">
        <span className="font-mono">{lang || "code"}</span>
        <button
          type="button"
          onClick={() => void handleCopy()}
          className="inline-flex items-center gap-1 rounded-sm px-1.5 py-0.5 text-xs text-ink-secondary transition-colors hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
        >
          {copied ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />}
          <span>{copied ? "已复制" : "复制"}</span>
        </button>
      </div>
      <pre className="m-0 max-h-72 overflow-x-auto p-3 font-mono text-[12.5px] leading-[19px] text-ink-primary">
        <code>{raw}</code>
      </pre>
    </div>
  );
}

const noNodes: NodeModel[] = [];

export function MarkdownView({ streaming, content, ...props }: MarkdownViewProps) {
  const [shown, setShown] = useState(content);
  const latest = useRef(content);
  const frame = useRef<number | null>(null);
  const lastPaint = useRef(-Infinity);
  const focus = useRef(props.onFocusNode);
  focus.current = props.onFocusNode;
  const onFocusNode = useMemo(() => (id: string) => focus.current?.(id), []);
  useEffect(() => {
    latest.current = content;
    if (!streaming || frame.current != null || shown === content) return;
    const tick = (now: number) => {
      if (now - lastPaint.current < 48) {
        frame.current = requestAnimationFrame(tick);
        return;
      }
      frame.current = null;
      lastPaint.current = now;
      setShown(latest.current);
    };
    frame.current = requestAnimationFrame(tick);
  }, [streaming, content, shown]);
  useEffect(() => () => {
    if (frame.current != null) cancelAnimationFrame(frame.current);
    frame.current = null;
  }, [streaming]);
  return <MarkdownBody {...props} onFocusNode={props.onFocusNode && onFocusNode} content={streaming && content.startsWith(shown) ? shown : content} />;
}

const MarkdownBody = memo(function MarkdownBody({
  content,
  nodes = noNodes,
  onFocusNode,
  onHoverNode,
  className,
}: MarkdownViewProps) {
  const bound = useWorkspaceStore(s => !!s.workspace?.repo_root);
  const links = bound ? repoLinks : (value: ReactNode) => value;
  const processed = useMemo(
    () => linkifyNodeRefs(content, nodes),
    [content, nodes]
  );
  const nodeById = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);

  return (
    <div className={cn("mc-markdown text-[14px] leading-[22px] text-ink-primary [overflow-wrap:anywhere]", className)}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          h1: ({ children }) => (
            <h1 className="mb-2 mt-4 text-[18px] leading-[26px] font-semibold tracking-tight text-ink-primary first:mt-0">
              {children}
            </h1>
          ),
          h2: ({ children }) => (
            <h2 className="mb-2 mt-3.5 border-b border-border-subtle pb-1 text-[16px] leading-[24px] font-semibold tracking-tight text-ink-primary first:mt-0">
              {children}
            </h2>
          ),
          h3: ({ children }) => (
            <h3 className="mb-1.5 mt-3 text-[14px] leading-[20px] font-semibold text-ink-primary first:mt-0">
              {children}
            </h3>
          ),
          p: ({ children }) => <p className="my-2 leading-[22px] [overflow-wrap:anywhere] first:mt-0 last:mb-0">{links(children)}</p>,
          ul: ({ children }) => (
            <ul className="my-2 list-disc space-y-1.5 pl-5 text-[14px] leading-[22px]">{children}</ul>
          ),
          ol: ({ children }) => (
            <ol className="my-2 list-decimal space-y-1.5 pl-5 text-[14px] leading-[22px]">
              {children}
            </ol>
          ),
          li: ({ children }) => <li className="text-ink-primary [overflow-wrap:anywhere]">{links(children)}</li>,
          blockquote: ({ children }) => (
            <blockquote className="my-2.5 border-l-2 border-accent-link/50 bg-surface-subtle py-1.5 pl-3 pr-2 text-[13.5px] leading-[21px] text-ink-secondary">
              {children}
            </blockquote>
          ),
          hr: () => <hr className="my-3 border-border-subtle" />,
          strong: ({ children }) => (
            <strong className="font-semibold text-ink-primary">{children}</strong>
          ),
          table: ({ children }) => (
            <div className="my-2.5 overflow-x-auto rounded-md border border-border-subtle bg-surface">
              <table className="w-full border-collapse text-left text-xs">{children}</table>
            </div>
          ),
          thead: ({ children }) => (
            <thead className="border-b border-border-subtle bg-surface-subtle text-ink-secondary">
              {children}
            </thead>
          ),
          th: ({ children }) => <th className="px-2.5 py-2 font-semibold">{children}</th>,
          td: ({ children }) => (
            <td className="border-t border-border-subtle px-2.5 py-1.5 align-top text-ink-primary">
              {children}
            </td>
          ),
          pre: ({ children }) => <>{children}</>,
          code: ({ className: codeClass, children }) => {
            const text = String(children ?? "");
            const isBlock = Boolean(codeClass) || text.includes("\n");
            if (isBlock) {
              return <CodeBlock className={codeClass}>{children}</CodeBlock>;
            }
            const matchedNode = nodeById.get(text.trim());
            if (matchedNode && onFocusNode) {
              return (
                <button
                  type="button"
                  onMouseEnter={() => onHoverNode?.(matchedNode.id)}
                  onMouseLeave={() => onHoverNode?.(null)}
                  onClick={() => {
                    onHoverNode?.(null);
                    onFocusNode(matchedNode.id);
                  }}
                  title={`${matchedNode.title} (${matchedNode.id})`}
                  className="mx-0.5 inline-flex items-center gap-1 rounded-sm border border-border-default bg-evidence-bg px-1.5 py-0.5 align-baseline text-xs font-medium text-accent-link transition-colors hover:border-accent-link hover:bg-surface-active cursor-pointer"
                >
                  <CornerDownRight size={11} className="shrink-0" aria-hidden="true" />
                  <span className="max-w-[180px] truncate">{matchedNode.title}</span>
                </button>
              );
            }
            return (
              <code className="rounded-sm border border-border-subtle bg-surface px-1.5 py-0.5 font-mono text-[12.5px] text-ink-primary [overflow-wrap:anywhere]">
                {links(children)}
              </code>
            );
          },
          a: ({ href, children }) => {
            if (href && href.startsWith("#mc-node:")) {
              const rawSegment = href.slice("#mc-node:".length);
              let nodeId = rawSegment;
              try {
                nodeId = decodeURIComponent(rawSegment);
              } catch {
                nodeId = rawSegment;
              }
              return (
                <button
                  type="button"
                  onMouseEnter={() => onHoverNode?.(nodeId)}
                  onMouseLeave={() => onHoverNode?.(null)}
                  onClick={() => {
                    onHoverNode?.(null);
                    onFocusNode?.(nodeId);
                  }}
                  title={nodeId}
                  className="mx-0.5 inline-flex items-center gap-1 rounded-sm border border-border-default bg-evidence-bg px-1.5 py-0.5 align-baseline text-xs font-medium text-accent-link transition-colors hover:border-accent-link hover:bg-surface-active cursor-pointer"
                >
                  <CornerDownRight size={11} className="shrink-0" aria-hidden="true" />
                  <span className="max-w-[180px] truncate">{children}</span>
                </button>
              );
            }
            return (
              <a
                href={href}
                target="_blank"
                rel="noreferrer"
                onClick={(ev) => {
                  if (href && /^https?:\/\//i.test(href) && isTauriRuntime()) {
                    ev.preventDefault();
                    void openExternalUrl(href);
                  }
                }}
                className="font-medium text-accent-link underline decoration-accent-link/40 underline-offset-2 hover:decoration-accent-link"
              >
                {children}
              </a>
            );
          },
          img: ({ src, alt }) => {
            const safeInline = Boolean(src && (src.startsWith("data:image/") || src.startsWith("/")));
            if (safeInline) {
              return (
                <img
                  src={src}
                  alt={alt || ""}
                  loading="lazy"
                  className="my-2 max-h-64 rounded-sm border border-border-subtle object-contain"
                />
              );
            }
            return (
              <span className="inline-block rounded-sm border border-border-subtle bg-surface-subtle px-2 py-0.5 font-mono text-xs text-ink-muted">
                [image: {alt || src || "external blocked"}]
              </span>
            );
          },
        }}
      >
        {processed}
      </ReactMarkdown>
    </div>
  );
});
