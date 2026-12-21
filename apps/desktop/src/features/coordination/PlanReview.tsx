import { ChevronRight, GitBranch, GitFork, ShieldCheck } from "lucide-react";
import type { DraftPlanItemInput as Item } from "../../api/types";

export function describeItem(item: Item) {
  return item.title.trim() || item.prompt.split("\n")[0].trim().slice(0, 80) || item.item_key;
}

export function writePaths(scope: Item["allowed_scope"]): string[] {
  const paths = Array.isArray(scope) ? scope : scope.paths ?? scope.write_paths;
  return Array.isArray(paths) ? paths.map(String) : [];
}

// The server validates the full graph and permissions on save. Prevent creating
// a cycle through the picker, but allow removing a bad edge in an imported plan.
export function wouldCycle(items: Item[], item: Item, dependency: Item) {
  const edges = new Map(items.map(i => [i.item_key, i.depends_on]));
  const visited = new Set<string>();
  const frontier = [dependency.item_key];
  while (frontier.length) {
    const key = frontier.pop()!;
    if (key === item.item_key) return true;
    if (visited.has(key)) continue;
    visited.add(key);
    frontier.push(...(edges.get(key) ?? []));
  }
  return false;
}

export function Dependencies({ items, item, zh, change }: {
  items: Item[]; item: Item; zh: boolean; change: (dependencies: string[]) => void;
}) {
  const others = items.filter(i => i !== item);
  const missing = item.depends_on.filter(k => !others.some(i => i.item_key === k));
  if (!others.length && !missing.length) return null;
  return <fieldset className="coord-dependencies">
    <legend>{zh ? "等待以下分工验收" : "Wait for verification"}</legend>
    {others.map((dep, i) => {
      const checked = item.depends_on.includes(dep.item_key);
      const cycle = wouldCycle(items, item, dep);
      return <label key={i}>
        <input type="checkbox" checked={checked} disabled={!checked && (!dep.item_key || cycle)}
          onChange={() => change(checked ? item.depends_on.filter(k => k !== dep.item_key)
            : [...item.depends_on, dep.item_key])} />
        {describeItem(dep)} <small>{dep.item_key}</small>
        {cycle && <small>{zh ? "循环依赖" : "Circular dependency"}</small>}
      </label>;
    })}
    {missing.map(key => <label key={key}>
      <input type="checkbox" checked onChange={() => change(item.depends_on.filter(k => k !== key))} />
      {zh ? "找不到分工" : "Missing assignment"} · {key}
    </label>)}
  </fieldset>;
}

export function PlanItemSummary({ item, items, zh }: { item: Item; items: Item[]; zh: boolean }) {
  const t = (cn: string, en: string) => zh ? cn : en;
  const readOnly = item.permission_mode === "read-only";
  const paths = writePaths(item.allowed_scope);
  const outputs = Array.isArray(item.expected_handoff) ? item.expected_handoff.filter(Boolean).join(" · ")
    : Object.keys(item.expected_handoff).length ? JSON.stringify(item.expected_handoff) : "";
  const dependencies = item.depends_on.map(key => {
    const upstream = items.find(i => i.item_key === key);
    return upstream ? describeItem(upstream) : key;
  });
  return <summary className="coord-plan-summary">
    <span><ChevronRight size={14} /><strong>{describeItem(item) || t("未命名分工", "Untitled")}</strong>
      <small>{[item.role, item.executor === "builtin" ? item.provider : item.executor].filter(Boolean).join(" · ")}</small></span>
    <span>{item.model || t("执行器默认模型", "Executor default")} · {item.execution_location === "worktree"
      ? t("独立工作树", "Worktree") : t("当前目录", "Current directory")} · {readOnly ? t("只读", "Read only")
      : item.permission_mode === "ask" ? t("逐次询问", "Ask") : t("自动执行", "Auto")}</span>
    {!readOnly && <span>{t("写入范围", "Write scope")} · {paths.join(", ") || t("未限定路径", "No path limit")}</span>}
    {dependencies.length > 0 && <span><GitFork size={13}/>{t("等待验收", "After")} · {dependencies.join("、")}</span>}
    <span>{t("交付", "Deliver")} · {outputs || item.prompt || t("待补充", "Not specified")}</span>
    {!!item.acceptance_criteria.length && <span><ShieldCheck size={13}/>{item.acceptance_criteria.join(" · ")}</span>}
  </summary>;
}

export function PlanOverview({ items, ready, zh }: { items: Item[]; ready: string[]; zh: boolean }) {
  const trees = items.filter(i => i.execution_location === "worktree").length;
  const first = items.filter(i => ready.includes(i.item_key)).map(describeItem);
  return <div className="coord-plan-overview">
    <GitBranch size={15}/>
    <span>{zh ? `${items.length} 项分工 · ${trees} 项使用独立工作树`
      : `${items.length} assignments · ${trees} using worktrees`}
      {!!first.length && <> · {zh ? "首批" : "First batch"} {first.join("、")}</>}
    </span>
  </div>;
}
