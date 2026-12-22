import { Asterisk, Check, ChevronDown, ChevronRight, CodeXml, Orbit, RefreshCw, Sparkles, Terminal } from "lucide-react";
import { useRef, useState } from "react";
import type { AgentModelCatalogEntry, AgentModelOption, CodingAgentId, ExecutionLocation } from "../../../api/types";
import { isImeComposing } from "../../../components/ui";
import { useModalStore } from "../../../stores/useModalStore";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { resolveModel } from "../../modelCatalog";
import { useAgentCatalogEntry, useCatalogStore, useCodingCatalog } from "./useCatalogCache";
import type { Picker } from "./usePickerFocusReturn";

export interface ModelChoice {
  executor: CodingAgentId;
  model: string;
  reasoning_effort: string | null;
}

export interface ModelProps extends ModelChoice {
  sessionId: string;
  zh: boolean;
  running: boolean;
  location: ExecutionLocation;
  supportsModel: boolean;
  changing: boolean;
  save: (choice: ModelChoice) => Promise<boolean>;
}

type Props = ModelProps & { picker: Picker };
const icons = { codex: CodeXml, claude: Asterisk, gemini: Sparkles, agy: Orbit, custom: Terminal, dsh: Terminal };
const names = { codex: "Codex", claude: "Claude", gemini: "Gemini", agy: "Antigravity", custom: "Custom", dsh: "DSH" };

function defaultName(entry?: AgentModelCatalogEntry) {
  return resolveModel(entry)?.label || (entry?.configured_model !== "default" && entry?.configured_model) || "";
}

export function AgentModelPopover(props: Props) {
  const { picker, zh, executor, model } = props;
  const agent = useWorkspaceStore((s) => s.codingAgents.find((a) => a.id === executor));
  const active = picker.panel === "model";
  const entry = useAgentCatalogEntry(executor);
  const cold = useCatalogStore((s) => !s.loaded && s.busy > 0);
  const loading = entry ? entry.status === "loading" && !entry.models.length : cold;
  const unavailable = (agent?.available ?? entry?.available) === false;
  const label = model ? resolveModel(entry, model)?.label || model : defaultName(entry);
  const text = unavailable ? names[executor] + (zh ? " 不可用" : " unavailable")
    : model ? label : loading ? (zh ? "加载模型…" : "Loading…")
    : label ? label + (zh ? " · 默认" : " · Default") : zh ? "CLI 默认" : "CLI default";
  const title = [
    zh ? "选择模型" : "Select model", agent?.name ?? names[executor], label || text,
    !model && (zh ? "跟随 CLI 默认" : "following CLI default"),
    unavailable && label && text,
  ].filter(Boolean).join(zh ? "，" : ", ");
  const Icon = icons[executor];
  return (
    <>
      <button type="button" className="chat-secondary mc-model" aria-label={title} title={title}
        aria-expanded={active} onMouseDown={(e) => e.preventDefault()}
        onClick={() => active ? picker.close() : picker.open("model")}>
        <Icon size={14} aria-hidden="true" />
        <span className="truncate">{text}</span>
        <ChevronDown size={13} aria-hidden="true" />
      </button>
      {active && <ModelMenu {...props} />}
    </>
  );
}

