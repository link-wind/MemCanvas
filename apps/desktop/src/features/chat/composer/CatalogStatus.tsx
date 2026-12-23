import type { AgentModelCatalogEntry, CodingAgentId } from "../../../api/types";

import { loginCommands } from "../../modelCatalog";

export function CatalogStatus({
  entry,
  name,
  failed,
  loading,
  retry,
  zh,
}: {
  entry?: AgentModelCatalogEntry;
  name: string;
  failed: boolean;
  loading: boolean;
  retry: () => void;
  zh: boolean;
}) {
  const t = (cn: string, en: string) => (zh ? cn : en);
  const signedOut = entry?.status === "signed_out";
  const commands: Partial<Record<CodingAgentId, string>> = loginCommands;
  const named = entry?.provider_instance_id && entry.provider_instance_id !== entry.agent_id;
  const command = entry && !named && commands[entry.agent_id];
  if (entry?.error === "session_required")
    return (
      <p role="status">
        {t(
          "首次发送对话后自动同步模型目录，当前可直接发送或输入模型 ID",
          "Models sync after your first message. Send now or enter a model ID.",
        )}
      </p>
    );
  if (entry?.error === "override_blocked")
    return (
      <p role="status">
        {t(
          "工作区自定义 CLI 路径不会自动探测目录，当前可直接发送或输入模型 ID",
          "Workspace CLI overrides skip discovery. Send now or enter a model ID.",
        )}
      </p>
    );
  if (signedOut || failed || entry?.status === "error" || (entry?.stale && !loading)) {
    return (
      <div className="mc-catalog-status" role="status">
        <span>
          {signedOut
            ? t("未登录 ", "Signed out of ") + name
            : entry?.models.length
              ? t("目录可能已过期", "Catalog may be stale")
              : t("目录读取失败", "Catalog unavailable")}
          {signedOut && command && <code>{command}</code>}
          {signedOut && named && <small>{t("请在设置的账户页登录", "Sign in under Settings → Accounts")}</small>}
        </span>
        <button type="button" onClick={retry}>
          {signedOut ? t("重新检查", "Check again") : t("重试", "Retry")}
        </button>
      </div>
    );
  }
  if (loading && !entry?.models.length)
    return (
      <div className="mc-skeleton" role="status" aria-label={t("加载模型…", "Loading…")}>
        <i />
        <i />
        <i />
      </div>
    );
  return null;
}
