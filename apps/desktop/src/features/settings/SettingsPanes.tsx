import { Check, ChevronRight, Terminal } from "lucide-react";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";

import { downloadBlob, type MemCanvasApiClient } from "../../api/client";
import type { CanvasMarkdownExport, CodingAgentId, CodingPreferences } from "../../api/types";
import {
  Button,
  Input,
  SelectMenu,
  SettingsGroup,
  SettingsRow,
  Switch,
  Textarea,
  type ThemePreference,
} from "../../components/ui";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore, type DefaultEntryPage } from "../../stores/useWorkspaceStore";

import { loginCommands } from "../modelCatalog";

export type Translate = (zh: string, en: string) => string;
type TabProps = { api: MemCanvasApiClient; t: Translate };

const hint = "text-xs leading-relaxed text-ink-secondary";

export const cliNames: Record<CodingAgentId, string> = {
  codex: "Codex",
  claude: "Claude Code",
  gemini: "Gemini CLI",
  agy: "Antigravity (agy)",
  dsh: "DSH",
  custom: "Custom",
};
export const cliIds = Object.keys(cliNames) as CodingAgentId[];

function Field({ label, children, target }: { label: string; children: ReactNode; target?: string }) {
  return (
    <label data-setting={target} className="grid gap-1.5 text-[13px] font-medium text-ink-primary">
      <span>{label}</span>
      {children}
    </label>
  );
}

function useTask() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (operation: () => Promise<void>) => {
    setError("");
    setBusy(true);
    try {
      await operation();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };
  return { busy, run, error };
}

export function Feedback({ error, message }: { error?: string; message?: string }) {
  if (error) return <p role="alert" className="text-xs text-danger-ink">{error}</p>;
  if (message) return <p role="status" className={hint}>{message}</p>;
  return null;
}

export function MemoryTab({ api, t }: TabProps) {
  const [content, setContent] = useState<string | null>(null);
  const [savedBytes, setSavedBytes] = useState<number | null>(null);
  const { busy, error, run } = useTask();
  const [loadError, setLoadError] = useState("");
  useEffect(() => {
    let active = true;
    void api.getWorkspaceMemory().then((result) => {
      if (active) setContent(result.content);
    }).catch((err: unknown) => {
      if (active) setLoadError(err instanceof Error ? err.message : String(err));
    });
    return () => { active = false; };
  }, [api]);

  return (
    <SettingsGroup
      title={t("长期项目记忆", "Project memory")}
      description={t("直接编辑当前工作区的 MEMORY.md，新会话和 MCP 将立即生效。", "Edit MEMORY.md for the active workspace.")}
      data-setting={content !== null || loadError ? "memory" : undefined}
    >
      <form className="prefs-card-body space-y-3" onSubmit={(e) => {
        e.preventDefault();
        if (content !== null) void run(async () => {
          const result = await api.updateWorkspaceMemory(content);
          setSavedBytes(result.bytes);
        });
      }}>
        <Field label="MEMORY.md">
          <Textarea className="font-mono" rows={8} value={content ?? ""} disabled={content === null || busy} onChange={(e) => {
            setContent(e.target.value);
            setSavedBytes(null);
          }} />
        </Field>
        <div className="flex items-center gap-3">
          <Button size="sm" type="submit" variant="primary" disabled={content === null || busy}>{t("保存记忆", "Save memory")}</Button>
          <Feedback error={loadError || error} message={content === null
            ? t("正在读取记忆…", "Loading memory…")
            : savedBytes === null ? undefined : t(`已保存 ${savedBytes} 字节`, `Saved ${savedBytes} bytes`)} />
        </div>
      </form>
    </SettingsGroup>
  );
}

