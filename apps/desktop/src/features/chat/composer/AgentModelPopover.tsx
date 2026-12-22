import { ChevronDown, RefreshCw } from "lucide-react";
import { useState } from "react";
import type {
  AgentModelCatalogEntry,
  CodingAgentId,
  CodingTransport,
  ExecutionLocation,
} from "../../../api/types";
import { Button, Input, SelectMenu, isImeComposing } from "../../../components/ui";
import { useAgentThreadsStore as store } from "../../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { ExecutionLocationMenu } from "../../agents/ExecutionLocationMenu";
import { useCodingCatalog } from "./useCatalogCache";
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
  const { picker, zh, executor, model } = props;
  const client = useWorkspaceStore((s) => s.client);
  const agent = useWorkspaceStore((s) => s.codingAgents.find((a) => a.id === executor));
  const active = picker.panel === "model";
  const { catalog } = useCodingCatalog(client, active);
  const entry = catalog.find((c) => c.agent_id === executor);
  const selected = entry?.models.find((m) => (model ? m.id === model : m.is_default));
  const displayModel = selected?.label || model || (zh ? "默认模型" : "Default model");
  const title = `${agent?.name ?? executor} · ${displayModel}`;
  return (
    <>
      <button
        type="button"
        className="chat-secondary mc-model"
        aria-label={zh ? "Agent · 模型" : "Agent · Model"}
        title={title}
        aria-expanded={active}
        onMouseDown={(e) => e.preventDefault()}
        onClick={() => (active ? picker.close() : picker.open("model"))}
      >
        <span className="truncate">{title}</span>
        <ChevronDown size={13} />
      </button>
      {active && <ModelMenu {...props} />}
    </>
  );
}

