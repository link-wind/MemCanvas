import { ChevronRight, Plus, RefreshCw, Search } from "lucide-react";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { toast } from "sonner";
import type { ForgottenMemory, MemoryCategory, MemoryItem, MemoryItems } from "../../api/types";
import { isImeComposing } from "../../components/ui";
import { scope } from "../../runtime/runRegistry";
import { runtimeSync } from "../../runtime/runtimeSync";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { reportError } from "../agents/dispatch";
import { RepoLink } from "../chat/RepoLink";
import { MemoryTidyDrawer } from "./MemoryTidyDrawer";
import { MemorySalvageDrawer } from "./MemorySalvageDrawer";
import { categories, categoryName, forgetMemory, memoryChanged } from "./memoryMutations";

const kinds = Object.keys(categories) as MemoryCategory[];
type Filter = "all" | MemoryCategory | "drift";
type Draft = Pick<MemoryItem, "id" | "title" | "content" | "category">;

function relativeDate(date: string, zh: boolean) {
  const minutes = Math.max(0, Math.floor((Date.now() - Date.parse(date)) / 60000));
  if (!Number.isFinite(minutes)) return "";
  if (minutes < 1) return zh ? "刚刚" : "Just now";
  const fmt = new Intl.RelativeTimeFormat(zh ? "zh" : "en", { numeric: "auto" });
  if (minutes < 60) return fmt.format(-minutes, "minute");
  if (minutes < 1440) return fmt.format(-Math.floor(minutes / 60), "hour");
  return fmt.format(-Math.floor(minutes / 1440), "day");
}