export function CodingTab({ api, t }: TabProps) {
  const agents = useWorkspaceStore((s) => s.codingAgents);
  const probing = useWorkspaceStore((s) => s.discoveringCodingAgents);
  const refreshCodingAgents = useWorkspaceStore((s) => s.refreshCodingAgents);
  const [draft, setDraft] = useState<CodingPreferences | null>(null);
  const [loadError, setLoadError] = useState("");
  const [message, setMessage] = useState("");
  const { busy, error, run } = useTask();
  useEffect(() => {
    let active = true;
    void api.getCodingPreferences().then((result) => {
      if (active) setDraft(result);
    }).catch((err: unknown) => {
      if (active) setLoadError(err instanceof Error ? err.message : String(err));
    });
    return () => { active = false; };
  }, [api]);

  const save = (event: FormEvent) => {
    event.preventDefault();
    if (!draft) return;
    void run(async () => {
      setMessage("");
      const cli_overrides = Object.fromEntries(Object.entries(draft.cli_overrides)
        .map(([id, path]) => [id, path.trim()])
        .filter(([, path]) => path));
      const workspaceDir = useWorkspaceStore.getState().workspace?.workspace_dir;
      const { preferred_coding_agent, auto_sync_drift_after_code_run } = draft;
      const saved = await api.updateCodingPreferences({ preferred_coding_agent, auto_sync_drift_after_code_run, cli_overrides });
      const isCurrentWorkspace = () => {
        const current = useWorkspaceStore.getState();
        return current.client === api && current.workspace?.workspace_dir === workspaceDir;
      };
      if (!isCurrentWorkspace()) return;
      setDraft(saved);
      await refreshCodingAgents(true);
      if (!isCurrentWorkspace()) return;
      useWorkspaceStore.setState(({ workspace }) => ({
        preferredCodingAgent: saved.preferred_coding_agent,
        ...(workspace?.repo ? { workspace: {
          ...workspace,
          repo: {
            ...workspace.repo,
            preferred_coding_agent: saved.preferred_coding_agent,
            auto_sync_drift_after_code_run: saved.auto_sync_drift_after_code_run,
          },
        } } : {}),
      }));
      setMessage(t("已保存 Agent 设置", "Agent preferences saved"));
    });
  };
  if (!draft) return <Feedback error={loadError} message={t("正在读取编码代理设置…", "Loading coding preferences…")} />;
  const agentLabel = (id: CodingAgentId) => id === "custom" ? t("自定义", "Custom") : cliNames[id];
  return (
    <form className="prefs-agents" onSubmit={save}>
      <fieldset disabled={busy}>
        <SettingsGroup title={t("执行默认项", "Execution defaults")}>
          <SettingsRow
            data-setting="agent"
            label={t("默认 Agent", "Default agent")}
            description={t("用于本项目的新对话。已有对话沿用上次选择。", "For new chats in this project. Existing chats keep their agent.")}
            control={
              <SelectMenu ariaLabel={t("默认 Agent", "Default agent")} align="end"
                value={draft.preferred_coding_agent}
                options={cliIds.map(id => ({ value: id, label: agentLabel(id),
                  disabled: !agents.some(a => a.id === id && a.available) && !draft.cli_overrides[id]?.trim() }))}
                onSelect={(preferred_coding_agent) => setDraft({ ...draft, preferred_coding_agent })} />
            }
          />
          <div className="prefs-row" data-setting="drift">
            <label className="flex items-center gap-2 text-[13px]">
              <input type="checkbox" checked={draft.auto_sync_drift_after_code_run}
                onChange={(e) => setDraft({ ...draft, auto_sync_drift_after_code_run: e.target.checked })} />
              {t("编码任务结束后自动检测代码漂移", "Detect drift automatically after coding runs")}
            </label>
          </div>
        </SettingsGroup>
        <SettingsGroup
          data-setting="paths"
          title={t("本机命令行工具", "Local command-line tools")}
          description={t("沿用各工具的登录和默认模型。首次使用请在终端登录。", "Uses each CLI’s sign-in and default model. Sign in from your terminal first.")}
          action={
            <div data-setting="refresh">
              <Button type="button" size="sm" disabled={probing} onClick={() => void refreshCodingAgents(true)}>
                {probing ? t("检测中…", "Scanning…") : t("重新检测", "Scan again")}
              </Button>
            </div>
          }
        >
          {cliIds.map((id, idx) => {
            const agent = agents.find((item) => item.id === id);
            return (
              <details key={id} data-setting={"cli-" + id} className={"prefs-agent" + (idx === 0 ? " border-t-0" : "")}>
                <summary>
                  <Terminal size={15} />
                  <strong>{agentLabel(id)}</strong>
                  {id === draft.preferred_coding_agent && <small>{t("默认", "Default")}</small>}
                  <span className="ml-auto text-ink-muted truncate" title={agent?.version ?? undefined}>
                    {probing ? t("检测中…", "Scanning…") : agent?.available
                      ? agent.version || t("已安装", "Installed") : t("未检测到", "Not detected")}
                  </span>
                  <ChevronRight size={14} />
                </summary>
                <div className="space-y-1.5 pb-3 pl-6">
                  <label className="text-xs text-ink-secondary" htmlFor={"agent-bin-" + id}>
                    {t("可执行文件路径", "Executable path")}
                  </label>
                  <Input id={"agent-bin-" + id} aria-label={agentLabel(id)}
                    value={draft.cli_overrides[id] ?? ""}
                    placeholder={agent?.executable ?? t("自动发现", "Auto-discover")}
                    onChange={e => setDraft({ ...draft, cli_overrides: { ...draft.cli_overrides, [id]: e.target.value } })} />
                  {id !== "custom" && id !== "dsh" && <p className={hint}>
                    {t("终端登录命令", "Sign in from a terminal")} <code>{loginCommands[id]}</code>
                    {id === "codex" && t(" · 对话默认使用 App Server", " · Chats use App Server by default")}
                    {(id === "agy" || id === "gemini") && t(" · 对话默认使用 ACP 协议", " · Chats use ACP by default")}
                  </p>}
                </div>
              </details>
            );
          })}
        </SettingsGroup>
      </fieldset>
      <div className="flex items-center gap-3">
        <Button size="sm" type="submit" variant="primary" disabled={busy}>{t("保存 Agent 设置", "Save agent preferences")}</Button>
        <Feedback error={error} message={message} />
      </div>
    </form>
  );
}

