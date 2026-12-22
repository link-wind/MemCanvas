import { ChevronDown, RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";
import type {
  AgentModelCatalogEntry, CodingAgentId, CodingTransport, ExecutionLocation,
} from "../../../api/types";
import { Button, Input, SelectMenu, isImeComposing } from "../../../components/ui";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { useAgentThreadsStore as store } from "../../../stores/useAgentThreadsStore";
import { ExecutionLocationMenu } from "../../agents/ExecutionLocationMenu";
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
  transport: CodingTransport;
  supportsModel: boolean;
  changing: boolean;
  save: (choice: ModelChoice) => Promise<boolean>;
}

type Props = ModelProps & { picker: Picker };

export function AgentModelPopover(props: Props) {
  const { picker, zh, executor, model, reasoning_effort } = props;
  const agent = useWorkspaceStore(s => s.codingAgents.find(a => a.id === executor));
  const title = [agent?.name ?? executor, model || (zh ? "默认模型" : "Default model"), reasoning_effort]
    .filter(Boolean).join(" · ");
  const active = picker.panel === "model";
  return <>
    <button className="chat-secondary mc-model" aria-label={zh ? "Agent · 模型" : "Agent · Model"}
      title={title} aria-expanded={active} onMouseDown={e => e.preventDefault()}
      onClick={() => active ? picker.close() : picker.open("model")}>
      <span className="truncate">{title}</span><ChevronDown size={13} />
    </button>
    {active && <ModelMenu {...props} />}
  </>;
}

