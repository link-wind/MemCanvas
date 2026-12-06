import { Copy, Maximize2, Play } from "lucide-react";

import { Badge, Button, cn, Textarea } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

export function CompilerLensTab() {
  const locale = useWorkspaceStore((s) => s.locale);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const detail = useCanvasStore((s) => s.detail);
  const setSelectedNodeId = useCanvasStore((s) => s.setSelectedNodeId);
  const expandCapsule = useCanvasStore((s) => s.expandCapsule);

  const compileQuery = useInspectorStore((s) => s.compileQuery);
  const compileBudget = useInspectorStore((s) => s.compileBudget);
  const compiling = useInspectorStore((s) => s.compiling);
  const compiled = useInspectorStore((s) => s.compiled);
  const setCompileQuery = useInspectorStore((s) => s.setCompileQuery);
  const setCompileBudget = useInspectorStore((s) => s.setCompileBudget);
  const compileContext = useInspectorStore((s) => s.compileContext);

  const t = TRANSLATIONS[locale];

  const budgetPct = compiled
    ? Math.min(
        100,
        Math.round((compiled.estimated_tokens / Math.max(1, compiled.token_budget)) * 100)
      )
    : 0;

  const includedSet = new Set(compiled?.included_refs.map((r) => r.split(":")[1]) ?? []);

  const handleCopyPreview = async () => {
    if (!compiled) return;
    try {
      await navigator.clipboard.writeText(compiled.text);
      pushToast(t.copyBtn, "success");
    } catch {
      pushToast(t.copyBtn, "info");
    }
  };

  return (
    <div className="flex-1 overflow-y-auto divide-y divide-border-subtle">
      {/* Query & Budget controls */}
      <section className="space-y-3 px-4 py-4">
        <div className="space-y-1.5">
          <label htmlFor="compiler-query" className="block text-xs font-medium text-ink-muted">
            {t.taskQuery}
          </label>
          <Textarea
            id="compiler-query"
            rows={2}
            value={compileQuery}
            onChange={(e) => setCompileQuery(e.target.value)}
          />
        </div>

        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-xs">
            <label htmlFor="compiler-budget" className="font-medium text-ink-muted">
              {t.tokenBudget}
            </label>
            <span className="mc-tabular font-mono font-semibold text-ink-primary">
              {compileBudget} tok
            </span>
          </div>
          <input
            id="compiler-budget"
            type="range"
            min={150}
            max={2000}
            step={50}
            value={compileBudget}
            onChange={(e) => setCompileBudget(Number(e.target.value))}
            className="w-full accent-accent-primary cursor-pointer"
          />
        </div>

        <Button
          variant="primary"
          size="md"
          className="w-full"
          disabled={compiling}
          onClick={() => void compileContext()}
        >
          <Play size={14} aria-hidden="true" />
          {compiling ? t.compilingBtn : t.compileBtn}
        </Button>
      </section>

      {/* Budget Readout & Interactive Inclusion Chips */}
      {compiled && (
        <>
          <section className="space-y-3 px-4 py-3.5">
            <div className="space-y-1.5">
              <div className="mc-tabular flex items-center justify-between text-xs">
                <span className="text-ink-muted">{t.budgetUsage}</span>
                <span className="font-mono font-semibold text-ink-primary">
                  {compiled.estimated_tokens} / {compiled.token_budget} tok ({budgetPct}%)
                </span>
              </div>
              <div
                role="progressbar"
                aria-valuenow={budgetPct}
                aria-valuemin={0}
                aria-valuemax={100}
                className="h-1.5 w-full overflow-hidden rounded-full bg-surface-muted"
              >
                <div
                  className="h-full rounded-full bg-accent-link transition-all duration-200"
                  style={{ width: `${budgetPct}%` }}
                />
              </div>
              <div className="mc-tabular flex items-center justify-between pt-0.5 text-xs text-ink-muted">
                <span>{t.includedCount(compiled.included_refs.length)}</span>
                <span>{t.omittedCount(compiled.omitted_refs.length)}</span>
                <span className="font-medium text-capsule-ink">
                  {t.hintsCount(compiled.expansion_hints.length)}
                </span>
              </div>
            </div>

            {detail && detail.nodes.some((n) => n.status !== "archived") && (
              <div className="space-y-2 pt-1">
                <div className="text-xs font-medium text-ink-muted">
                  {t.includedNodesTitle}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {detail.nodes
                    .filter((n) => n.status !== "archived")
                    .map((node) => {
                    const inc = includedSet.has(node.id);
                    return (
                      <button
                        key={node.id}
                        type="button"
                        onMouseEnter={() => setSelectedNodeId(node.id)}
                        onClick={() => setSelectedNodeId(node.id)}
                        className={cn(
                          "rounded-sm border px-2 py-0.5 font-mono text-xs transition-colors cursor-pointer",
                          inc
                            ? "border-[#bfdbfe] bg-evidence-bg font-medium text-accent-link"
                            : "border-dashed border-border-default bg-surface-subtle text-ink-faint hover:text-ink-secondary"
                        )}
                      >
                        {inc ? "● " : "○ "}
                        {node.id}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {compiled.warnings.length > 0 && (
              <div className="space-y-1 rounded-sm border border-warning-border bg-warning-bg p-2.5 text-xs text-warning-ink">
                {compiled.warnings.map((w, i) => (
                  <div key={i}>{w}</div>
                ))}
              </div>
            )}
          </section>

          {/* Expansion Hints */}
          {compiled.expansion_hints.length > 0 && (
            <section className="space-y-2.5 px-4 py-3.5">
              <div className="text-xs font-medium text-capsule-ink">
                {t.expansionHintsTitle} ({compiled.expansion_hints.length})
              </div>
              <div className="space-y-2">
                {compiled.expansion_hints.map((h) => (
                  <div
                    key={h.capsule_id}
                    className="space-y-1.5 rounded-sm border border-capsule-border bg-[#fafbff] p-2.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <Badge tone="capsule" className="font-mono">
                        {h.capsule_node_id}
                      </Badge>
                      <Button
                        variant="primary"
                        size="sm"
                        className="h-7 min-h-7 px-2.5 text-xs"
                        onClick={() => void expandCapsule(h.capsule_id, compileQuery)}
                      >
                        <Maximize2 size={12} aria-hidden="true" />
                        {t.expandBtn}
                      </Button>
                    </div>
                    <p className="m-0 text-xs leading-snug text-ink-secondary">{h.reason}</p>
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Compiled Prompt Preview */}
          <section className="space-y-2 px-4 py-3.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-ink-muted">{t.compiledPreview}</span>
              <Button variant="ghost" size="sm" onClick={() => void handleCopyPreview()}>
                <Copy size={12} aria-hidden="true" />
                {t.copyBtn}
              </Button>
            </div>
            <pre className="m-0 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-sm border border-border-subtle bg-surface-subtle p-2.5 font-mono text-xs leading-relaxed text-ink-secondary">
              {compiled.text}
            </pre>
          </section>
        </>
      )}
    </div>
  );
}
