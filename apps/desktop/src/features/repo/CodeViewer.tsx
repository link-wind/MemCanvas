import { useMemo, useState, type ReactNode } from "react";
import { Columns2, Rows2, Send } from "lucide-react";
import type { GitDiff, RepoFile } from "../../api/types";
import { Button, SelectMenu, cn } from "../../components/ui";
import { isCanvasReadOnly, useCanvasStore } from "../../stores/useCanvasStore";
import { useRepoStore } from "../../stores/useRepoStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

interface DiffRow {
  idx: number;
  kind: "meta" | "hunk" | "ctx" | "add" | "del";
  oldLine?: number;
  newLine?: number;
  text: string;
}

function parseUnifiedDiff(raw: string): DiffRow[] {
  const rows: DiffRow[] = [];
  let oldNo = 0;
  let newNo = 0;
  const lines = raw.split("\n");
  for (let idx = 0; idx < lines.length; idx++) {
    const line = lines[idx];
    if (line.startsWith("@@")) {
      const m = /@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(line);
      if (m) {
        oldNo = Number(m[1]);
        newNo = Number(m[2]);
      }
      rows.push({ idx, kind: "hunk", text: line });
    } else if (
      line.startsWith("diff --git ") ||
      line.startsWith("--- ") ||
      line.startsWith("+++ ") ||
      line.startsWith("index ") ||
      line.startsWith("rename ") ||
      line.startsWith("deleted file mode") ||
      line.startsWith("new file mode")
    ) {
      rows.push({ idx, kind: "meta", text: line });
    } else if (line.startsWith("+")) {
      rows.push({ idx, kind: "add", newLine: newNo++, text: line });
    } else if (line.startsWith("-")) {
      rows.push({ idx, kind: "del", oldLine: oldNo++, text: line });
    } else {
      rows.push({
        idx,
        kind: "ctx",
        oldLine: oldNo > 0 ? oldNo++ : undefined,
        newLine: newNo > 0 ? newNo++ : undefined,
        text: line,
      });
    }
  }
  return rows;
}