function ModelMenu({ sessionId, zh, running, transport, location, executor, model, reasoning_effort,
  supportsModel, changing, save, picker }: Props) {
  const client = useWorkspaceStore(s => s.client);
  const agents = useWorkspaceStore(s => s.codingAgents);
  const agent = agents.find(a => a.id === executor);
  const t = (cn: string, en: string) => zh ? cn : en;
  const [catalog, setCatalog] = useState<AgentModelCatalogEntry[]>([]);
  const [query, setQuery] = useState("");
  const [custom, setCustom] = useState(model);
  const [refresh, setRefresh] = useState<{ agent: CodingAgentId }>();
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!client?.getCodingCatalog) return;
    let current = true;
    setLoading(true);
    setFailed(false);
    const request = refresh ? client.refreshCodingCatalog(refresh.agent) : client.getCodingCatalog();
    void request.then(entries => {
      if (!current) return;
      setCatalog(prev => {
        if (!refresh || !prev.length) return entries;
        const merged = new Map(prev.map(item => [item.agent_id, item]));
        for (const item of entries) merged.set(item.agent_id, item);
        return Array.from(merged.values());
      });
    }).catch(() => {
      if (current) setFailed(true);
    }).finally(() => {
      if (current) setLoading(false);
    });
    return () => { current = false; };
  }, [client, refresh]);

  const entry = catalog.find(c => c.agent_id === executor);
  const selected = entry?.models.find(m => model ? m.id === model : m.is_default);
  const models = entry?.models.filter(m =>
    [m.id, m.label, m.description].join(" ").toLowerCase().includes(query.trim().toLowerCase()));
  const configure = store.getState().configure;
  async function commit(choice: ModelChoice, finish = true) {
    if (changing) return;
    if ((choice.executor !== executor || choice.model !== model || choice.reasoning_effort !== reasoning_effort)
        && !await save(choice)) return;
    if (finish) {
      if (picker.card.current?.querySelector(".mc-model-menu")) picker.close();
    } else {
      setQuery("");
      setCustom(choice.model);
    }
  }
  const applyCustom = () => {
    const name = custom.trim();
    void commit({ executor, model: name, reasoning_effort: name === model ? reasoning_effort : null });
  };
  const trimmedQuery = query.trim();
  const canCustom = entry?.supports_custom_model !== false;
  return <div className="mc-float mc-glass-popover mc-model-menu">
    {running && <p>{t("下一回合生效", "Applies next turn")}</p>}
    <div className="mc-row">
      <SelectMenu<CodingAgentId> ariaLabel={t("执行器", "Executor")} value={executor}
        placement="top" size="xs"
        options={agents.map(a => ({
          value: a.id, label: a.name, disabled: changing || !a.available,
          description: a.available ? t("可用", "Available") : t("不可用", "Unavailable"),
        }))}
        onSelect={id => {
          if (id !== executor) void commit({ executor: id, model: "", reasoning_effort: null }, false);
        }} />
      <button className="chat-secondary" disabled={loading} onClick={() => setRefresh({ agent: executor })}>
        <RefreshCw size={14} />{t("刷新目录", "Refresh catalog")}
      </button>
    </div>
    {loading && <p role="status">{t("正在读取模型…", "Loading models…")}</p>}
    {failed && <p role="status">{t("目录读取失败，请重试", "Catalog unavailable. Retry refresh.")}</p>}
    {entry && entry.source !== "live" && <p title={entry.error ?? undefined}>
      {entry.available ? t("精选模型列表", "Fallback models") : t("未检测到所选 Agent", "Agent unavailable")}
    </p>}
    {supportsModel && <>
      <Input autoFocus fieldSize="sm" aria-label={t("搜索模型", "Search models")}
        placeholder={t("搜索模型…", "Search models…")} value={query} onChange={e => setQuery(e.target.value)} />
      <div className="mc-models">
        {models?.map(m => <button disabled={changing} key={m.id} title={m.description ?? m.id}
          aria-pressed={m.id === selected?.id}
          onClick={() => void commit({ executor, model: m.id,
            reasoning_effort: m.id === selected?.id ? reasoning_effort : m.default_effort })}>
          <span>{m.label}</span>{m.is_default && <small>{t("默认", "Default")}</small>}
        </button>)}
        {!loading && !models?.length && (
          trimmedQuery && canCustom ? (
            <button disabled={changing} onClick={() => void commit({ executor, model: trimmedQuery, reasoning_effort: null })}>
              <span>{t(`使用自定义模型 “${trimmedQuery}”`, `Use custom model “${trimmedQuery}”`)}</span>
            </button>
          ) : (
            <p>{t("没有匹配的模型", "No matches")}</p>
          )
        )}
      </div>
      {!!selected?.efforts.length && <div className="mc-row" role="group" aria-label={t("推理力度", "Reasoning effort")}>
        <span>{t("推理力度", "Reasoning effort")}</span>
        {selected.efforts.map(effort => <button key={effort} className="chat-secondary" disabled={changing}
          aria-pressed={(reasoning_effort ?? selected.default_effort) === effort}
          onClick={() => void commit({ executor, model: selected.id, reasoning_effort: effort })}>
          {effort}
        </button>)}
      </div>}
    </>}
    <details className="mc-advanced">
      <summary>{t("高级选项", "Advanced")}</summary>
      {supportsModel && canCustom && <div className="mc-row">
        <Input fieldSize="xs" className="min-w-0 flex-1" disabled={changing}
          aria-label={t("模型", "Model")} value={custom} placeholder={t("自定义模型 ID", "Custom model ID")}
          onChange={e => setCustom(e.target.value)}
          onKeyDown={e => { if (e.key === "Enter" && !isImeComposing(e)) applyCustom(); }} />
        <Button size="xs" disabled={changing} onClick={applyCustom}>{t("应用", "Apply")}</Button>
      </div>}
      <div className="mc-row">
        {(agent?.supports_acp || agent?.supports_app_server) && <SelectMenu<CodingTransport>
          ariaLabel={t("协议", "Transport")} placement="top" value={transport} size="xs"
          onSelect={value => configure(sessionId, { transport: value })}
          options={agent.supports_app_server
            ? [{ value: "app-server", label: "App Server" }, { value: "stream-json", label: "exec" }]
            : [{ value: "stream-json", label: "stream-json" }, { value: "acp", label: "ACP" }]} />}
        <ExecutionLocationMenu value={location} onSelect={value => configure(sessionId, { location: value })} />
        <Button size="xs" onClick={() => configure(sessionId, { location: undefined, transport: "auto" })}>
          {t("恢复自动", "Reset to auto")}
        </Button>
      </div>
    </details>
  </div>;
}
