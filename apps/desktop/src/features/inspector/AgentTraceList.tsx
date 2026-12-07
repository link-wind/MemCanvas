import {
  ArrowRight,
  CheckCircle2,
  ChevronRight,
  Download,
  FileCode2,
  FolderPlus,
  Loader2,
  Package,
  Trash2,
  XCircle,
} from "lucide-react";

import type { AgentTraceToolCall, NodeKind, NodeModel } from "../../api/types";
import { Badge, cn } from "../../components/ui";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";

export interface TraceStepView {
  step: number;
  compiled_tokens: number;
  assistant_content?: string;
  tool_calls: AgentTraceToolCall[];
}

export interface CanvasChangeSummary {
  nodes: Array<{ id?: string; title: string; kind: NodeKind; mode: "add" | "update" }>;
  archived: Array<{ id: string; title: string }>;
  edges: Array<{ src: string; dst: string; relation: string }>;
  artifacts: Array<{ nodeId: string; nodeTitle: string; title: string; type: string; uri?: string }>;
  canvases: Array<{ id?: string; title: string }>;
  total: number;
}

export function extractCanvasChanges(
  steps: TraceStepView[],
  nodes: NodeModel[]
): CanvasChangeSummary {
  const nodeTitleById = new Map(nodes.map((n) => [n.id, n.title]));
  const nodeByTitle = new Map(nodes.map((n) => [n.title, n]));
  const out: CanvasChangeSummary = {
    nodes: [],
    archived: [],
    edges: [],
    artifacts: [],
    canvases: [],
    total: 0,
  };
  const seenNodeKeys = new Set<string>();

  for (const st of steps) {
    for (const tc of st.tool_calls) {
      if (!tc.ok || tc.status === "running") continue;
      const args = tc.args || {};
      const summary = tc.summary || {};

      if (tc.name === "mutate_graph") {
        const upserts = Array.isArray(args.upsert_nodes)
          ? (args.upsert_nodes as Array<Record<string, unknown>>)
          : [];
        const createdIds = new Set(
          Array.isArray(summary.created_node_ids) ? summary.created_node_ids.map(String) : []
        );
        const updatedIds = new Set(
          Array.isArray(summary.updated_node_ids) ? summary.updated_node_ids.map(String) : []
        );
        const tempTitles = new Map<string, string>();

        for (const item of upserts) {
          const title = String(item.title ?? "");
          const kind = (typeof item.kind === "string" ? item.kind : "module") as NodeKind;
          const explicitId = typeof item.node_id === "string" ? item.node_id : undefined;
          const matched = explicitId ? nodes.find((n) => n.id === explicitId) : nodeByTitle.get(title);
          const id = explicitId || matched?.id;
          if (typeof item.temp_id === "string") {
            tempTitles.set(item.temp_id, title);
            tempTitles.set(item.temp_id.replace(/^\$/, ""), title);
          }
          const key = id || `${kind}:${title}`;
          if (!seenNodeKeys.has(key)) {
            seenNodeKeys.add(key);
            const mode: "add" | "update" =
              id && updatedIds.has(id)
                ? "update"
                : id && createdIds.has(id)
                  ? "add"
                  : explicitId
                    ? "update"
                    : "add";
            out.nodes.push({ id, title, kind, mode });
          }
        }

        const archiveIds = Array.isArray(summary.archived_node_ids)
          ? summary.archived_node_ids.map(String)
          : Array.isArray(args.archive_node_ids)
            ? args.archive_node_ids.map(String)
            : [];
        for (const aid of archiveIds) {
          out.archived.push({ id: aid, title: nodeTitleById.get(aid) || aid });
        }

        const edges = Array.isArray(args.link_edges)
          ? (args.link_edges as Array<Record<string, unknown>>)
          : [];
        for (const e of edges) {
          const resolveEnd = (raw: unknown) => {
            const s = String(raw ?? "").trim();
            if (tempTitles.has(s)) return tempTitles.get(s)!;
            if (tempTitles.has(`$${s}`)) return tempTitles.get(`$${s}`)!;
            const bare = s.includes(":") ? s.split(":")[1] : s;
            return nodeTitleById.get(bare) || bare;
          };
          out.edges.push({
            src: resolveEnd(e.src),
            dst: resolveEnd(e.dst),
            relation: String(e.relation ?? "cites"),
          });
        }
      } else if (tc.name === "attach_artifact") {
        const nodeId = String(summary.node_id ?? args.node_id ?? "");
        const att = (summary.attachment as Record<string, unknown> | undefined) || {};
        out.artifacts.push({
          nodeId,
          nodeTitle: nodeTitleById.get(nodeId) || nodeId,
          title: String(att.title ?? args.title ?? args.filename ?? "Artifact"),
          type: String(att.type ?? args.type ?? "doc"),
          uri: typeof att.uri === "string" ? att.uri : typeof args.uri === "string" ? args.uri : undefined,
        });
      } else if (tc.name === "upsert_node") {
        const id = typeof summary.node_id === "string" ? summary.node_id : typeof args.node_id === "string" ? args.node_id : undefined;
        const title = String(args.title ?? "");
        const kind = (typeof args.kind === "string" ? args.kind : "module") as NodeKind;
        out.nodes.push({ id, title, kind, mode: args.node_id ? "update" : "add" });
      } else if (tc.name === "create_canvas") {
        out.canvases.push({
          id: typeof summary.canvas_id === "string" ? summary.canvas_id : undefined,
          title: String(summary.title ?? args.title ?? "New Canvas"),
        });
      } else if (tc.name === "pack_canvas") {
        out.canvases.push({
          id: typeof summary.capsule_id === "string" ? summary.capsule_id : undefined,
          title: `Capsule · ${String(args.canvas_id ?? "")}`,
        });
      }
    }
  }

  out.total =
    out.nodes.length +
    out.archived.length +
    out.edges.length +
    out.artifacts.length +
    out.canvases.length;
  return out;
}