const TOKEN_RE =
  /(\/\/.*$|#.*$|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b(?:const|let|var|function|return|import|export|from|if|else|for|while|class|def|async|await|try|except|finally|with|type|interface|true|false|null|None|True|False)\b|\b\d+(?:\.\d+)?\b)/g;

function highlightOffline(text: string): ReactNode {
  try {
    const parts: ReactNode[] = [];
    let last = 0;
    let m: RegExpExecArray | null;
    TOKEN_RE.lastIndex = 0;
    while ((m = TOKEN_RE.exec(text)) !== null) {
      if (m.index > last) parts.push(text.slice(last, m.index));
      const tok = m[0];
      const cls =
        tok.startsWith("//") || tok.startsWith("#")
          ? "opacity-60 italic"
          : tok.startsWith('"') || tok.startsWith("'")
            ? "underline decoration-dotted"
            : /^\d/.test(tok)
              ? "font-semibold"
              : "font-semibold opacity-90";
      parts.push(
        <span key={m.index} className={cls}>
          {tok}
        </span>,
      );
      last = m.index + tok.length;
    }
    if (last < text.length) parts.push(text.slice(last));
    return parts.length ? parts : text;
  } catch {
    return text;
  }
}

export function CodeViewer({ file }: { file: RepoFile }) {
  const { selection, selectLine, attach, checkoutId } = useRepoStore();
  const selected = useCanvasStore((s) => s.selectedNodeId);
  const nodes = useCanvasStore((s) => s.detail?.nodes)?.filter((n) => n.status === "active") ?? [];
  const readOnly = useCanvasStore(isCanvasReadOnly);
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  const [target, setTarget] = useState(selected);
  const [saving, setSaving] = useState(false);
  const [scroll, setScroll] = useState(0);
  const lines = useMemo(() => file.content.replace(/\r?\n$/, "").split(/\r\n?|\n/), [file]);
  const first = Math.max(0, Math.floor(scroll / 22) - 40);
  const id = nodes.find((n) => n.id === target)?.id;
  const start = selection && Math.min(...selection);
  const end = selection && Math.max(...selection);
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 border-b border-border-subtle px-4 py-2 text-xs text-ink-secondary">
        <span className="mr-auto">
          {start
            ? `L${start}–L${end}`
            : zh
              ? "点击行号，按住 Shift 扩选"
              : "Select a line, Shift-click to extend"}
        </span>
        {!checkoutId && (
          <>
            <SelectMenu
              ariaLabel={zh ? "目标节点" : "Target node"}
              placeholder={zh ? "选择节点" : "Choose node"}
              value={id}
              onSelect={setTarget}
              options={nodes.map((n) => ({ value: n.id, label: n.title }))}
              size="xs"
              className="max-w-48"
            />
            <Button
              size="xs"
              variant="primary"
              disabled={!id || !selection || readOnly || saving}
              onClick={() => {
                if (id) {
                  setSaving(true);
                  void attach(id).finally(() => setSaving(false));
                }
              }}
            >
              {zh ? "挂载选中行" : "Attach lines"}
            </Button>
          </>
        )}
      </div>
      <div
        className="min-h-0 flex-1 overflow-auto py-2 font-mono text-xs"
        onScroll={(e) => setScroll(e.currentTarget.scrollTop)}
      >
        <div className="w-max min-w-full" style={{ height: lines.length * 22, paddingTop: first * 22 }}>
          {lines.slice(first, first + 240).map((text, index) => {
            const line = first + index + 1;
            const active = !!start && !!end && line >= start && line <= end;
            return (
              <div
                key={line}
                onClick={(e) => selectLine(line, e.shiftKey)}
                className={cn(
                  "flex h-[22px] items-center whitespace-pre pr-4 hover:bg-surface-muted",
                  active && "bg-surface-active",
                )}
              >
                <button
                  className="mr-4 w-14 shrink-0 select-none border-r border-border-subtle pr-3 text-right text-ink-muted"
                  aria-label={zh ? `第 ${line} 行` : `Line ${line}`}
                  aria-pressed={active}
                >
                  {line}
                </button>
                <code>{text}</code>
              </div>
            );
          })}
        </div>
      </div>
    </>
  );
}