export function BackupTab({ t }: { t: Translate }) {
  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const revision = useCanvasStore((s) => s.detail?.canvas.working_rev);
  const exportCanvas = useWorkspaceStore((s) => s.exportActiveCanvasMarkdown);
  const backup = useWorkspaceStore((s) => s.backupWorkspace);
  const restore = useWorkspaceStore((s) => s.restoreWorkspace);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const close = useModalStore((s) => s.closeSettingsModal);
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [overwrite, setOverwrite] = useState(false);
  const [exported, setExported] = useState<CanvasMarkdownExport | null>(null);
  const [exportError, setExportError] = useState("");
  const [message, setMessage] = useState("");
  const task = useTask();
  useEffect(() => {
    let active = true;
    setExported(null);
    setExportError("");
    if (activeCanvasId) void exportCanvas(activeCanvasId).then((result) => {
      if (active) setExported(result);
    }).catch((err: unknown) => {
      if (active) setExportError(err instanceof Error ? err.message : String(err));
    });
    return () => { active = false; };
  }, [activeCanvasId, exportCanvas, revision]);

  return (
    <>
      <SettingsGroup
        data-setting="export"
        title={t("导出画布", "Canvas export")}
        description={activeCanvasId
          ? t("Markdown 文件包含画布内容和 Mermaid 图。", "The Markdown file includes canvas content and a Mermaid diagram.")
          : t("打开画布后即可导出。", "Open a canvas to export it.")}
      >
        <div className="prefs-card-body space-y-2.5">
          {activeCanvasId && (
            <div className="flex flex-wrap gap-2">
              <Button size="sm" disabled={!exported || task.busy} onClick={() => void task.run(async () => {
                if (!exported) return;
                await navigator.clipboard.writeText(exported.markdown);
                setMessage(t("已复制 Markdown", "Markdown copied"));
              })}>{t("复制 Markdown", "Copy Markdown")}</Button>
              <Button size="sm" disabled={!exported || task.busy} onClick={() => {
                if (exported) downloadBlob(new Blob([exported.markdown], { type: "text/markdown;charset=utf-8" }), exported.filename);
              }}>{t("下载 .md", "Download .md")}</Button>
            </div>
          )}
          <Feedback error={exportError} message={activeCanvasId && !exported ? t("正在生成 Markdown…", "Preparing Markdown…") : undefined} />
        </div>
      </SettingsGroup>
      <SettingsGroup data-setting="backup" title={t("工作区备份", "Workspace backup")}>
        <SettingsRow
          label={t("下载归档", "Download archive")}
          description={t("导出完整的本地 SQLite 数据库与画布快照。", "Export a complete local backup ZIP of the workspace.")}
          control={
            <Button size="sm" disabled={task.busy} onClick={() => void task.run(async () => {
              setMessage("");
              await backup();
              setMessage(t("已发起 ZIP 下载", "ZIP download started"));
            })}>{t("下载工作区 ZIP", "Download workspace ZIP")}</Button>
          }
        />
      </SettingsGroup>
      <SettingsGroup data-setting="restore" title={t("从 ZIP 恢复", "Restore from ZIP")}>
        <form className="prefs-card-body space-y-3" onSubmit={(e) => {
          e.preventDefault();
          if (!file) return;
          void task.run(async () => {
            setMessage("");
            const result = await restore(file, { target_name: overwrite ? undefined : name.trim() || undefined, overwrite_current: overwrite });
            close();
            const notices = [t(`已恢复工作区「${result.name}」`, `Restored workspace “${result.name}”`)];
            if (result.repo_binding_cleared) notices.push(t("已移除仓库绑定", "Repository binding removed"));
            if (result.cli_overrides_cleared) notices.push(t("已移除自定义 CLI 路径", "CLI overrides removed"));
            pushToast(notices.join(" · "), "success");
          });
        }}>
          <Field label={t("备份文件", "Backup file")}><Input type="file" accept=".zip" required disabled={task.busy} onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></Field>
          <Field label={t("目标工作区名称（可选）", "Target workspace name (optional)")}><Input value={name} disabled={overwrite || task.busy} onChange={(e) => setName(e.target.value)} /></Field>
          <label className="flex items-start gap-2 text-[13px]">
            <input type="checkbox" className="mt-0.5" checked={overwrite} disabled={task.busy} onChange={(e) => setOverwrite(e.target.checked)} />
            {t("覆盖当前工作区", "Overwrite current workspace")}
          </label>
          {overwrite && <p className="text-xs text-danger-ink">{t("恢复将替换当前工作区的数据。请先下载备份以保留现有内容。", "Restore replaces the current workspace data. Download a backup first to keep its contents.")}</p>}
          <div className="flex items-center gap-3">
            <Button size="sm" type="submit" variant={overwrite ? "danger" : "primary"} disabled={!file || task.busy}>{task.busy ? t("处理中…", "Working…") : t("恢复工作区", "Restore workspace")}</Button>
            <Feedback error={task.error} message={message} />
          </div>
        </form>
      </SettingsGroup>
    </>
  );
}