export function describeToolCall(
  tc: AgentTraceToolCall,
  nodeTitleById: Map<string, string>,
  locale: Locale
): { label: string; detail: string } {
  const args = tc.args || {};
  const summary = tc.summary || {};

  switch (tc.name) {
    case "get_canvas_overview":
      return {
        label: locale === "zh" ? "读取画布全貌" : "Read canvas overview",
        detail: String(args.canvas_id ?? ""),
      };
    case "list_canvases":
      return { label: locale === "zh" ? "列举工作区画布" : "List canvases", detail: "" };
    case "inspect": {
      const ref = typeof args.node_ref === "string" ? args.node_ref : "";
      const bare = ref.includes(":") ? ref.split(":")[1] : ref;
      const target =
        (bare && nodeTitleById.get(bare)) ||
        (typeof args.capsule_id === "string" ? args.capsule_id : bare);
      return {
        label: args.capsule_id
          ? locale === "zh"
            ? "展开胶囊细节"
            : "Expand capsule"
          : locale === "zh"
            ? "读取节点详情"
            : "Inspect node",
        detail: target || "",
      };
    }
    case "search_github": {
      const q = String(args.query ?? "");
      const count = typeof summary.count === "number" ? summary.count : null;
      const suffix = summary.rate_limited
        ? locale === "zh"
          ? " · 限流降级"
          : " · rate limited"
        : count !== null
          ? locale === "zh"
            ? ` · ${count} 条`
            : ` · ${count} hits`
          : "";
      return {
        label: locale === "zh" ? "检索 GitHub" : "Search GitHub",
        detail: q ? `"${q}"${suffix}` : suffix,
      };
    }
    case "search_memory":
    case "search_corpus":
    case "search_arxiv": {
      const labelMap: Record<string, [string, string]> = {
        search_memory: ["检索记忆画布", "Search memory"],
        search_corpus: ["检索本地语料", "Search corpus"],
        search_arxiv: ["检索 arXiv", "Search arXiv"],
      };
      const [zh, en] = labelMap[tc.name] || [tc.name, tc.name];
      return {
        label: locale === "zh" ? zh : en,
        detail: args.query ? `"${String(args.query)}"` : "",
      };
    }
    case "mutate_graph": {
      const nCount = Array.isArray(args.upsert_nodes) ? args.upsert_nodes.length : 0;
      const eCount = Array.isArray(args.link_edges) ? args.link_edges.length : 0;
      const aCount = Array.isArray(args.archive_node_ids) ? args.archive_node_ids.length : 0;
      const parts: string[] = [];
      if (nCount) parts.push(locale === "zh" ? `${nCount} 节点` : `${nCount} nodes`);
      if (eCount) parts.push(locale === "zh" ? `${eCount} 连线` : `${eCount} edges`);
      if (aCount) parts.push(locale === "zh" ? `删除 ${aCount}` : `remove ${aCount}`);
      return {
        label: locale === "zh" ? "更新画布图谱" : "Mutate graph",
        detail: parts.join(" · "),
      };
    }
    case "attach_artifact": {
      const nid = String(args.node_id ?? "");
      const target = nodeTitleById.get(nid) || nid;
      return {
        label: locale === "zh" ? "挂载产物" : "Attach artifact",
        detail: `${String(args.filename || args.title || "")}${target ? ` → ${target}` : ""}`,
      };
    }
    case "ask_user": {
      const qs = Array.isArray(args.questions) ? args.questions.length : 1;
      return {
        label: locale === "zh" ? "向你确认选项" : "Ask user",
        detail: summary.skipped
          ? locale === "zh"
            ? "已跳过"
            : "Skipped"
          : locale === "zh"
            ? `${qs} 个问题`
            : `${qs} questions`,
      };
    }
    case "create_canvas":
      return {
        label: locale === "zh" ? "新建子画布" : "Create sub-canvas",
        detail: String(args.title ?? summary.title ?? ""),
      };
    case "pack_canvas":
      return {
        label: locale === "zh" ? "打包为胶囊" : "Pack into capsule",
        detail: String(summary.capsule_id ?? args.canvas_id ?? ""),
      };
    case "import_capsule":
      return {
        label: locale === "zh" ? "导入胶囊到画布" : "Import capsule",
        detail: String(args.capsule_id ?? ""),
      };
    case "list_repo_files":
      return {
        label: locale === "zh" ? "浏览仓库目录" : "List repo files",
        detail: String(args.subpath ?? summary.subpath ?? "."),
      };
    case "read_repo_file": {
      const path = String(args.path ?? summary.path ?? "");
      const start = args.line_start ?? summary.line_start;
      const end = args.line_end ?? summary.line_end;
      const range = start && end ? `:L${start}-L${end}` : "";
      return {
        label: locale === "zh" ? "读取仓库源码" : "Read repo file",
        detail: `${path}${range}`,
      };
    }
    case "search_repo_code":
      return {
        label: locale === "zh" ? "检索仓库代码" : "Search repo code",
        detail: String(args.query ?? ""),
      };
    case "sync_drift":
      return { label: locale === "zh" ? "检查代码漂移" : "Check code drift", detail: "" };
    case "remember_preference":
      return {
        label: locale === "zh" ? "记录工作区记忆" : "Save workspace memory",
        detail: String(args.category ?? ""),
      };
    case "compact_subcanvas":
      return {
        label: locale === "zh" ? "折叠为子画布" : "Compact sub-canvas",
        detail: String(args.subcanvas_title ?? ""),
      };
    case "lint_canvas":
      return { label: locale === "zh" ? "画布体检" : "Lint canvas", detail: "" };
    case "trace_impact":
      return { label: locale === "zh" ? "波及影响分析" : "Trace impact", detail: "" };
    default:
      return { label: tc.name, detail: "" };
  }
}

