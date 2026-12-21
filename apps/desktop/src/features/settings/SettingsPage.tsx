import { Check, ChevronRight, FolderOpen, Terminal, X } from "lucide-react";
import { SettingsNavigation, settingsPanes } from "./SettingsNavigation";
import { ShortcutList } from "../modals/KeyboardShortcutsModal";
import { AgentAccounts } from "./AgentAccounts";
import "./settings.css";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";

import { downloadBlob, type MemCanvasApiClient } from "../../api/client";
import type {
  CanvasMarkdownExport,
  CodingAgentId,
  CodingPreferences,
} from "../../api/types";
import {
  Button,
  isImeComposing,
  Input,
  SelectMenu,
  Textarea,
  type ThemePreference,
} from "../../components/ui";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useModalStore, type SettingsModalTab } from "../../stores/useModalStore";
import { useWorkspaceStore, type DefaultEntryPage } from "../../stores/useWorkspaceStore";

type Translate = (zh: string, en: string) => string;
type TabProps = { api: MemCanvasApiClient; t: Translate };

const section = "space-y-3";
const divider = "space-y-3 border-t border-border-subtle pt-4";
const heading = "text-sm font-semibold text-ink-primary";
const hint = "text-xs leading-relaxed text-ink-secondary";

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

function Feedback({ error, message }: { error?: string; message?: string }) {
  if (error) return <p role="alert" className="text-xs text-danger-ink">{error}</p>;
  if (message) return <p role="status" className={hint}>{message}</p>;
  return null;
}

function MemoryTab({ api, t }: TabProps) {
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
    <div data-setting={content !== null || loadError ? "memory" : undefined}>
      <form className={section} onSubmit={(e) => {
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
        <Button size="sm" type="submit" variant="primary" disabled={content === null || busy}>{t("保存记忆", "Save memory")}</Button>
        <Feedback error={loadError || error} message={content === null
          ? t("正在读取记忆…", "Loading memory…")
          : savedBytes === null ? undefined : t(`已保存 ${savedBytes} 字节`, `Saved ${savedBytes} bytes`)} />
      </form>
    </div>
  );
}

const cliNames: Record<CodingAgentId, string> = { codex: "Codex", claude: "Claude Code", gemini: "Gemini CLI", agy: "Antigravity (agy)", dsh: "DSH", custom: "Custom" };
const cliIds = Object.keys(cliNames) as CodingAgentId[];

function CodingTab({ api, t }: TabProps) {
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
      const saved = await api.updateCodingPreferences({ ...draft, cli_overrides });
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
        <div data-setting="agent" className="prefs-row">
          <div>
            <h3>{t("默认 Agent", "Default agent")}</h3>
            <p>{t("用于本项目的新对话。已有对话沿用上次选择。", "For new chats in this project. Existing chats keep their agent.")}</p>
          </div>
          <SelectMenu ariaLabel={t("默认 Agent", "Default agent")} align="end"
            value={draft.preferred_coding_agent}
            options={cliIds.map(id => ({ value: id, label: agentLabel(id),
              disabled: !agents.some(a => a.id === id && a.available) && !draft.cli_overrides[id]?.trim() }))}
            onSelect={(preferred_coding_agent) => setDraft({ ...draft, preferred_coding_agent })} />
        </div>
        <label data-setting="drift" className="mb-4 flex items-center gap-2 text-[13px]">
          <input type="checkbox" className="mt-0.5" checked={draft.auto_sync_drift_after_code_run}
            onChange={(e) => setDraft({ ...draft, auto_sync_drift_after_code_run: e.target.checked })} />
          {t("编码任务结束后自动检测代码漂移", "Detect drift automatically after coding runs")}
        </label>
        <section data-setting="paths">
          <div className="prefs-row" data-setting="refresh">
            <div>
              <h3>{t("本机命令行工具", "Local command-line tools")}</h3>
              <p>{t("沿用各工具的登录和默认模型。首次使用请在终端登录。", "Uses each CLI’s sign-in and default model. Sign in from your terminal first.")}</p>
            </div>
            <Button type="button" size="sm" disabled={probing} onClick={() => void refreshCodingAgents(true)}>
              {probing ? t("检测中…", "Scanning…") : t("重新检测", "Scan again")}
            </Button>
          </div>
          {cliIds.map((id) => {
            const agent = agents.find((item) => item.id === id);
            return (
              <details key={id} data-setting={"cli-" + id} className="prefs-agent">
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
                  {(id === "codex" || id === "claude" || id === "gemini") && <p className={hint}>
                    {t("终端登录命令", "Sign in from a terminal")} <code>{id === "codex" ? "codex login" : id === "claude" ? "claude auth login" : "gemini"}</code>
                    {id === "codex" ? t(" · 对话默认使用 App Server", " · Chats use App Server by default") : id === "gemini" ? t(" · 对话使用 ACP 协议", " · Chats use ACP") : ""}
                  </p>}
                </div>
              </details>
            );
          })}
        </section>
      </fieldset>
      <Button size="sm" type="submit" variant="primary" disabled={busy}>{t("保存 Agent 设置", "Save agent preferences")}</Button>
      <Feedback error={error} message={message} />
    </form>
  );
}

