import {
  Asterisk,
  Check,
  ChevronDown,
  ChevronRight,
  CodeXml,
  Orbit,
  RefreshCw,
  Sparkles,
  Terminal,
} from "lucide-react";
import { CatalogStatus } from "./CatalogStatus";
import { ComposerPopover } from "./ComposerPopover";
import { defaultEffort, EffortSlider, effortLabel, effortStops } from "./EffortSlider";
import { RuntimeSettingsPanel } from "./RuntimeSettingsPanel";
import { useEffect, useId, useRef, useState } from "react";
import type {
  AgentModelOption,
  CodingAgentId,
  ExecutionLocation,
} from "../../../api/types";
import { isImeComposing } from "../../../components/ui";
import { useModalStore } from "../../../stores/useModalStore";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { rememberedModel, resolveModel } from "../../modelCatalog";
import { useAgentCatalogEntry, useCatalogStore, useCodingCatalog } from "./useCatalogCache";
import type { Picker } from "./usePickerFocusReturn";

export interface ModelChoice {
  executor: CodingAgentId;
  provider_instance_id?: string;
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
const agentOrder: CodingAgentId[] = ["codex", "claude", "agy", "gemini", "dsh", "custom"];
const icons = { codex: CodeXml, claude: Asterisk, gemini: Sparkles, agy: Orbit, custom: Terminal, dsh: Terminal };
const names = {
  codex: "Codex",
  claude: "Claude Code",
  gemini: "Gemini CLI",
  agy: "Antigravity",
  custom: "Custom",
  dsh: "DSH",
};

export function ModelEffortSwitcher(props: Props) {
  const { picker, zh, executor, model } = props;
  const agent = useWorkspaceStore((s) => s.codingAgents.find((a) => a.id === executor));
  const active = picker.panel === "model" || picker.panel === "effort" || picker.panel === "runtime";
  const instance = props.provider_instance_id ?? executor;
  const entry = useAgentCatalogEntry(executor, instance);
  const profiles = useCatalogStore(s => s.instances).filter(i => i.driver_id === executor);
  const account = profiles.length > 1 || instance !== executor
    ? instance === executor ? (zh ? "系统默认" : "Default") : profiles.find(i => i.id === instance)?.label ?? instance
    : "";
  const cold = useCatalogStore((s) => !s.loaded && s.busy > 0);
  const loading = entry ? entry.status === "loading" && !entry.models.length : cold;
  const unavailable = (agent?.available ?? entry?.available) === false;
  const remembered = useWorkspaceStore(s => s.lastUsedModels[executor]);
  const activeModel = model || rememberedModel(entry, remembered);
  const selected = resolveModel(entry, activeModel);
  const label = selected?.label || activeModel;
  const text = unavailable
    ? names[executor] + (zh ? " 不可用" : " unavailable")
    : label || (loading ? (zh ? "加载模型…" : "Loading…") : names[executor]);
  const effort =
    props.supportsModel && selected?.efforts.length
      ? effortLabel(props.reasoning_effort ?? defaultEffort(entry, selected) ?? "", zh)
      : "";
  const title = [
    zh ? "选择模型" : "Select model",
    agent?.name ?? names[executor],
    account,
    label || text,
    effort && (zh ? "思考深度 " : "Reasoning ") + effort,
    unavailable && label && text,
  ]
    .filter(Boolean)
    .join(zh ? "，" : ", ");
  const Icon = icons[executor];
  return (
    <>
      <button
        type="button"
        className="chat-secondary mc-model"
        aria-label={title}
        title={title}
        aria-expanded={active}
        onMouseDown={(e) => e.preventDefault()}
        onClick={() => (active ? picker.close() : picker.open("model"))}
      >
        <Icon size={14} aria-hidden="true" />
        <span className="truncate">
          {account && account + " · "}{text}
          {effort && " · " + effort}
        </span>
        <ChevronDown size={13} aria-hidden="true" />
      </button>
      {active && (
        <ComposerPopover
          picker={picker}
          className={picker.panel === "runtime" ? "mc-runtime-popup" : "mc-model-menu"}
        >
          {picker.panel === "runtime" ? (
            <RuntimeSettingsPanel {...props} back={() => picker.open("model")} />
          ) : (
            <ModelMenu {...props} />
          )}
        </ComposerPopover>
      )}
    </>
  );
}

function ModelMenu(props: Props) {
  const { zh, running, executor, model, reasoning_effort, changing, save, picker } = props;
  const lastModels = useWorkspaceStore(s => s.lastUsedModels);
  const lastEfforts = useWorkspaceStore(s => s.lastUsedEfforts);
  const [index, setIndex] = useState(-1);
  const prefix = useId();
  const client = useWorkspaceStore((s) => s.client);
  const agents = useWorkspaceStore((s) => s.codingAgents);
  const t = (cn: string, en: string) => (zh ? cn : en);
  const [browsed, browse] = useState(executor);
  const [query, setQuery] = useState("");
  const [expanded, expand] = useState(false);
  const search = useRef<HTMLInputElement>(null);
  const selectedId = props.provider_instance_id ?? executor;
  const profiles = useCatalogStore(s => s.instances).filter(i => i.driver_id === browsed);
  const instance = browsed === executor ? selectedId : browsed;
  const { catalog: all, loading, failed, refresh } = useCodingCatalog(client, {
    agent: browsed, instance: instance !== browsed ? instance : undefined, waitMs: 2500,
  });
  const catalog = all.filter(c => (c.provider_instance_id ?? c.agent_id) ===
    (c.agent_id === executor ? selectedId : c.agent_id));
  const entry = catalog.find((c) => c.agent_id === browsed);
  const busy = loading || entry?.status === "loading";
  const visible = new Set([
    ...agents.filter((a) => a.available).map((a) => a.id),
    ...catalog.filter((c) => c.available || c.models.length).map((c) => c.agent_id),
    executor,
  ]);
  const rail = agentOrder.filter(id => visible.has(id));
  const name = (id: CodingAgentId) => agents.find((a) => a.id === id)?.name ?? names[id];
  const trimmed = query.trim();
  const q = trimmed.toLowerCase();
  const matches = (m: AgentModelOption) =>
    [m.id, m.label, m.detail, m.description, m.resolved_model].join(" ").toLowerCase().includes(q);
  const models = entry?.models ?? [];
  const activeEntry = catalog.find((c) => c.agent_id === executor);
  const requestedModel = model || rememberedModel(activeEntry, lastModels[executor]);
  const activeModel = resolveModel(activeEntry, requestedModel)?.id || requestedModel || resolveModel(activeEntry)?.id || "";
  const current = executor === browsed ? activeModel : undefined;
  const custom = trimmed && entry?.supports_custom_model !== false && !models.some((m) => m.id === trimmed);
  const legacy = models.filter((m) => m.is_legacy && m.id !== current);
  const historical = current && !models.some((m) => m.id === current);
  const sliderTargetModel = browsed === executor ? activeModel
    : rememberedModel(entry, lastModels[browsed]) || resolveModel(entry)?.id || "";
  const sliderSelected = resolveModel(entry, sliderTargetModel);
  const rememberedEffort = lastEfforts[browsed];
  const sliderValue = browsed === executor ? reasoning_effort
    : sliderSelected?.efforts.includes(rememberedEffort) ? rememberedEffort : null;
  const signedOut = entry?.status === "signed_out";
  const badge = signedOut ? t("未登录", "Signed out") : browsed === executor ? t("当前", "Current") : "";
  const canUse = entry?.available && !busy && !failed && !signedOut && entry.status !== "error"
    && (!entry.error || ["empty", "session_required", "override_blocked", "unsupported"].includes(entry.error));
  const hits = catalog.flatMap((c) => c.models.filter(matches).map((item) => ({ agent: c.agent_id, item })));
  const rows = q
    ? hits
    : models.filter((m) => !m.is_legacy || m.id === current || expanded).map((item) => ({ agent: browsed, item }));
  const active = index >= 0 && index < rows.length ? index : q ? 0 : -1;
  useEffect(() => {
    if (active >= 0) document.getElementById(prefix + active)?.scrollIntoView?.({ block: "nearest" });
  }, [active, prefix, q]);

  async function commit(id: string, agent = browsed) {
    if (changing) return;
    const target = catalog.find(c => c.agent_id === agent);
    const next = resolveModel(target, id);
    const remembered = lastEfforts[agent];
    const effort = next?.efforts.includes(remembered) ? remembered : defaultEffort(target, next);
    if (!(await save({ executor: agent, model: id, reasoning_effort: effort }))) return;
    picker.close();
  }

  function row(id: string, label: string, detail?: string | null, agent = browsed, i?: number) {
    const checked = agent === executor && id === activeModel;
    return (
      <button
        key={agent + ":" + id}
        id={i == null ? undefined : prefix + i}
        type="button"
        disabled={changing}
        aria-pressed={checked}
        data-highlight={active === i}
        title={detail ? label + " · " + detail : id || label}
        onClick={() => void commit(id, agent)}
      >
        <span>{label}</span>
        {detail && <small>{detail}</small>}
        {q && i != null && <small aria-hidden="true">{name(agent)}</small>}
        {checked && <Check size={14} aria-hidden="true" />}
      </button>
    );
  }

  return (
    <>
      <div className="mc-model-search">
        <input
          ref={search}
          autoFocus={picker.panel !== "effort"}
          aria-label={t("搜索模型", "Search models")}
          placeholder={t("搜索所有 Agent 的模型或输入模型 ID…", "Search all agents or enter model ID…")}
          aria-activedescendant={active >= 0 && rows.length ? prefix + active : undefined}
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setIndex(-1);
          }}
          onKeyDown={(e) => {
            if (isImeComposing(e)) return;
            if (rows.length && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
              e.preventDefault();
              const start = active < 0 && e.key === "ArrowUp" ? 0 : active;
              setIndex((start + (e.key === "ArrowDown" ? 1 : -1) + rows.length) % rows.length);
            } else if (e.key === "Enter") {
              e.preventDefault();
              const hit = rows[active];
              if (hit) void commit(hit.item.id, hit.agent);
              else if (custom) void commit(trimmed);
            }
          }}
        />
        <button
          type="button"
          aria-label={t("刷新目录", "Refresh catalog")}
          disabled={loading}
          onClick={() => void refresh(browsed, instance === browsed ? undefined : instance)}
        >
          <RefreshCw size={14} aria-hidden="true" className={busy ? "motion-safe:animate-spin" : ""} />
        </button>
      </div>
      <div className="mc-model-pane">
        <div className="mc-agent-rail" role="group" aria-label="Agents">
          {rail.map((id) => {
            const Icon = icons[id];
            const catalogEntry = catalog.find((c) => c.agent_id === id);
            const hit = catalogEntry?.models.some(matches);
            const attention = catalogEntry?.status === "signed_out" || catalogEntry?.status === "error";
            return (
              <button
                type="button"
                key={id}
                title={name(id)}
                aria-label={name(id)}
                aria-pressed={id === browsed}
                data-attention={attention || undefined}
                data-dim={!!q && !hit}
                data-hit={!!q && hit}
                onClick={() => {
                  browse(id);
                  expand(false);
                  setQuery("");
                  setIndex(-1);
                  search.current?.focus();
                }}
              >
                <Icon size={17} aria-hidden="true" />
              </button>
            );
          })}
        </div>
        <div className="mc-models" key={browsed}>
          {!q && <div className="mc-agent-heading" role="heading" aria-level={3}>
            {names[browsed]}
            {badge && <span>{badge}</span>}
          </div>}
          {!q && (profiles.length > 1 || instance !== browsed) && (
            <div className="mc-account-picker" role="group" aria-label={t("选择账户", "Select account")}>
              {profiles.map(profile => (
                <button key={profile.id} type="button" aria-pressed={profile.id === selectedId}
                  disabled={changing} title={profile.label}
                  onClick={() => void save({
                    executor: browsed, provider_instance_id: profile.id,
                    model: browsed === executor ? model : "",
                    reasoning_effort: browsed === executor ? reasoning_effort : null,
                  })}>
                  {profile.id === selectedId && <Check size={12} />}
                  {profile.is_default ? t("系统默认", "Default") : profile.label}
                </button>
              ))}
            </div>
          )}
          {running && <p>{t("下一回合生效", "Applies next turn")}</p>}
          <CatalogStatus
            entry={entry}
            failed={failed}
            loading={busy}
            name={name(browsed)}
            retry={() => void refresh(browsed, instance === browsed ? undefined : instance)}
            zh={zh}
          />
          {!q && canUse && !models.length && browsed !== executor && (
            <button type="button" disabled={changing} onClick={() => void commit(rememberedModel(entry, lastModels[browsed]))}>
              {t("使用 ", "Use ") + name(browsed)}
            </button>
          )}
          {!q && historical && row(current, current)}
          {rows.map(({ agent, item }, i) => row(item.id, item.label, item.detail, agent, i))}
          {!q && legacy.length > 0 && (
            <button className="mc-legacy" type="button" aria-expanded={expanded} onClick={() => expand(!expanded)}>
              {expanded
                ? t("收起旧模型", "Fewer models")
                : t("更多模型", "More models") + " (" + legacy.length + ")"}
              {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
            </button>
          )}
          {custom && (
            <button type="button" disabled={changing} onClick={() => void commit(trimmed)}>
              {t("使用自定义模型", "Use custom model")} “{trimmed}”
            </button>
          )}
          {q && !rows.length && !custom && <p>{t("没有匹配的模型", "No matches")}</p>}
        </div>
      </div>
      <EffortSlider
        key={browsed + ":" + sliderTargetModel}
        zh={zh}
        stops={effortStops(sliderSelected, zh)}
        value={sliderValue ?? defaultEffort(entry, sliderSelected)}
        commitUnchanged={browsed !== executor}
        busy={changing}
        autoFocus={picker.panel === "effort"}
        onValueChange={effort => void save({ executor: browsed, model: sliderTargetModel, reasoning_effort: effort })}
      />
      <div className="mc-manage">
        <button type="button" onClick={() => picker.open("runtime")}>
          {t("会话运行设置…", "Session runtime settings…")}
        </button>
        <button
          type="button"
          onClick={() => {
            picker.close();
            useModalStore.getState().openSettingsModal("coding", browsed);
          }}
        >
          {t("管理本机 Agent…", "Manage local agents…")}
        </button>
      </div>
    </>
  );
}
