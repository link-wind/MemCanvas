import { useEffect, useState } from "react";
import {
  Asterisk,
  ChevronDown,
  CodeXml,
  Orbit,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Sparkles,
  Users,
} from "lucide-react";
import type { MemCanvasApiClient } from "../../api/client";
import type { AccountAgent, AgentAccount, AgentModelCatalogEntry, CodingAgentId } from "../../api/types";
import { Switch } from "../../components/ui";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

type Translate = (zh: string, en: string) => string;
type Props = { api: MemCanvasApiClient; t: Translate; configure: (id: CodingAgentId) => void };
const providerMeta: Record<AccountAgent, { id: AccountAgent; name: string; Icon: typeof CodeXml; command: string }> = {
  codex: { id: "codex", name: "Codex", Icon: CodeXml, command: "codex login" },
  claude: { id: "claude", name: "Claude Code", Icon: Asterisk, command: "claude auth login" },
  gemini: { id: "gemini", name: "Gemini CLI", Icon: Sparkles, command: "gemini" },
};
const fallbackProviders: AccountAgent[] = ["codex", "claude"];
const refreshKey = "memcanvas.accounts.refresh";

function Usage({ account, t }: { account: AgentAccount; t: Translate }) {
  if (!account.usage?.length) return <span>{t("暂无用量数据", "Usage unavailable")}</span>;
  return (
    <div className="account-usage">
      {account.usage.map(({ minutes, used_percent }, i) => {
        const label =
          minutes === 10080
            ? t("每周", "Weekly")
            : minutes % 1440 === 0
              ? minutes / 1440 + "d"
              : minutes % 60 === 0
                ? minutes / 60 + "h"
                : minutes + "m";
        return (
          <div key={i}>
            <span>{label}</span>
            <meter min={0} max={100} value={used_percent} aria-label={label} />
            <span>{t("已用 " + used_percent + "%", used_percent + "% used")}</span>
          </div>
        );
      })}
    </div>
  );
}

function statusText(account: AgentAccount | undefined, t: Translate) {
  switch (account?.status) {
    case "signed_in":
      return t("已登录", "Signed in");
    case "signed_out":
      return t("未登录", "Signed out");
    case "custom":
      return t("自定义路径", "Custom path");
    case "not_installed":
      return t("未检测到", "Not detected");
    case "unavailable":
      return t("无法读取状态", "Status unavailable");
    default:
      return t("正在检查…", "Checking…");
  }
}

function catalogSummary(entry: AgentModelCatalogEntry | undefined, t: Translate) {
  if (!entry) return "";
  const count = entry.models.length;
  const src =
    entry.source === "live"
      ? t("实时目录", "Live")
      : entry.source === "fallback"
        ? t("精选目录", "Curated")
        : t("目录不可用", "Unavailable");
  return count ? `${src} · ${t(`${count} 个模型`, `${count} models`)}` : src;
}