function ModelMenu({
  sessionId,
  zh,
  running,
  transport,
  location,
  executor,
  model,
  reasoning_effort,
  supportsModel,
  changing,
  save,
  picker,
}: Props) {
  const client = useWorkspaceStore((s) => s.client);
  const agents = useWorkspaceStore((s) => s.codingAgents);
  const agent = agents.find((a) => a.id === executor);
  const t = (cn: string, en: string) => (zh ? cn : en);
  const { catalog, loading, failed, refresh } = useCodingCatalog(client, true);
  const [query, setQuery] = useState("");
  const [custom, setCustom] = useState(model);

  const entry = catalog.find((c) => c.agent_id === executor);
  const selected = entry?.models.find((m) => (model ? m.id === model : m.is_default));
  const configure = store.getState().configure;

  async function commit(choice: ModelChoice, finish = true) {
    if (changing) return;
    if (
      (choice.executor !== executor ||
        choice.model !== model ||
        choice.reasoning_effort !== reasoning_effort) &&
      !(await save(choice))
    ) {
      return;
    }
    if (finish) {
      if (picker.card.current?.querySelector(".mc-model-menu")) picker.close();
    } else {
      setQuery("");
      setCustom(choice.model);
    }
  }

  const applyCustom = () => {
    const name = custom.trim();
    void commit({
      executor,
      model: name,
      reasoning_effort: name === model ? reasoning_effort : null,
    });
  };

  const trimmedQuery = query.trim();
  const q = trimmedQuery.toLowerCase();
  const canCustom = entry?.supports_custom_model !== false;

  // Order available CLI catalogs with the active executor first for cross-CLI unified search.
  const orderedEntries: AgentModelCatalogEntry[] = catalog
    .filter((c) => c.agent_id === executor || c.available)
    .sort((a, b) => {
      if (a.agent_id === executor) return -1;
      if (b.agent_id === executor) return 1;
      const ai = agents.findIndex((item) => item.id === a.agent_id);
      const bi = agents.findIndex((item) => item.id === b.agent_id);
      return (ai === -1 ? 99 : ai) - (bi === -1 ? 99 : bi);
    });

  const groups = orderedEntries
    .map((groupEntry) => {
      const info = agents.find((a) => a.id === groupEntry.agent_id);
      const agentName = info?.name ?? groupEntry.agent_id;
      const models = groupEntry.models.filter(
        (m) =>
          !q ||
          [agentName, groupEntry.agent_id, m.id, m.label, m.description]
            .join(" ")
            .toLowerCase()
            .includes(q),
      );
      return { entry: groupEntry, agentName, models };
    })
    .filter((g) => g.models.length > 0);

  const hasMatches = groups.length > 0;

  return (
    <div className="mc-float mc-glass-popover mc-model-menu">
      {running && <p>{t("下一回合生效", "Applies next turn")}</p>}
      {supportsModel && (
        <>
          <div className="mc-row mc-model-search">
            <Input
              autoFocus
              fieldSize="sm"
              className="min-w-0 flex-1"
              aria-label={t("搜索模型", "Search models")}
              placeholder={t("搜索模型或 Agent…", "Search models or agents…")}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <button
              type="button"
              className="chat-secondary mc-icon-btn"
              aria-label={t("刷新目录", "Refresh catalog")}
              title={t("刷新目录", "Refresh catalog")}
              disabled={loading}
              onClick={() => void refresh(executor)}
            >
              <RefreshCw size={14} />
            </button>
          </div>
          {loading && <p role="status">{t("正在读取模型…", "Loading models…")}</p>}
          {failed && (
            <p role="status">{t("目录读取失败，请重试", "Catalog unavailable. Retry refresh.")}</p>
          )}
          <div className="mc-models">
            {groups.map(({ entry: groupEntry, agentName, models }) => (
              <div key={groupEntry.agent_id} className="mc-model-group">
                <div className="mc-model-group-head">
                  <span>{agentName}</span>
                  {groupEntry.source !== "live" && (
                    <small title={groupEntry.error ?? undefined}>
                      {groupEntry.available ? t("精选", "Curated") : t("未检测到", "Unavailable")}
                    </small>
                  )}
                </div>
                {models.map((m) => {
                  const isActive = groupEntry.agent_id === executor && m.id === selected?.id;
                  return (
                    <button
                      type="button"
                      disabled={changing}
                      key={`${groupEntry.agent_id}:${m.id}`}
                      title={m.description ?? m.id}
                      aria-pressed={isActive}
                      onClick={() =>
                        void commit({
                          executor: groupEntry.agent_id,
                          model: m.id,
                          reasoning_effort: isActive ? reasoning_effort : m.default_effort,
                        })
                      }
                    >
                      <span>{m.label}</span>
                      {m.is_default && <small>{t("默认", "Default")}</small>}
                    </button>
                  );
                })}
              </div>
            ))}
            {!loading && !hasMatches &&
              (trimmedQuery && canCustom ? (
                <button
                  type="button"
                  disabled={changing}
                  onClick={() =>
                    void commit({ executor, model: trimmedQuery, reasoning_effort: null })
                  }
                >
                  <span>
                    {t(
                      `使用自定义模型 “${trimmedQuery}”`,
                      `Use custom model “${trimmedQuery}”`,
                    )}
                  </span>
                </button>
              ) : (
                <p>{t("没有匹配的模型", "No matches")}</p>
              ))}
          </div>
        </>
      )}
      <details className="mc-advanced">
        <summary>{t("高级选项", "Advanced")}</summary>
        <div className="mc-row">
          <SelectMenu<CodingAgentId>
            ariaLabel={t("执行器", "Executor")}
            value={executor}
            placement="top"
            size="xs"
            options={agents.map((a) => ({
              value: a.id,
              label: a.name,
              disabled: changing || !a.available,
              description: a.available ? t("可用", "Available") : t("不可用", "Unavailable"),
            }))}
            onSelect={(id) => {
              if (id !== executor) {
                void commit({ executor: id, model: "", reasoning_effort: null }, false);
              }
            }}
          />
        </div>
        {supportsModel && canCustom && (
          <div className="mc-row">
            <Input
              fieldSize="xs"
              className="min-w-0 flex-1"
              disabled={changing}
              aria-label={t("模型", "Model")}
              value={custom}
              placeholder={t("自定义模型 ID", "Custom model ID")}
              onChange={(e) => setCustom(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !isImeComposing(e)) applyCustom();
              }}
            />
            <Button size="xs" disabled={changing} onClick={applyCustom}>
              {t("应用", "Apply")}
            </Button>
          </div>
        )}
        <div className="mc-row">
          {(agent?.supports_acp || agent?.supports_app_server) && (
            <SelectMenu<CodingTransport>
              ariaLabel={t("协议", "Transport")}
              placement="top"
              value={transport}
              size="xs"
              onSelect={(value) => configure(sessionId, { transport: value })}
              options={
                agent.supports_app_server
                  ? [
                      { value: "app-server", label: "App Server" },
                      { value: "stream-json", label: "exec" },
                    ]
                  : [
                      { value: "stream-json", label: "stream-json" },
                      { value: "acp", label: "ACP" },
                    ]
              }
            />
          )}
          <ExecutionLocationMenu
            value={location}
            onSelect={(value) => configure(sessionId, { location: value })}
          />
          <Button
            size="xs"
            onClick={() => configure(sessionId, { location: undefined, transport: "auto" })}
          >
            {t("恢复自动", "Reset to auto")}
          </Button>
        </div>
      </details>
    </div>
  );
}