export function AgentChangesView({
  changes,
  locale,
  onFocusNode,
  onOpenCanvas,
}: {
  changes: CanvasChangeSummary;
  locale: Locale;
  onFocusNode: (nodeId: string) => void;
  onOpenCanvas?: (canvasId: string) => void;
}) {
  const t = TRANSLATIONS[locale];

  if (changes.total === 0) {
    return (
      <div className="rounded-md border border-dashed border-border-default bg-surface-subtle px-4 py-6 text-center text-xs text-ink-muted">
        {locale === "zh"
          ? "本次运行仅进行了检索与分析，未修改画布内容。"
          : "Read-only run — no canvas changes made."}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {changes.nodes.length > 0 && (
        <section className="space-y-1.5">
          <div className="text-xs font-semibold text-ink-muted">
            {locale === "zh" ? `节点变更 (${changes.nodes.length})` : `Nodes (${changes.nodes.length})`}
          </div>
          <div className="space-y-1">
            {changes.nodes.map((n, idx) => (
              <button
                key={`${n.id || n.title}-${idx}`}
                type="button"
                disabled={!n.id}
                onClick={() => n.id && onFocusNode(n.id)}
                className="flex w-full items-center gap-2 rounded-sm border border-border-subtle bg-surface px-2.5 py-2 text-left transition-colors hover:border-border-strong hover:bg-surface-subtle cursor-pointer disabled:cursor-default"
              >
                <span
                  className={cn(
                    "inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-sm font-mono text-xs font-bold",
                    n.mode === "update"
                      ? "bg-evidence-bg text-accent-link"
                      : "bg-artifact-bg text-artifact-ink"
                  )}
                >
                  {n.mode === "update" ? "~" : "+"}
                </span>
                <Badge tone={n.kind} className="shrink-0">
                  {t.nodeKinds[n.kind] || n.kind}
                </Badge>
                <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-ink-primary">
                  {n.title}
                </span>
              </button>
            ))}
          </div>
        </section>
      )}

      {changes.artifacts.length > 0 && (
        <section className="space-y-1.5">
          <div className="text-xs font-semibold text-ink-muted">
            {locale === "zh"
              ? `挂载产物 (${changes.artifacts.length})`
              : `Artifacts (${changes.artifacts.length})`}
          </div>
          <div className="space-y-1">
            {changes.artifacts.map((a, idx) => (
              <button
                key={idx}
                type="button"
                onClick={() => a.nodeId && onFocusNode(a.nodeId)}
                className="flex w-full items-center gap-2 rounded-sm border border-border-subtle bg-surface px-2.5 py-2 text-left transition-colors hover:border-accent-link hover:bg-surface-subtle cursor-pointer"
              >
                <FileCode2 size={14} className="shrink-0 text-artifact-ink" aria-hidden="true" />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[13px] font-medium text-ink-primary">{a.title}</div>
                  <div className="truncate text-xs text-ink-muted">→ {a.nodeTitle}</div>
                </div>
                <Badge tone="neutral" className="shrink-0 uppercase">
                  {a.type}
                </Badge>
              </button>
            ))}
          </div>
        </section>
      )}

      {changes.edges.length > 0 && (
        <section className="space-y-1.5">
          <div className="text-xs font-semibold text-ink-muted">
            {locale === "zh" ? `新增连线 (${changes.edges.length})` : `Edges (${changes.edges.length})`}
          </div>
          <div className="space-y-1 rounded-sm border border-border-subtle bg-surface p-2.5">
            {changes.edges.map((e, idx) => {
              const rel = e.relation as keyof typeof t.edgeRelations;
              return (
                <div key={idx} className="flex items-center gap-1.5 text-xs text-ink-secondary">
                  <span className="max-w-[115px] truncate font-medium text-ink-primary">{e.src}</span>
                  <ArrowRight size={12} className="shrink-0 text-ink-faint" aria-hidden="true" />
                  <span className="max-w-[115px] truncate font-medium text-ink-primary">{e.dst}</span>
                  <Badge tone="neutral" className="ml-auto shrink-0">
                    {t.edgeRelations[rel] || e.relation}
                  </Badge>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {changes.archived.length > 0 && (
        <section className="space-y-1.5">
          <div className="text-xs font-semibold text-ink-muted">
            {locale === "zh"
              ? `已删除/归档 (${changes.archived.length})`
              : `Removed (${changes.archived.length})`}
          </div>
          <div className="space-y-1">
            {changes.archived.map((item) => (
              <div
                key={item.id}
                className="flex items-center gap-2 rounded-sm border border-danger-border/50 bg-danger-bg/50 px-2.5 py-1.5 text-xs text-danger-ink"
              >
                <Trash2 size={12} className="shrink-0" aria-hidden="true" />
                <span className="truncate">{item.title}</span>
              </div>
            ))}
          </div>
        </section>
      )}

      {changes.canvases.length > 0 && (
        <section className="space-y-1.5">
          <div className="text-xs font-semibold text-ink-muted">
            {locale === "zh" ? "画布 / 胶囊" : "Canvases & Capsules"}
          </div>
          <div className="space-y-1">
            {changes.canvases.map((c, idx) => (
              <button
                key={idx}
                type="button"
                disabled={!c.id || !onOpenCanvas}
                onClick={() => c.id && onOpenCanvas?.(c.id)}
                className="flex w-full items-center gap-2 rounded-sm border border-border-subtle bg-surface px-2.5 py-2 text-left text-[13px] font-medium text-ink-primary hover:bg-surface-subtle cursor-pointer disabled:cursor-default"
              >
                {c.title.startsWith("Capsule") ? (
                  <Package size={14} className="shrink-0 text-capsule-ink" aria-hidden="true" />
                ) : (
                  <FolderPlus size={14} className="shrink-0 text-accent-link" aria-hidden="true" />
                )}
                <span className="truncate">{c.title}</span>
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

export function AgentProcessView({
  steps,
  nodes,
  locale,
  costMeta,
  onFocusTool,
  onExportOtlp,
}: {
  steps: TraceStepView[];
  nodes: NodeModel[];
  locale: Locale;
  costMeta?: {
    steps: number;
    tokens: number;
    costUsd: number;
    terminatedReason?: string;
  };
  onFocusTool: (args: Record<string, unknown>, toolName: string) => void;
  onExportOtlp?: () => void;
}) {
  const nodeTitleById = new Map(nodes.map((n) => [n.id, n.title]));

  return (
    <div className="space-y-3">
      {steps.length === 0 ? (
        <div className="rounded-md border border-dashed border-border-default bg-surface-subtle px-4 py-6 text-center text-xs text-ink-muted">
          {locale === "zh" ? "暂无执行步骤记录。" : "No tool steps recorded."}
        </div>
      ) : (
        <ol className="m-0 list-none space-y-3 p-0">
          {steps.map((st) => (
            <li key={st.step} className="space-y-1.5">
              <div className="flex items-center justify-between text-xs text-ink-muted">
                <span className="font-semibold text-ink-secondary">Step {st.step}</span>
                {st.compiled_tokens > 0 && (
                  <span className="mc-tabular font-mono">{st.compiled_tokens}t</span>
                )}
              </div>

              {st.assistant_content && st.tool_calls.length > 0 && (
                <p className="m-0 rounded-sm bg-surface-subtle px-2.5 py-1.5 text-xs leading-relaxed text-ink-secondary">
                  {st.assistant_content.trim()}
                </p>
              )}

              <div className="space-y-1">
                {st.tool_calls.map((tc, idx) => {
                  const desc = describeToolCall(tc, nodeTitleById, locale);
                  const isRunning = tc.status === "running";
                  const durationLabel =
                    typeof tc.duration_ms === "number"
                      ? tc.duration_ms >= 1000
                        ? `${(tc.duration_ms / 1000).toFixed(1)}s`
                        : `${Math.round(tc.duration_ms)}ms`
                      : "";

                  return (
                    <details
                      key={`${tc.call_id || tc.name}-${idx}`}
                      className={cn(
                        "mc-disclosure rounded-sm border bg-surface",
                        !isRunning && !tc.ok
                          ? "border-danger-border/70 bg-danger-bg/30"
                          : "border-border-subtle"
                      )}
                    >
                      <summary className="flex items-center gap-2 px-2.5 py-2 text-xs hover:bg-surface-subtle">
                        <ChevronRight
                          size={13}
                          className="mc-chevron shrink-0 text-ink-faint"
                          aria-hidden="true"
                        />
                        {isRunning ? (
                          <Loader2
                            size={13}
                            className="shrink-0 animate-spin text-accent-link"
                            aria-hidden="true"
                          />
                        ) : tc.ok ? (
                          <CheckCircle2
                            size={13}
                            className="shrink-0 text-artifact-accent"
                            aria-hidden="true"
                          />
                        ) : (
                          <XCircle
                            size={13}
                            className="shrink-0 text-danger-ink"
                            aria-hidden="true"
                          />
                        )}
                        <span className="shrink-0 font-medium text-ink-primary">{desc.label}</span>
                        {desc.detail && (
                          <span className="min-w-0 flex-1 truncate text-ink-muted">
                            {desc.detail}
                          </span>
                        )}
                        {durationLabel && (
                          <span className="mc-tabular ml-auto shrink-0 font-mono text-ink-faint">
                            {durationLabel}
                          </span>
                        )}
                      </summary>

                      <div className="space-y-2 border-t border-border-subtle bg-surface-subtle p-2.5 text-xs">
                        {tc.error && (
                          <div className="rounded-sm border border-danger-border bg-danger-bg px-2 py-1.5 text-danger-ink">
                            {tc.error}
                          </div>
                        )}
                        <pre className="m-0 max-h-40 overflow-auto rounded-sm border border-border-subtle bg-surface p-2 font-mono text-xs text-ink-secondary">
                          {JSON.stringify(tc.args, null, 2).slice(0, 1500)}
                          {JSON.stringify(tc.args, null, 2).length > 1500 ? "\n… (已截断)" : ""}
                        </pre>
                        {(typeof tc.args.node_id === "string" ||
                          typeof tc.args.capsule_id === "string") && (
                          <button
                            type="button"
                            onClick={() => onFocusTool(tc.args, tc.name)}
                            className="text-xs font-medium text-accent-link hover:underline cursor-pointer"
                          >
                            {locale === "zh" ? "在画布中定位 →" : "Locate on canvas →"}
                          </button>
                        )}
                      </div>
                    </details>
                  );
                })}
              </div>
            </li>
          ))}
        </ol>
      )}

      {costMeta && (
        <div className="flex items-center justify-between gap-2 border-t border-border-subtle pt-3 text-xs text-ink-muted">
          <span className="mc-tabular font-mono">
            {costMeta.steps} steps · {(costMeta.tokens / 1000).toFixed(1)}k tok · $
            {costMeta.costUsd.toFixed(4)}
          </span>
          {onExportOtlp && (
            <button
              type="button"
              onClick={onExportOtlp}
              className="inline-flex items-center gap-1 rounded-sm border border-border-subtle bg-surface px-2 py-1 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink-primary cursor-pointer"
            >
              <Download size={12} aria-hidden="true" />
              <span>OTLP</span>
            </button>
          )}
        </div>
      )}
    </div>
  );
}