export function ProjectMemoryListView({ canvasId, zh }: { canvasId: string; zh: boolean }) {
  const t = (cn: string, en: string) => zh ? cn : en;
  const client = useWorkspaceStore(s => s.client);
  const highlight = useWorkspaceStore(s => s.memoryHighlight);
  const target = useRef<HTMLElement>(null);
  const [data, setData] = useState<MemoryItems>();
  const [removed, setRemoved] = useState<ForgottenMemory[]>([]);
  const [expanded, setExpanded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [revision, refresh] = useState(0);
  const [text, setText] = useState("");
  const [category, setCategory] = useState<MemoryCategory>("decision");
  const [draft, setDraft] = useState<Draft>();
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>("all");

  useEffect(() => runtimeSync.onHome(canvasId, () => refresh(n => n + 1)), [canvasId]);
  useEffect(() => {
    if (!client) return;
    let live = true;
    setLoading(true);
    Promise.all([
      client.listMemoryItems(canvasId),
      expanded ? client.listForgottenMemories(canvasId) : Promise.resolve([]),
    ]).then(([next, forgotten]) => {
      if (!live) return;
      setData(next);
      setRemoved(forgotten);
      setFailed(false);
      if (!next.forgotten_count) setExpanded(false);
      if (!next.items.some(n => n.drifted)) setFilter(f => f === "drift" ? "all" : f);
    }).catch(() => {
      if (live) setFailed(true);
    }).finally(() => {
      if (live) setLoading(false);
    });
    return () => { live = false; };
  }, [canvasId, client, expanded, revision]);

  useEffect(() => {
    if (highlight && target.current) target.current.scrollIntoView?.({ block: "nearest" });
  }, [highlight, data?.canvas_id]);

  async function save(change: () => Promise<unknown>, done?: () => void) {
    if (!client || busy) return;
    const { current } = scope();
    setBusy(true);
    try {
      await change();
      if (current()) done?.();
    } catch (error) {
      if (current()) reportError(error);
    } finally {
      if (current()) setBusy(false);
    }
  }

  function add() {
    if (!text.trim()) return;
    void save(() => client!.addMemoryItem(canvasId, { content: text.trim(), category }), () => {
      setText("");
      setFilter("all");
      setQuery("");
      memoryChanged(canvasId);
    });
  }

  function edit() {
    if (!draft?.content.trim() || !draft.title.trim()) return;
    const { id, ...body } = draft;
    const previous = data?.items.find(row => row.id === id);
    if (previous && previous.title === previous.content && previous.title === body.title) {
      body.title = body.content.trim().split("\n")[0].slice(0, 80);
    }
    void save(() => client!.updateMemoryItem(canvasId, id, body), () => {
      setDraft(undefined);
      memoryChanged(canvasId);
    });
  }

  function keys(e: KeyboardEvent, submit: () => void, cancel: () => void) {
    if (isImeComposing(e)) return;
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      cancel();
    } else if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  }

  function picker(value: MemoryCategory, change: (category: MemoryCategory) => void) {
    return (
      <select aria-label={t("记忆分类", "Memory category")} value={value} disabled={busy}
        onChange={e => change(e.target.value as MemoryCategory)}>
        {kinds.map(k => <option key={k} value={k}>{categoryName(k, zh)}</option>)}
      </select>
    );
  }

  const items = data?.items ?? [];
  const driftCount = items.filter(n => n.drifted).length;
  const visible = items.filter(n =>
    (filter === "all" || (filter === "drift" ? n.drifted : n.category === filter)) &&
    [n.title, n.content, ...n.source_refs].join(" ").toLowerCase().includes(query.trim().toLowerCase()),
  );
  const chip = (key: Filter, label: string) => (
    <button type="button" key={key} aria-pressed={filter === key} onClick={() => setFilter(key)}
      className={key === "drift" ? "memory-drift" : undefined}>{label}</button>
  );
  const saveLabel = t("保存", "Save");
  const searchLabel = t("搜索项目记忆", "Search project memory");
  const refreshLabel = t("刷新代码漂移", "Refresh code drift");
  const forgotten = data?.forgotten_count ?? 0;
  return (
    <section className="memory-scroll" aria-label={t("项目记忆清单", "Project memory list")}>
      <div className="memory-list">
        <div className="memory-bar">
          <Plus size={16} aria-hidden />
          <input aria-label={t("添加项目记忆", "Add project memory")} value={text} readOnly={busy}
            placeholder={t("记住一条项目决策、约束或约定…", "Remember a decision, constraint or convention…")}
            onChange={e => setText(e.target.value)} onKeyDown={e => keys(e, add, () => setText(""))} />
          {picker(category, setCategory)}
          {text.trim() && <button className="desk-primary" disabled={busy} onClick={add}>{saveLabel}</button>}
        </div>
        <div className="memory-tools">
          <label className="memory-bar">
            <Search size={14} aria-hidden />
            <input type="search" aria-label={searchLabel} placeholder={searchLabel} value={query}
              onChange={e => setQuery(e.target.value)} />
          </label>
          <button type="button" className="desk-icon" aria-label={refreshLabel} title={refreshLabel}
            disabled={loading} onClick={() => refresh(n => n + 1)}>
            <RefreshCw size={14} className={loading ? "motion-safe:animate-spin" : ""} />
          </button>
        </div>
        <div className="memory-filters">
          {chip("all", t("全部", "All"))}
          {kinds.map(k => chip(k, k === "architecture" ? t("架构/模块", "Architecture / modules") : categoryName(k, zh)))}
          {driftCount > 0 && chip("drift", t("代码漂移", "Code drift") + " " + driftCount)}
        </div>
        {client && data?.canvas_id === canvasId && <div key={canvasId} className="memory-tools">
          <MemoryTidyDrawer canvasId={canvasId} revision={revision} zh={zh} client={client} />
          <MemorySalvageDrawer canvasId={canvasId} revision={revision} zh={zh} client={client} />
        </div>}
        {failed && <p role="alert">{t("加载失败，请刷新重试。", "Could not load memories. Refresh to retry.")}</p>}
        {!failed && !visible.length && <p className="desk-note" role="status">
          {loading ? t("正在加载…", "Loading…") : items.length ? t("没有匹配的记忆", "No matches")
            : t("暂无项目记忆。对话中确定的决策与约定会显示在这里。", "Decisions and conventions from chat will appear here.")}
        </p>}
        {visible.length > 0 && <div className="memory-inset">
          {visible.map(row => (
            <article key={row.id} ref={row.id === highlight ? target : undefined}
              data-highlight={row.id === highlight}>
              {draft?.id === row.id ? (
                <div className="memory-edit" onKeyDown={e => {
                  if (e.target instanceof HTMLSelectElement) return;
                  keys(e, edit, () => setDraft(undefined));
                }}>
                  <input value={draft.title} disabled={busy} aria-label={t("标题", "Title")}
                    onChange={e => setDraft({ ...draft, title: e.target.value })} />
                  <textarea autoFocus rows={3} value={draft.content} disabled={busy} aria-label={t("内容", "Content")}
                    onChange={e => setDraft({ ...draft, content: e.target.value })} />
                  <div className="memory-tools">
                    {picker(draft.category, category => setDraft({ ...draft, category }))}
                    <button className="desk-link ml-auto" disabled={busy} onClick={() => setDraft(undefined)}>
                      {t("取消", "Cancel")}
                    </button>
                    <button className="desk-primary" disabled={busy || !draft.title.trim() || !draft.content.trim()}
                      onClick={edit}>{saveLabel}</button>
                  </div>
                </div>
              ) : (
                <>
                  <h3><span className="memory-category">{categoryName(row.category, zh)}</span>{row.title}</h3>
                  {row.content !== row.title && <p>{row.content}</p>}
                  {!!row.source_refs.length && <div className="memory-refs">
                    {row.source_refs.map(path => <span key={path}><RepoLink value={path} /></span>)}
                  </div>}
                  {row.drifted && <div className="memory-drift">
                    {t("代码漂移", "Code drift")} · {row.drifted_files.join(", ")}
                  </div>}
                  <div className="memory-tools">
                    <span>{row.auto_captured ? t("自动沉淀", "Automatic") :
                      row.provenance === "code_analysis" ? t("代码分析", "Code analysis") : t("手动添加", "Manual")}
                      {" · "}<time dateTime={row.updated_at}>{relativeDate(row.updated_at, zh)}</time>
                    </span>
                    <div className="memory-actions">
                      <button disabled={busy} onClick={() => setDraft({
                        id: row.id, category: row.category, title: row.title, content: row.content,
                      })}>{t("编辑", "Edit")}</button>
                      <button onClick={() => useWorkspaceStore.getState().focusCanvasNode(row.id, canvasId)}>
                        {t("图谱查看", "Show in graph")}
                      </button>
                      <button disabled={busy} onClick={() => void save(() =>
                        forgetMemory(canvasId, row.id, row.source_run_id, zh))}>{t("忘记", "Forget")}</button>
                    </div>
                  </div>
                </>
              )}
            </article>
          ))}
        </div>}
        {forgotten > 0 && <>
          <button className="chat-line" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            {zh ? `已忘记 ${forgotten} 条（已屏蔽自动回写）` : `${forgotten} forgotten · automatic re-add blocked`}
            <ChevronRight size={13} aria-hidden />
          </button>
          {expanded && <div className="memory-inset">
            {removed.map(row => <article key={row.id}>
              <h3>{row.title}</h3>
              {row.content !== row.title && <p>{row.content}</p>}
              <button className="desk-link" disabled={busy} onClick={() => void save(
                () => client!.restoreForgottenMemory(canvasId, row.id),
                () => {
                  toast.dismiss(row.id);
                  memoryChanged(canvasId, row.source_run_id);
                },
              )}>{t("恢复", "Restore")}</button>
            </article>)}
          </div>}
        </>}
      </div>
    </section>
  );
}