export function GeneralPane({ t }: { t: Translate }) {
  const { themePreference, setThemePreference, locale, toggleLocale, defaultEntryPage, setDefaultEntryPage,
    inspectOnSelect, toggleInspectOnSelect, showMiniMap, toggleMiniMap } = useWorkspaceStore();
  const themes: Array<[ThemePreference, string]> = [
    ["system", t("跟随系统", "System")], ["light", t("浅色", "Light")], ["dark", t("深色", "Dark")],
  ];
  return <>
    <SettingsGroup title={t("外观主题", "Appearance")} data-setting="theme">
      <div className="prefs-appearance">
        <div className="prefs-themes mt-0">
          {themes.map(([value, label]) => <button key={value} aria-pressed={themePreference === value}
            onClick={() => setThemePreference(value)}>
            <span className="prefs-preview" data-mode={value} aria-hidden>
              {(value === "system" ? ["light", "dark"] : [value]).map(mode =>
                <span className="prefs-sample" key={mode} data-palette={mode}>
                  <span><i /><i /><i /></span>
                  <span><i /><i /><i /></span>
                  <span><i /><i /><i /></span>
                </span>)}
            </span>
            <span>{label}{themePreference === value && <Check size={14} />}</span>
          </button>)}
        </div>
      </div>
    </SettingsGroup>
    <SettingsGroup title={t("偏好与启动", "Preferences & startup")}>
      <SettingsRow
        data-setting="language"
        label={t("界面语言", "Language")}
        control={
          <SelectMenu ariaLabel={t("界面语言", "Language")} value={locale} align="end"
            onSelect={v => { if (v !== locale) toggleLocale(); }}
            options={[{ value: "zh", label: "简体中文" }, { value: "en", label: "English" }]} />
        }
      />
      <SettingsRow
        data-setting="startup"
        label={t("默认启动入口", "Default landing page")}
        description={t("用于新项目。已有项目优先恢复上次页面，直接链接优先。", "For new projects. Existing projects restore the last page. Direct links take priority.")}
        control={
          <SelectMenu<DefaultEntryPage> ariaLabel={t("默认启动入口", "Default landing page")} align="end"
            value={defaultEntryPage} onSelect={setDefaultEntryPage}
            options={[{ value: "bots", label: t("Bot 主页", "Bot home") }, { value: "canvas", label: t("独立画布", "Standalone canvas") }]} />
        }
      />
    </SettingsGroup>
    <SettingsGroup title={t("画布交互", "Canvas behavior")}>
      <SettingsRow
        data-setting="inspect"
        label={t("单击显示节点详情", "Inspect nodes on click")}
        description={t("在 Bot 画布内选中节点时展开右栏。关闭后仍可双击编辑。", "Open the inspector when selecting a node in Bot Home. Double-click always works.")}
        control={
          <Switch
            checked={inspectOnSelect}
            aria-label={t("单击显示节点详情", "Inspect nodes on click")}
            onCheckedChange={toggleInspectOnSelect}
          />
        }
      />
      <SettingsRow
        data-setting="minimap"
        label={t("画布小地图", "Canvas minimap")}
        description={t("中栏宽度不足时自动隐藏。", "Hides when the center pane is too narrow.")}
        control={
          <Switch
            checked={showMiniMap}
            aria-label={t("画布小地图", "Canvas minimap")}
            onCheckedChange={toggleMiniMap}
          />
        }
      />
    </SettingsGroup>
  </>;
}