export function AgentAccounts({ api, t, configure }: Props) {
  const [query, setQuery] = useState("");
  const [auto, setAuto] = useState(() => localStorage.getItem(refreshKey) === "true");
  const [refresh, setRefresh] = useState(0);
  const [providerIds, setProviderIds] = useState<AccountAgent[]>(fallbackProviders);
  const [accounts, setAccounts] = useState<Partial<Record<AccountAgent, AgentAccount>>>({});
  const [catalog, setCatalog] = useState<Partial<Record<CodingAgentId, AgentModelCatalogEntry>>>({});
  const [refreshingCatalog, setRefreshingCatalog] = useState<CodingAgentId | "all" | null>(null);
  const [pending, setPending] = useState(0);
  const [expanded, setExpanded] = useState<Partial<Record<CodingAgentId, boolean>>>({ codex: true });
  const agents = useWorkspaceStore((s) => s.codingAgents);
  const preferred = useWorkspaceStore((s) => s.preferredCodingAgent);

  useEffect(() => {
    let current = true;
    async function load() {
      let ids: AccountAgent[] = fallbackProviders;
      try {
        const res = await api.listCodingAgents?.();
        const dynamic = res?.account_agents?.filter((id): id is AccountAgent => id in providerMeta);
        if (current && dynamic?.length) ids = dynamic;
      } catch {
        /* Fallback to default account providers. */
      }
      if (!current) return;
      setProviderIds(ids);
      setPending(ids.length);
      for (const id of ids) {
        void api
          .getAgentAccount(id)
          .catch((): AgentAccount => ({ status: "unavailable" }))
          .then((account) => {
            if (!current) return;
            setAccounts((prev) => ({ ...prev, [id]: account }));
            setPending((n) => Math.max(0, n - 1));
          });
      }
      if (api.getCodingCatalog) {
        void api
          .getCodingCatalog()
          .then((entries) => {
            if (!current) return;
            setCatalog(Object.fromEntries(entries.map((entry) => [entry.agent_id, entry])));
          })
          .catch(() => {});
      }
    }
    void load();
    return () => {
      current = false;
    };
  }, [api, refresh]);

  useEffect(() => {
    if (!auto) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible" && document.hasFocus()) setRefresh((n) => n + 1);
    }, 300_000);
    return () => window.clearInterval(timer);
  }, [auto]);

  async function refreshModels(agent?: CodingAgentId) {
    if (!api.refreshCodingCatalog || refreshingCatalog) return;
    setRefreshingCatalog(agent ?? "all");
    try {
      const entries = await api.refreshCodingCatalog(agent);
      setCatalog((prev) => {
        const next = { ...prev };
        for (const entry of entries) next[entry.agent_id] = entry;
        return next;
      });
    } catch {
      /* Preserve existing catalog entries when offline. */
    } finally {
      setRefreshingCatalog(null);
    }
  }

  const providers = providerIds.map((id) => providerMeta[id]);
  const managedSet = new Set<string>(providerIds);
  const search = query.trim().toLowerCase();
  const matches = (...values: (string | null | undefined)[]) =>
    values.join(" ").toLowerCase().includes(search);
  const rows = providers.filter(({ id, name }) => matches(name, id, accounts[id]?.email, accounts[id]?.plan));
  const unmanaged = agents.filter((a) => !managedSet.has(a.id) && matches(a.name, a.id));
  const configureLabel = t("配置路径", "Configure path");
  const searchLabel = t("搜索提供商和账户", "Search providers and accounts");

  return (
    <div className="account-page">
      <div className="prefs-row account-refresh">
        <div>
          <h3>{t("自动刷新用量", "Refresh usage automatically")}</h3>
          <p>
            {t(
              "仅在查看本页时每 5 分钟刷新一次。登录和切换账户由本机 CLI 管理。",
              "Refresh every 5 minutes while viewing this page. Sign in or switch accounts in the CLI.",
            )}
          </p>
        </div>
        <Switch
          checked={auto}
          aria-label={t("自动刷新用量", "Refresh usage automatically")}
          onCheckedChange={(checked) => {
            localStorage.setItem(refreshKey, String(checked));
            setAuto(checked);
          }}
        />
      </div>
      <div className="account-search" data-setting="accounts">
        <label className="prefs-search">
          <Search size={15} />
          <input
            type="text"
            role="searchbox"
            aria-label={searchLabel}
            placeholder={searchLabel}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape" && query && !e.nativeEvent.isComposing) {
                e.preventDefault();
                setQuery("");
              }
            }}
          />
        </label>
        <button
          disabled={pending > 0}
          onClick={() => setRefresh((n) => n + 1)}
          title={t("刷新账户", "Refresh accounts")}
          aria-label={t("刷新账户", "Refresh accounts")}
        >
          <RefreshCw size={16} />
        </button>
      </div>
      <div className="account-directory" aria-busy={pending > 0} aria-live="polite">
        {rows.map(({ id, name, Icon, command }) => {
          const data = accounts[id];
          const entry = catalog[id];
          const signedIn = data?.status === "signed_in";
          const open = !!expanded[id];
          const status = statusText(data, t);
          const custom = data?.status === "custom";
          const modelInfo = catalogSummary(entry, t);
          return (
            <div key={id} className="account-group">
              <button
                className="account-heading"
                aria-expanded={open}
                aria-controls={"account-" + id}
                onClick={() => setExpanded((prev) => ({ ...prev, [id]: !open }))}
              >
                <span>
                  <Icon size={19} />
                  <strong>{name}</strong>
                  {(signedIn || data?.status === "signed_out") && (
                    <small>
                      <Users size={13} />
                      {signedIn ? 1 : 0}
                    </small>
                  )}
                </span>
                <span className="account-id">
                  {open ? (preferred === id ? t("默认 Agent", "Default agent") : modelInfo) : data?.email || modelInfo}
                </span>
                <span>{status}</span>
                <ChevronDown size={16} />
              </button>
              <div className="account-details" id={"account-" + id} hidden={!open}>
                <div className="account-identity">
                  <div>
                    <strong>
                      {data?.email || (custom ? t("项目指定的 CLI", "Project CLI") : t("系统默认", "System default"))}
                    </strong>
                    {signedIn && (
                      <p>{[data.email && t("系统默认", "System default"), data.plan].filter(Boolean).join(" · ")}</p>
                    )}
                    {modelInfo && <p>{modelInfo}</p>}
                  </div>
                  {signedIn && <Usage account={data} t={t} />}
                </div>
                <div className="account-action">
                  {custom ? (
                    <span>{t("自定义程序不会自动运行，请在终端确认账户。", "Check this custom CLI in your terminal.")}</span>
                  ) : (
                    <span>
                      {t("终端登录", "Terminal sign-in")} <code>{command}</code>
                    </span>
                  )}
                  <div className="flex items-center gap-2">
                    {typeof api.refreshCodingCatalog === "function" && (
                      <button
                        type="button"
                        disabled={refreshingCatalog !== null}
                        onClick={() => void refreshModels(id)}
                      >
                        <RefreshCw size={13} />
                        {refreshingCatalog === id
                          ? t("刷新中…", "Refreshing…")
                          : t("刷新模型目录", "Refresh catalog")}
                      </button>
                    )}
                    <button type="button" onClick={() => configure(id)}>
                      <SlidersHorizontal size={14} />
                      {configureLabel}
                    </button>
                  </div>
                </div>
              </div>
            </div>
          );
        })}
        {unmanaged.map((a) => (
          <button key={a.id} className="account-heading" onClick={() => configure(a.id)}>
            <span>
              <Orbit size={17} />
              <strong>{a.name}</strong>
            </span>
            <span>{t("由 CLI 管理", "Managed by CLI")}</span>
            <span>{a.available ? t("已安装", "Installed") : t("未检测到", "Not detected")}</span>
            <SlidersHorizontal size={15} />
          </button>
        ))}
        {!rows.length && !unmanaged.length && (
          <p role="status">{t("没有匹配的提供商或账户", "No matching provider or account")}</p>
        )}
      </div>
    </div>
  );
}
