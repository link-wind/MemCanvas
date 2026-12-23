import { useEffect, useState, type FormEvent } from "react";
import { KeyRound, Plus } from "lucide-react";
import { ApiError, type MemCanvasApiClient } from "../../api/client";
import type {
  HostMcpCreate, HostMcpMutation, HostMcpPatch, HostMcpRegistryView, HostMcpServerView, HostMcpTransport,
} from "../../api/types";
import { Button, Input, SettingsGroup, SettingsRow, Switch, Textarea } from "../../components/ui";
import { cliNames } from "./cliNames";
import type { Translate } from "./SettingsPanes";

const labels: Record<string, string> = cliNames;
const badge = "inline-flex items-center gap-1 rounded-sm bg-surface-muted px-1.5 py-0.5 text-xs font-normal text-ink-secondary";
const field = "grid min-w-0 gap-1 text-xs text-ink-secondary";

type EditorProps = {
  server?: HostMcpServerView;
  busy: boolean;
  t: Translate;
  cancel: () => void;
  create: (body: HostMcpCreate) => void;
  patch: (body: HostMcpPatch) => void;
};

function Editor({ server, t, busy, cancel, create, patch }: EditorProps) {
  const [type, setType] = useState<HostMcpTransport>(server?.transport ?? "stdio");
  const [error, setError] = useState("");
  const local = type === "stdio";
  const keys = server ? (local ? server.env_keys : server.header_keys) : [];
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const value = (key: string) => String(data.get(key) ?? "").trim();
    const name = server?.name ?? value("name");
    if (name === "memcanvas" || !/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$/.test(name)) {
      return setError(t("名称须以字母或数字开头，最多 64 位，可含 _ . -。memcanvas 为保留名称。",
        "Use up to 64 letters, digits, dots, hyphens or underscores. Start with a letter or digit. memcanvas is reserved."));
    }
    if (local && !value("command")) return setError(t("请填写启动命令。", "Enter a command."));
    if (!local && (!/^https?:\/\//i.test(value("url")) || !URL.canParse(value("url")) || new URL(value("url")).username)) {
      return setError(t("请填写有效的 HTTP 或 HTTPS 地址。", "Enter a valid HTTP or HTTPS URL."));
    }
    const pairs: [string, string][] = [];
    for (const line of String(data.get("secrets") ?? "").split("\n").filter(s => s.trim())) {
      const split = line.indexOf("=");
      const key = line.slice(0, split).trim();
      if (split < 1 || !key || pairs.some(([k]) => k === key)) {
        return setError(t("每行填写一组 KEY=value，键名不能重复。", "Use one unique KEY=value per line."));
      }
      pairs.push([key, line.slice(split + 1)]);
    }
    const secrets = Object.fromEntries(pairs);
    const body = local ? {
      command: value("command"), args: value("args") ? value("args").split("\n") : [],
      cwd: value("cwd") || null, env: secrets,
    } : { url: value("url"), headers: secrets };
    const removed = data.getAll("remove").map(String);
    setError("");
    if (server) patch({ ...body, ...(local ? { remove_env_keys: removed } : { remove_header_keys: removed }) });
    else create({ name, transport: type, ...body });
  };
  return (
    <form onSubmit={submit} autoComplete="off" className="prefs-card-body">
      <fieldset disabled={busy} className="grid min-w-0 gap-3">
        <div className="flex flex-wrap items-end gap-3">
          <label className={field + " flex-1"}>{t("服务名称", "Server name")}
            <Input name="name" required defaultValue={server?.name} disabled={!!server} placeholder="docs-mcp" />
          </label>
          <div className="flex gap-1">
            {(["stdio", "http"] as const).map(option => (
              <Button key={option} size="sm" aria-pressed={type === option} disabled={!!server}
                variant={type === option ? "secondary" : "ghost"} onClick={() => { setType(option); setError(""); }}>
                {option === "http" ? "HTTP" : "stdio"}
              </Button>
            ))}
          </div>
        </div>
        {local ? <>
          <label className={field}>{t("启动命令", "Command")}
            <Input name="command" required defaultValue={server?.command ?? ""} />
          </label>
          <label className={field}>{t("参数（每行一个）", "Arguments (one per line)")}
            <Textarea name="args" rows={2} defaultValue={server?.args.join("\n")} />
          </label>
          <label className={field}>{t("工作目录（选填）", "Working directory (optional)")}
            <Input name="cwd" defaultValue={server?.cwd ?? ""} />
          </label>
        </> : <label className={field}>{t("服务地址", "Server URL")}
          <Input name="url" required defaultValue={server?.url ?? ""} placeholder="https://example.com/mcp" />
        </label>}
        <label className={field}>
          {local ? t("环境变量", "Environment variables") : t("请求头", "Headers")}
          <Textarea key={type} name="secrets" rows={2} spellCheck={false}
            placeholder={t("每行一组 KEY=value，留空保留已有密钥", "One KEY=value per line. Leave blank to keep existing values.")} />
        </label>
        {keys.length > 0 && <div className="flex flex-wrap gap-2 text-xs text-ink-secondary">
          {t("勾选移除", "Select to remove")}
          {keys.map(key => <label key={key} className="flex min-w-0 items-center gap-1 break-all">
            <input type="checkbox" name="remove" value={key} />{key}
          </label>)}
        </div>}
        {error && <p role="alert" className="text-xs text-danger-ink">{error}</p>}
        <div className="flex gap-2">
          <Button size="sm" variant="primary" type="submit">{t("保存服务", "Save server")}</Button>
          <Button size="sm" variant="ghost" onClick={cancel}>{t("取消", "Cancel")}</Button>
        </div>
      </fieldset>
    </form>
  );
}

