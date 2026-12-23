import { useState } from "react";
import { Copy, ExternalLink, LogIn, Pencil, Plus, Trash2 } from "lucide-react";
import type { MemCanvasApiClient } from "../../api/client";
import type { AccountAgent } from "../../api/types";
import { openExternalUrl } from "../../platform/bridge";
import { reloadInstances } from "../../stores/useCatalogStore";

type Props = {
  api: MemCanvasApiClient;
  agent: AccountAgent;
  id: string;
  name: string;
  t: (cn: string, en: string) => string;
  refresh: () => Promise<void>;
};

export function InstanceActions({ api, agent, id, name, t, refresh }: Props) {
  const [label, setLabel] = useState("");
  const [action, setAction] = useState<"edit" | "delete" | null>(null);
  const [busy, setBusy] = useState(false);
  const [url, setUrl] = useState("");
  const [note, setNote] = useState("");
  const system = id === agent;
  const edit = system ? t("添加账户", "Add account") : t("重命名", "Rename");
  async function perform(operation: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setNote("");
    try {
      await operation();
    } catch {
      setNote(t("操作未完成，请检查本机 CLI 或稍后重试。", "Check the local CLI and try again."));
    } finally {
      setBusy(false);
    }
  }
  async function submit() {
    if (action === "delete") await api.deleteInstance(id);
    else if (system) {
      const slug = crypto.randomUUID().slice(0, 12);
      await api.createInstance({ driver_id: agent, label: label.trim(), slug });
    } else await api.renameInstance(id, label.trim());
    setAction(null);
    await reloadInstances();
  }
  return (
    <div className="instance-actions">
      <div className="account-action">
        <button type="button" disabled={busy} onClick={() => void perform(async () => {
          setUrl("");
          const result = await api.loginInstance(id);
          if (new URL(result.url).protocol !== "https:") throw new Error();
          setUrl(result.url);
          await openExternalUrl(result.url);
        })}><LogIn size={13} />{t("登录", "Sign in")}</button>
        <button type="button" disabled={busy} onClick={() => void perform(async () => {
          await refresh();
          setUrl("");
        })}>{t("刷新用量", "Refresh usage")}</button>
        <button type="button" disabled={busy} onClick={() => {
          setAction("edit");
          setLabel(system ? "" : name);
        }}>{system ? <Plus size={13} /> : <Pencil size={13} />}{edit}</button>
        {!system && <button type="button" disabled={busy} onClick={() => setAction("delete")}>
          <Trash2 size={13} />{t("删除", "Delete")}
        </button>}
      </div>
      {action && (
        <form className="instance-form" onSubmit={e => { e.preventDefault(); void perform(submit); }}>
          {action === "edit" ? (
            <input autoFocus required maxLength={64} aria-label={t("账户名称", "Account name")}
              placeholder={t("账户名称", "Account name")} value={label} onChange={e => setLabel(e.target.value)} />
          ) : <span>{t("删除此账户及其本地登录数据？", "Delete this account and its local sign-in data?")}</span>}
          <button disabled={busy || (action === "edit" && !label.trim())} type="submit">
            {action === "delete" ? t("确认删除", "Confirm deletion") : t("保存", "Save")}
          </button>
          <button disabled={busy} type="button" onClick={() => setAction(null)}>{t("取消", "Cancel")}</button>
        </form>
      )}
      {url && <div className="account-action">
        <button type="button" onClick={() => void perform(() => openExternalUrl(url))}>
          <ExternalLink size={13} />{t("打开登录链接", "Open sign-in link")}
        </button>
        <button type="button" onClick={() => void perform(async () => {
          await navigator.clipboard.writeText(url);
          setNote(t("已复制", "Copied"));
        })}><Copy size={13} />{t("复制链接", "Copy link")}</button>
      </div>}
      {(busy || note) && <p role="status">{busy ? t("处理中…", "Working…") : note}</p>}
    </div>
  );
}