function BackupTab({ t }: { t: Translate }) {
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
      <section data-setting="export" className={section}>
        <h2 className={heading}>{t("导出画布", "Canvas export")}</h2>
        <p className={hint}>{activeCanvasId
          ? t("Markdown 文件包含画布内容和 Mermaid 图。", "The Markdown file includes canvas content and a Mermaid diagram.")
          : t("打开画布后即可导出。", "Open a canvas to export it.")}</p>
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
      </section>
      <section data-setting="backup" className={divider}>
        <h2 className={heading}>{t("工作区备份", "Workspace backup")}</h2>
        <Button size="sm" disabled={task.busy} onClick={() => void task.run(async () => {
          setMessage("");
          await backup();
          setMessage(t("已发起 ZIP 下载", "ZIP download started"));
        })}>{t("下载工作区 ZIP", "Download workspace ZIP")}</Button>
      </section>
      <form data-setting="restore" className={divider} onSubmit={(e) => {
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
        <h2 className={heading}>{t("从 ZIP 恢复", "Restore from ZIP")}</h2>
        <Field label={t("备份文件", "Backup file")}><Input type="file" accept=".zip" required disabled={task.busy} onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></Field>
        <Field label={t("目标工作区名称（可选）", "Target workspace name (optional)")}><Input value={name} disabled={overwrite || task.busy} onChange={(e) => setName(e.target.value)} /></Field>
        <label className="flex items-start gap-2 text-[13px]">
          <input type="checkbox" className="mt-0.5" checked={overwrite} disabled={task.busy} onChange={(e) => setOverwrite(e.target.checked)} />
          {t("覆盖当前工作区", "Overwrite current workspace")}
        </label>
        {overwrite && <p className="text-xs text-danger-ink">{t("恢复将替换当前工作区的数据。请先下载备份以保留现有内容。", "Restore replaces the current workspace data. Download a backup first to keep its contents.")}</p>}
        <Button size="sm" type="submit" variant={overwrite ? "danger" : "primary"} disabled={!file || task.busy}>{task.busy ? t("处理中…", "Working…") : t("恢复工作区", "Restore workspace")}</Button>
        <Feedback error={task.error} message={message} />
      </form>
    </>
  );
}

function GeneralPane({ t }: { t: Translate }) {
  const { themePreference, setThemePreference, locale, toggleLocale, defaultEntryPage, setDefaultEntryPage,
    inspectOnSelect, toggleInspectOnSelect, showMiniMap, toggleMiniMap } = useWorkspaceStore();
  const themes: Array<[ThemePreference, string]> = [
    ["system", t("跟随系统", "System")], ["light", t("浅色", "Light")], ["dark", t("深色", "Dark")],
  ];
  return <>
    <section data-setting="theme" className="prefs-appearance">
      <h3>{t("外观主题", "Appearance")}</h3>
      <div className="prefs-themes">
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
    </section>
    <div className="prefs-row" data-setting="language">
      <h3>{t("界面语言", "Language")}</h3>
      <SelectMenu ariaLabel={t("界面语言", "Language")} value={locale} align="end"
        onSelect={v => { if (v !== locale) toggleLocale(); }}
        options={[{value:"zh", label:"简体中文"}, {value:"en", label:"English"}]} />
    </div>
    <div className="prefs-row" data-setting="startup">
      <div><h3>{t("默认启动入口", "Default landing page")}</h3>
        <p>{t("用于新项目。已有项目优先恢复上次页面，直接链接优先。", "For new projects. Existing projects restore the last page. Direct links take priority.")}</p>
      </div>
      <SelectMenu<DefaultEntryPage> ariaLabel={t("默认启动入口", "Default landing page")} align="end"
        value={defaultEntryPage} onSelect={setDefaultEntryPage}
        options={[{value:"bots", label:t("Bot 主页", "Bot home")}, {value:"canvas", label:t("独立画布", "Standalone canvas")}]} />
    </div>
    <div className="prefs-row" data-setting="inspect">
      <div><h3>{t("单击显示节点详情", "Inspect nodes on click")}</h3>
        <p>{t("在 Bot 画布内选中节点时展开右栏。关闭后仍可双击编辑。", "Open the inspector when selecting a node in Bot Home. Double-click always works.")}</p>
      </div>
      <button role="switch" aria-checked={inspectOnSelect} aria-label={t("单击显示节点详情", "Inspect nodes on click")}
        onClick={toggleInspectOnSelect} />
    </div>
    <div className="prefs-row" data-setting="minimap">
      <div><h3>{t("画布小地图", "Canvas minimap")}</h3>
        <p>{t("中栏宽度不足时自动隐藏。", "Hides when the center pane is too narrow.")}</p>
      </div>
      <button role="switch" aria-checked={showMiniMap} aria-label={t("画布小地图", "Canvas minimap")} onClick={toggleMiniMap} />
    </div>
  </>;
}

function Pane({ id, t, choose }: { id: SettingsModalTab; t: Translate; choose: (id: SettingsModalTab, target?: string) => void }) {
  const api = useWorkspaceStore(s => s.client);
  const zh = useWorkspaceStore(s => s.locale === "zh");
  if (id === "general") return <GeneralPane t={t} />;
  if (id === "shortcuts") return <div data-setting="shortcuts"><ShortcutList zh={zh} /></div>;
  if (!api) return <Feedback message={t("正在连接服务…", "Connecting to server…")} />;
  if (id === "accounts") return <AgentAccounts api={api} t={t} configure={id => choose("coding", "cli-" + id)} />;
  if (id === "memory") return <MemoryTab api={api} t={t} />;
  if (id === "coding") return <CodingTab api={api} t={t} />;
  return <BackupTab t={t} />;
}

function SettingsContent({ t }: { t: Translate }) {
  const tab = useModalStore(s => s.settingsModalTab);
  const openTab = useModalStore(s => s.openSettingsModal);
  const zh = useWorkspaceStore(s => s.locale === "zh");
  const workspace = useWorkspaceStore(s => s.workspace);
  const [visited, setVisited] = useState<SettingsModalTab[]>([tab]);
  const item = useModalStore(s => s.settingsItem);
  const [location, setLocation] = useState<{ id: SettingsModalTab; target: string } | undefined>(
    () => tab === "coding" && item && cliIds.some(id => id === item) ? {id: tab, target: "cli-" + item} : undefined
  );
  const content = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!location || location.id !== tab || !content.current) return;
    const panel = content.current;
    // CLI preferences may arrive after a search jump.
    let located: HTMLElement | undefined;
    const focusTarget = () => {
      const row = panel.querySelector<HTMLElement>('[data-setting="' + location.target + '"]');
      if (!row) return false;
      if (row instanceof HTMLDetailsElement) row.open = true;
      row.scrollIntoView?.({ block: "nearest" });
      located = row;
      row.setAttribute("data-located", "");
      const field = row.querySelector<HTMLElement>("button[aria-pressed=true]") ??
        row.querySelector<HTMLElement>("input:enabled, textarea:enabled, button:enabled");
      if (!field) row.tabIndex = -1;
      (field ?? row).focus({ preventScroll: true });
      return true;
    };
    // A late response must not pull the user back after they move focus.
    const search = panel.closest(".prefs-layout")?.querySelector<HTMLInputElement>(".prefs-search input");
    const previousFocus = document.activeElement?.closest(".prefs-layout") ? document.activeElement : search;
    const previousQuery = search?.value;
    const observer = new MutationObserver(() => {
      if (document.activeElement !== previousFocus || previousQuery !== search?.value || focusTarget()) observer.disconnect();
    });
    if (!focusTarget()) observer.observe(panel, {
      childList: true, subtree: true, attributes: true, attributeFilter: ["data-setting"],
    });
    return () => {
      observer.disconnect();
      located?.removeAttribute("data-located");
    };
  }, [location, tab]);

  const current = settingsPanes.find(p => p.id === tab)!;
  const close = useModalStore(s => s.closeSettingsModal);
  function choose(id: SettingsModalTab, target?: string) {
    setVisited(prev => prev.includes(id) ? prev : [...prev, id]);
    setLocation(target ? {id, target} : undefined);
    openTab(id);
  }
  return <main aria-label={t("设置", "Settings")} className="prefs-layout" onKeyDown={e => {
    if (e.defaultPrevented || isImeComposing(e) || document.querySelector("dialog[open], .mc-popover-menu")) return;
    if (e.key === "Escape") {
      e.preventDefault();
      close();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
      e.preventDefault();
      const search = e.currentTarget.querySelector<HTMLInputElement>(".prefs-search input");
      search?.focus();
      search?.select();
    }
  }}>
    <div className="prefs-titlebar" data-tauri-drag-region />
    <SettingsNavigation zh={zh} tab={tab} choose={choose} />
    <div className="prefs-content" ref={content}>
      <div className="prefs-breadcrumb" data-tauri-drag-region>
        {t("设置", "Settings")}<ChevronRight size={14} /><strong>{zh ? current.zh : current.en}</strong>
        <button aria-label={t("关闭设置", "Close settings")} onClick={close}><X size={17} /></button>
      </div>
      {settingsPanes.map(({ id, zh: cn, en, group }) => {
        const active = id === tab;
        return <section role="tabpanel" id={"prefs-" + id} aria-label={zh ? cn : en}
          tabIndex={0} key={id} hidden={!active}>
          <header><h2>{id === "accounts" ? t("AI 账户", "AI accounts") : zh ? cn : en}</h2>
            {id === "accounts" && <span>{t("当前设备", "This device")}</span>}
            {(group === "project" || id === "coding") && <span title={workspace?.workspace_dir}><FolderOpen size={14} /><b>{workspace?.name || t("当前项目", "Current project")}</b></span>}
          </header>
          {/* Preserve drafts, but never reuse restore authorization or background account probes. */}
          {(active || (id !== "advanced" && id !== "accounts" && visited.includes(id))) && <Pane id={id} t={t} choose={choose} />}
        </section>;
      })}
    </div>
  </main>;
}

export function SettingsPage() {
  const workspaceDir = useWorkspaceStore(s => s.workspace?.workspace_dir);
  const locale = useWorkspaceStore(s => s.locale);
  const t: Translate = (zh, en) => locale === "zh" ? zh : en;
  return <SettingsContent key={workspaceDir} t={t} />;
}