export function HostMcpSettingsCard({ api, t }: { api: MemCanvasApiClient; t: Translate }) {
  const [data, setData] = useState<HostMcpRegistryView>();
  const [editing, setEditing] = useState<HostMcpServerView | "new">();
  const [deleting, setDeleting] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    setData(undefined);
    setEditing(undefined);
    void api.getHostMcpServers().then(view => { if (current) setData(view); })
      .catch(() => { if (current) setError(t("无法读取 MCP 配置。", "Could not load MCP settings.")); });
    return () => { current = false; };
  }, [api]);
  async function update(request: Promise<HostMcpMutation>) {
    setError("");
    setBusy(true);
    try {
      setData(await request);
      setEditing(undefined);
      setDeleting("");
    } catch (e) {
      setError(e instanceof ApiError && e.status === 409 ? t("服务名已被占用。", "This server name is in use.")
        : t("保存失败，请检查配置。", "Could not save. Check the server configuration."));
    } finally { setBusy(false); }
  }
  function badges(name: string, count = 0) {
    return <span className="flex flex-wrap items-center gap-2">
      <span className="break-all">{name}</span>
      {count > 0 && <span className={badge}><KeyRound size={12} />
        {t(`${count} 项密钥已设置`, `${count} secrets configured`)}
      </span>}
      {Object.entries(data?.shadowed_by_agent ?? {}).map(([id, names]) => names.includes(name) &&
        <span key={id} className={badge}>{t(`${labels[id]} 自有配置优先`, `${labels[id]} uses its own configuration`)}</span>)}
    </span>;
  }
  const title = t("宿主机 MCP 服务", "Host MCP servers");
  const blocked = busy || !!editing;
  return (
    <SettingsGroup title={title} aria-label={title} data-setting="mcp" className="mt-6"
      description={t("设置适用于本机所有项目，在下一轮对话生效。", "Changes apply to all local projects on the next turn.")}>
      {data && <>
        <SettingsRow label={badges("memcanvas")}
          description={t("自动向本机 CLI 注入当前项目记忆 MCP 工具", "Automatically provide local CLIs with this project’s memory tools.")}
          control={<Switch aria-label="memcanvas" checked={data.builtin_memcanvas_enabled} disabled={blocked}
            onCheckedChange={enabled => void update(api.toggleBuiltinMcp(enabled))} />} />
        {data.servers.map(s => <SettingsRow key={s.name} className="flex-wrap"
          label={badges(s.name, s.env_keys.length + s.header_keys.length)}
          description={s.transport === "stdio" ? "stdio" : "HTTP"}
          control={<div className="flex flex-wrap items-center gap-1">
            {deleting === s.name ? <>
              <Button size="xs" variant="danger" disabled={busy} onClick={() => void update(api.deleteHostMcpServer(s.name))}>
                {t("确认删除", "Confirm deletion")}
              </Button>
              <Button size="xs" variant="ghost" disabled={busy} onClick={() => setDeleting("")}>{t("取消", "Cancel")}</Button>
            </> : <>
              <Button size="xs" variant="ghost" disabled={blocked} onClick={() => { setDeleting(""); setEditing(s); }}>{t("编辑", "Edit")}</Button>
              <Button size="xs" variant="ghost" disabled={blocked} onClick={() => setDeleting(s.name)}>{t("删除", "Delete")}</Button>
              <Switch aria-label={s.name} disabled={blocked} checked={s.enabled}
                onCheckedChange={enabled => void update(api.patchHostMcpServer(s.name, { enabled }))} />
            </>}
          </div>} />)}
        {editing ? <Editor server={editing === "new" ? undefined : editing} busy={busy} t={t}
          cancel={() => { setEditing(undefined); setError(""); }}
          create={body => void update(api.addHostMcpServer(body))}
          patch={body => { if (editing !== "new") void update(api.patchHostMcpServer(editing.name, body)); }} />
          : <div className="prefs-card-body"><Button size="sm" disabled={busy}
            onClick={() => { setDeleting(""); setEditing("new"); }}>
            <Plus size={14} />{t("添加 MCP 服务", "Add MCP server")}
          </Button></div>}
      </>}
      {error && <p role="alert" className="py-2 text-xs text-danger-ink">{error}</p>}
    </SettingsGroup>
  );
}