export function GitDiffViewer({ diff }: { diff: GitDiff }) {
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  const client = useWorkspaceStore((s) => s.client);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const { path, checkoutId, checkouts } = useRepoStore();
  const checkout = checkouts.find((c) => c.id === checkoutId);
  const [viewMode, setViewMode] = useState<"unified" | "split">("unified");
  const [plainText, setPlainText] = useState(false);
  const [selectedRange, setSelectedRange] = useState<{
    side: "old" | "new";
    start: number;
    end: number;
  } | null>(null);
  const [feedbackText, setFeedbackText] = useState("");
  const [sending, setSending] = useState(false);
  const [feedbackStatus, setFeedbackStatus] = useState("");

  const rows = useMemo(() => parseUnifiedDiff(diff.diff || ""), [diff.diff]);
  const splitRows = useMemo(() => {
    const out: Array<{ left?: DiffRow; right?: DiffRow }> = [];
    for (const r of rows) {
      if (r.kind === "del") out.push({ left: r });
      else if (r.kind === "add") {
        const last = out.at(-1);
        if (last && last.left && !last.right) last.right = r;
        else out.push({ right: r });
      } else {
        out.push({ left: r, right: r });
      }
    }
    return out;
  }, [rows]);

  function pickLine(row: DiffRow, side: "old" | "new", extend: boolean) {
    const lineNo = side === "old" ? row.oldLine : row.newLine;
    if (!lineNo) return;
    setSelectedRange((prev) =>
      extend && prev && prev.side === side
        ? { side, start: Math.min(prev.start, lineNo), end: Math.max(prev.end, lineNo) }
        : { side, start: lineNo, end: lineNo },
    );
  }

  async function submitFeedback() {
    if (
      !client ||
      !checkoutId ||
      !checkout?.attempt_link ||
      !path ||
      !selectedRange ||
      !diff.content_fingerprint ||
      !feedbackText.trim() ||
      sending
    )
      return;
    setSending(true);
    setFeedbackStatus("");
    try {
      await client.sendCheckoutFeedback(checkoutId, {
        task_id: checkout.attempt_link.task_id,
        item_id: checkout.attempt_link.item_id,
        attempt_id: checkout.attempt_link.attempt_id,
        plan_revision: checkout.attempt_link.draft_revision,
        path,
        compare: diff.compare ?? "working",
        side: selectedRange.side,
        line_start: selectedRange.start,
        line_end: selectedRange.end,
        expected_fingerprint: diff.content_fingerprint,
        content: feedbackText.trim(),
      });
      setFeedbackText("");
      setFeedbackStatus(zh ? "已发送行级反馈给对应执行尝试" : "Line feedback recorded for recipient attempt");
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setFeedbackStatus(msg);
      pushToast(msg, "error");
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-border-subtle bg-surface-subtle px-4 py-1.5 text-xs">
        <span className="font-mono text-ink-muted">
          {diff.compare_from ? `${diff.compare_from.slice(0, 8)} → ${diff.compare_to?.slice(0, 8) ?? "WORKTREE"}` : diff.compare ?? "working"}
        </span>
        {diff.file_kind && diff.file_kind !== "text" && (
          <span className="rounded bg-surface-muted px-1.5 py-0.5 font-mono text-[11px]">
            {diff.file_kind}
            {diff.file_kind === "renamed" && diff.old_path && diff.new_path
              ? `: ${diff.old_path} → ${diff.new_path}`
              : ""}
          </span>
        )}
        {diff.reason && <span className="text-warning-ink">{diff.reason}</span>}
        <div className="ml-auto flex items-center gap-1">
          <Button
            size="xs"
            variant={viewMode === "unified" ? "primary" : "ghost"}
            onClick={() => setViewMode("unified")}
          >
            <Rows2 size={12} /> {zh ? "统一" : "Unified"}
          </Button>
          <Button
            size="xs"
            variant={viewMode === "split" ? "primary" : "ghost"}
            onClick={() => setViewMode("split")}
          >
            <Columns2 size={12} /> {zh ? "左右" : "Split"}
          </Button>
          <Button size="xs" variant="ghost" onClick={() => setPlainText((v) => !v)}>
            {plainText ? (zh ? "离线高亮" : "Highlight") : zh ? "纯文本" : "Plain text"}
          </Button>
        </div>
      </div>

      {selectedRange && checkoutId && path && (
        <div className="flex flex-wrap items-center gap-2 border-b border-border-subtle bg-surface px-4 py-2 text-xs">
          <span className="font-mono">
            {path} ({selectedRange.side}) L{selectedRange.start}–L{selectedRange.end}
          </span>
          {diff.content_fingerprint && (
            <span className="text-ink-muted">fp:{diff.content_fingerprint.slice(0, 8)}</span>
          )}
          {checkout?.attempt_link ? (
            <>
              <input
                type="text"
                className="min-w-52 flex-1 rounded border border-border-default bg-surface-subtle px-2 py-1 text-xs"
                aria-label={zh ? "行级反馈" : "Line feedback"}
                placeholder={zh ? "输入对选中行的修改或补测要求…" : "Enter line-specific review feedback…"}
                value={feedbackText}
                onChange={(e) => setFeedbackText(e.target.value)}
              />
              <Button
                size="xs"
                variant="primary"
                disabled={sending || !feedbackText.trim() || diff.truncated}
                onClick={() => void submitFeedback()}
              >
                <Send size={12} /> {zh ? "发送行级反馈" : "Send line feedback"}
              </Button>
            </>
          ) : (
            <span className="text-ink-muted">
              {zh ? "此工作树未关联活动协调尝试" : "No active coordination attempt linked"}
            </span>
          )}
          {feedbackStatus && <span role="status" className="text-ink-secondary">{feedbackStatus}</span>}
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-auto py-2">
        {!diff.diff && <p className="px-4 text-ink-muted">{zh ? "没有差异" : "No differences"}</p>}
        {diff.diff && viewMode === "unified" && (
          <div className="w-max min-w-full font-mono text-xs leading-5">
            {rows.map((row) => {
              const side: "old" | "new" = row.kind === "del" ? "old" : "new";
              const ln = side === "old" ? row.oldLine : row.newLine;
              const isSelected =
                !!selectedRange &&
                !!ln &&
                selectedRange.side === side &&
                ln >= selectedRange.start &&
                ln <= selectedRange.end;
              return (
                <div
                  key={row.idx}
                  onClick={(e) => pickLine(row, side, e.shiftKey)}
                  className={cn(
                    "flex min-h-5 cursor-pointer px-2",
                    row.kind === "add" && "bg-success-bg text-success-ink",
                    row.kind === "del" && "bg-danger-bg text-danger-ink",
                    row.kind === "hunk" && "bg-module-bg text-module-ink",
                    isSelected && "ring-1 ring-inset ring-accent-link",
                  )}
                >
                  <span className="w-10 shrink-0 select-none pr-2 text-right opacity-55">
                    {row.oldLine ?? ""}
                  </span>
                  <span className="w-10 shrink-0 select-none pr-2 text-right opacity-55">
                    {row.newLine ?? ""}
                  </span>
                  <span className="whitespace-pre">
                    {plainText || row.kind === "meta" || row.kind === "hunk"
                      ? row.text
                      : highlightOffline(row.text)}
                  </span>
                </div>
              );
            })}
          </div>
        )}
        {diff.diff && viewMode === "split" && (
          <div className="grid min-w-[700px] grid-cols-2 divide-x divide-border-subtle font-mono text-xs leading-5">
            <div>
              {splitRows.map((pair, idx) => (
                <div
                  key={`L${idx}`}
                  onClick={(e) => pair.left && pickLine(pair.left, "old", e.shiftKey)}
                  className={cn(
                    "flex min-h-5 px-2",
                    pair.left?.kind === "del" && "bg-danger-bg text-danger-ink",
                    pair.left?.kind === "hunk" && "bg-module-bg text-module-ink",
                  )}
                >
                  <span className="w-10 shrink-0 select-none pr-2 text-right opacity-55">
                    {pair.left?.oldLine ?? ""}
                  </span>
                  <span className="whitespace-pre">
                    {!pair.left
                      ? ""
                      : plainText || pair.left.kind === "meta" || pair.left.kind === "hunk"
                        ? pair.left.text
                        : highlightOffline(pair.left.text)}
                  </span>
                </div>
              ))}
            </div>
            <div>
              {splitRows.map((pair, idx) => (
                <div
                  key={`R${idx}`}
                  onClick={(e) => pair.right && pickLine(pair.right, "new", e.shiftKey)}
                  className={cn(
                    "flex min-h-5 px-2",
                    pair.right?.kind === "add" && "bg-success-bg text-success-ink",
                    pair.right?.kind === "hunk" && "bg-module-bg text-module-ink",
                  )}
                >
                  <span className="w-10 shrink-0 select-none pr-2 text-right opacity-55">
                    {pair.right?.newLine ?? ""}
                  </span>
                  <span className="whitespace-pre">
                    {!pair.right
                      ? ""
                      : plainText || pair.right.kind === "meta" || pair.right.kind === "hunk"
                        ? pair.right.text
                        : highlightOffline(pair.right.text)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
        {diff.truncated && (
          <p className="px-4 py-2 text-xs text-warning-ink">
            {zh
              ? "差异过长，已截断（无法核对完整行定位时禁止发送行级反馈）"
              : "Diff truncated (line feedback disabled until full range is verified)"}
          </p>
        )}
      </div>
    </div>
  );
}