function ModelMenu({ zh, running, executor, model, reasoning_effort, changing, save, picker }: Props) {
  const client = useWorkspaceStore((s) => s.client);
  const agents = useWorkspaceStore((s) => s.codingAgents);
  const t = (cn: string, en: string) => zh ? cn : en;
  const [browsed, browse] = useState(executor);
  const [query, setQuery] = useState("");
  const [expanded, expand] = useState(false);
  const search = useRef<HTMLInputElement>(null);
  const { catalog, loading, failed, refresh } = useCodingCatalog(client, { agent: browsed, waitMs: 2500 });
  const entry = catalog.find((c) => c.agent_id === browsed);
  const busy = loading || entry?.status === "loading";
  const rail = new Set([
    ...agents.filter(a => a.available).map(a => a.id),
    ...catalog.filter(c => c.available).map(c => c.agent_id),
    executor,
  ]);
  const name = (id: CodingAgentId) => agents.find(a => a.id === id)?.name ?? names[id];
  const trimmed = query.trim();
  const q = trimmed.toLowerCase();
  const matches = (m: AgentModelOption) =>
    [m.id, m.label, m.detail, m.description].join(" ").toLowerCase().includes(q);
  const models = entry?.models ?? [];
  const current = executor === browsed ? model : undefined;
  const custom = trimmed && entry?.supports_custom_model !== false && !models.some(m => m.id === trimmed);
  const legacy = models.filter(m => m.is_legacy && m.id !== current);
  const visible = models.filter(m => q ? matches(m) : !m.is_legacy);
  const activeLegacy = models.find(m => m.is_legacy && m.id === current);
  const historical = current && !models.some(m => m.id === current);

  async function commit(id: string) {
    if (changing) return;
    if (id !== current) {
      const next = resolveModel(entry, id);
      const effort = reasoning_effort && next?.efforts.includes(reasoning_effort) ? reasoning_effort : null;
      if (!await save({ executor: browsed, model: id, reasoning_effort: effort })) return;
    }
    if (search.current) picker.close();
  }

  function row(id: string, label: string, detail?: string | null) {
    return (
      <button key={id} type="button" disabled={changing} aria-pressed={id === current}
        title={detail ? label + " · " + detail : id || label} onClick={() => void commit(id)}>
        <span>{label}</span>
        {detail && <small>{detail}</small>}
        {id === current && <Check size={14} aria-hidden="true" />}
      </button>
    );
  }

  return (
    <div className="mc-float mc-glass-popover mc-model-menu">
      <div className="mc-agent-rail" role="group" aria-label="Agents">
        {[...rail].map(id => {
          const Icon = icons[id];
          const hit = catalog.find(c => c.agent_id === id)?.models.some(matches);
          return (
            <button type="button" key={id} title={name(id)} aria-label={name(id)}
              aria-pressed={id === browsed} data-dim={!!q && !hit}
              onClick={() => { browse(id); expand(false); search.current?.focus(); }}>
              <Icon size={17} aria-hidden="true" />
            </button>
          );
        })}
      </div>
      <div className="mc-model-pane">
        <div className="mc-model-search">
          <input ref={search} autoFocus aria-label={t("搜索模型", "Search models")}
            placeholder={t("搜索模型或输入模型 ID…", "Search models or enter ID…")}
            value={query} onChange={e => setQuery(e.target.value)}
            onKeyDown={e => {
              if (e.key !== "Enter" || isImeComposing(e) || !trimmed) return;
              e.preventDefault();
              if (models.some(m => m.id === trimmed) || (custom && !visible.length)) void commit(trimmed);
            }} />
          <button type="button" aria-label={t("刷新目录", "Refresh catalog")}
            title={t("刷新目录", "Refresh catalog")} disabled={loading} onClick={() => void refresh(browsed)}>
            <RefreshCw size={14} aria-hidden="true" className={busy ? "motion-safe:animate-spin" : ""} />
          </button>
        </div>
        <div className="mc-models" key={browsed}>
          {running && <p>{t("下一回合生效", "Applies next turn")}</p>}
          <CatalogStatus entry={entry} failed={failed} loading={busy} name={name(browsed)}
            retry={() => void refresh(browsed)} zh={zh} />
          {row("", t("跟随 CLI 默认", "Follow CLI default"), defaultName(entry))}
          {historical && row(current, current)}
          {activeLegacy && !visible.includes(activeLegacy) && row(activeLegacy.id, activeLegacy.label, activeLegacy.detail)}
          {visible.map(m => row(m.id, m.label, m.detail))}
          {!q && legacy.length > 0 && (
            <>
              <button className="mc-legacy" type="button" aria-expanded={expanded} onClick={() => expand(!expanded)}>
                {expanded ? t("收起旧模型", "Fewer models") : t("更多模型", "More models") + " (" + legacy.length + ")"}
                {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
              </button>
              {expanded && legacy.map(m => row(m.id, m.label, m.detail))}
            </>
          )}
          {custom && (
            <button type="button" disabled={changing} onClick={() => void commit(trimmed)}>
              {t("使用自定义模型", "Use custom model")} “{trimmed}”
            </button>
          )}
          {q && !visible.length && !custom && <p>{t("没有匹配的模型", "No matches")}</p>}
        </div>
        <button className="mc-manage" type="button" onClick={() => {
          picker.close();
          useModalStore.getState().openSettingsModal("coding", browsed);
        }}>{t("管理本机 Agent…", "Manage local agents…")}</button>
      </div>
    </div>
  );
}

function CatalogStatus({ entry, name, failed, loading, retry, zh }: {
  entry?: AgentModelCatalogEntry;
  name: string;
  failed: boolean;
  loading: boolean;
  retry: () => void;
  zh: boolean;
}) {
  const t = (cn: string, en: string) => zh ? cn : en;
  const signedOut = entry?.status === "signed_out";
  const commands: Partial<Record<CodingAgentId, string>> = {
    codex: "codex login", claude: "claude auth login", gemini: "gemini",
  };
  const command = entry && commands[entry.agent_id];
  if (entry?.error === "session_required") return <p role="status">{t(
    "首次发送对话后自动同步模型目录，当前可直接按 CLI 默认或自定义 ID 发送",
    "Models sync after your first message. Use the CLI default or a custom ID now.",
  )}</p>;
  if (entry?.error === "override_blocked") return <p role="status">{t(
    "工作区自定义 CLI 路径不会自动探测目录，可直接按默认或自定义 ID 发送",
    "Workspace CLI overrides skip discovery. Use the CLI default or a custom ID.",
  )}</p>;
  if (signedOut || failed || entry?.status === "error" || (entry?.stale && !loading)) {
    return (
      <div className="mc-catalog-status" role="status">
        <span>{signedOut ? t("未登录 ", "Signed out of ") + name
          : entry?.models.length ? t("目录可能已过期", "Catalog may be stale")
          : t("目录读取失败", "Catalog unavailable")}
          {signedOut && command && <code>{command}</code>}
        </span>
        <button type="button" onClick={retry}>{signedOut ? t("重新检查", "Check again") : t("重试", "Retry")}</button>
      </div>
    );
  }
  if (loading && !entry?.models.length) return (
    <div className="mc-skeleton" role="status" aria-label={t("加载模型…", "Loading…")}>
      <i /><i /><i />
    </div>
  );
  return null;
}
