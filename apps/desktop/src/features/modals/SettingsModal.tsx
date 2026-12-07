import { useEffect, useState, type FormEvent, type ReactNode } from "react";

import { downloadBlob, type MemCanvasApiClient } from "../../api/client";
import type {
  CanvasMarkdownExport,
  CodingAgentId,
  CodingPreferences,
  ConfigureProviderRequest,
  ProviderAdapter,
  ProviderInfo,
  ProviderProbe,
  SaveSkillRequest,
  SkillTemplateModel,
} from "../../api/types";
import { Badge, Button, Dialog, Input, SegmentedControl, SelectMenu, Textarea } from "../../components/ui";
import { isTauriRuntime, setSecret } from "../../platform/bridge";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useModalStore, type SettingsModalTab } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

type Translate = (zh: string, en: string) => string;
type TabProps = { api: MemCanvasApiClient; t: Translate };

const section = "space-y-3";
const divider = "space-y-3 border-t border-border-subtle pt-4";
const heading = "text-sm font-semibold text-ink-primary";
const hint = "text-xs leading-relaxed text-ink-secondary";

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="grid gap-1.5 text-[13px] font-medium text-ink-primary">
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

const ADAPTER_PLACEHOLDERS: Record<ProviderAdapter, string> = {
  openai_compat: "https://example.com/v1",
  anthropic: "https://api.anthropic.com/v1",
  gemini: "https://generativelanguage.googleapis.com/v1beta",
};

function ProviderEditor({ api, t, provider, onSaved }: TabProps & { provider?: ProviderInfo; onSaved: (name: string) => void }) {
  const [name, setName] = useState(provider?.name ?? "");
  const [adapter, setAdapter] = useState<ProviderAdapter>(provider?.adapter ?? "openai_compat");
  const [baseUrl, setBaseUrl] = useState(provider?.base_url ?? "");
  const [apiKey, setApiKey] = useState("");
  const [persist, setPersist] = useState(false);
  const [probe, setProbe] = useState<ProviderProbe | null>(null);
  const [testing, setTesting] = useState(false);
  const [message, setMessage] = useState("");
  const { busy, run, error } = useTask();
  const refreshProviders = useWorkspaceStore((s) => s.refreshProviders);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const save = (clear: boolean) => run(async () => {
    setProbe(null);
    setMessage("");
    const body: ConfigureProviderRequest = {
      name: (provider?.name ?? name).trim(),
      adapter: clear ? undefined : adapter,
      base_url: clear ? undefined : baseUrl.trim(),
      persist: !clear && persist,
      ...(clear ? { clear_api_key: true } : apiKey.trim() ? { api_key: apiKey.trim() } : {}),
    };
    if (!provider && useWorkspaceStore.getState().providers.some((item) => item.name === body.name)) {
      throw new Error(t("该服务商已存在，请从列表中选择。", "This provider already exists. Select it from the list."));
    }
    const saved = await api.configureProvider(body);
    let keychainFailed = false;
    if (isTauriRuntime() && (clear || body.api_key)) {
      try {
        await setSecret(`provider_api_key:${saved.name}`, body.api_key ?? "");
      } catch {
        keychainFailed = true;
      }
    }
    setApiKey("");
    if (keychainFailed) {
      pushToast(clear
        ? t("本次会话的密钥已清除。系统钥匙串清除失败，旧密钥可能在重启后恢复。",
            "The session key was cleared. The old key may return on restart because Keychain could not be updated.")
        : t("密钥已在本次会话生效。系统钥匙串保存失败，重启后需重新输入。",
            "The key is active for this session. Keychain could not save it, so re-enter it after restarting."),
      "error");
    }
    await refreshProviders();
    onSaved(saved.name);
    setMessage(clear ? t("已清除覆盖密钥", "Override key cleared") : t("已保存服务商设置", "Provider settings saved"));
  });

  return (
    <form className={section} onSubmit={(event) => { event.preventDefault(); void save(false); }}>
      {!provider && (
        <Field label={t("服务商名称", "Provider name")}>
          <Input required value={name} onChange={(e) => setName(e.target.value)} placeholder="local-openai" />
        </Field>
      )}
      <div className="grid gap-1.5 text-[13px] font-medium text-ink-primary">
        <span>{t("协议适配器", "Protocol adapter")}</span>
        <SelectMenu
          ariaLabel={t("协议适配器", "Protocol adapter")}
          value={adapter}
          onSelect={(next) => setAdapter(next as ProviderAdapter)}
          className="w-full"
          options={[
            { value: "openai_compat", label: t("OpenAI 兼容", "OpenAI-compatible") },
            { value: "anthropic", label: t("Anthropic 原生（Prompt Caching）", "Anthropic Native (Prompt Caching)") },
            { value: "gemini", label: t("Gemini 原生", "Gemini Native") },
          ]}
        />
      </div>
      <Field label={t("API 基础 URL", "API base URL")}>
        <Input type="url" required value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder={ADAPTER_PLACEHOLDERS[adapter]} />
      </Field>
      <Field label={t("新 API 密钥", "New API key")}>
        <Input type="password" autoComplete="new-password" value={apiKey} onChange={(e) => setApiKey(e.target.value)} />
      </Field>
      <label className="flex items-start gap-2 text-[13px] text-ink-primary">
        <input type="checkbox" className="mt-0.5" checked={persist} onChange={(e) => setPersist(e.target.checked)} />
        <span>{t("将非密钥端点配置保存到 ~/.memcanvas/providers.toml", "Save non-secret endpoint to ~/.memcanvas/providers.toml")}</span>
      </label>
      <p className={hint}>
        {isTauriRuntime()
          ? t("API 密钥保存在系统钥匙串中，并加载到会话内存。", "API keys are stored in the OS Keychain and loaded into session memory.")
          : t("API 密钥仅保存在服务端会话内存中。", "API keys are kept in server session memory.")}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" type="submit" variant="primary" disabled={busy}>{busy ? t("处理中…", "Working…") : t("保存服务商", "Save provider")}</Button>
        {provider && (
          <>
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => void save(true)}>{t("清除覆盖密钥", "Clear override key")}</Button>
            <Button size="sm" disabled={busy || testing} onClick={() => {
              setTesting(true);
              setProbe(null);
              void api.pingProvider({ provider: provider.name })
                .then(setProbe)
                .catch((err: unknown) => setProbe({
                  ok: false, provider: provider.name, base_url: provider.base_url,
                  configured: provider.configured, model_count: 0, sample_models: [],
                  latency_ms: 0, tool_call_ok: null,
                  error: err instanceof Error ? err.message : String(err),
                }))
                .finally(() => setTesting(false));
            }}>{testing ? t("测试中…", "Testing…") : t("测试连接", "Test connection")}</Button>
          </>
        )}
      </div>
      {probe && (
        <div role="status" className="flex flex-wrap items-center gap-2 text-xs text-ink-secondary">
          <Badge tone={probe.ok ? "success" : "danger"}>{probe.ok ? t("连接成功", "Connected") : t("连接失败", "Connection failed")}</Badge>
          <span>{probe.ok ? t(`${probe.latency_ms} ms · ${probe.model_count} 个模型`, `${probe.latency_ms} ms · ${probe.model_count} models`) : probe.error}</span>
        </div>
      )}
      <Feedback error={error} message={message} />
    </form>
  );
}

function ProvidersTab({ api, t }: TabProps) {
  const providers = useWorkspaceStore((s) => s.providers);
  const selectedProvider = useWorkspaceStore((s) => s.selectedProvider);
  const [selection, setSelection] = useState(selectedProvider);
  const provider = providers.find((item) => item.name === selection) ?? (selection === "" ? undefined : providers[0]);
  const adapterTag = (value?: ProviderAdapter) =>
    value === "anthropic" ? "Anthropic" : value === "gemini" ? "Gemini" : "OpenAI";
  const options = providers.map((item) => ({
    value: item.name,
    label: item.name,
    description: `${item.source === "builtin" ? t("内置", "Built-in") : t("自定义", "Custom")} · ${adapterTag(item.adapter)}`,
  }));
  options.push({ value: "", label: t("添加自定义服务商", "Add custom provider"), description: "" });

  return (
    <div className={section}>
      <SelectMenu
        ariaLabel={t("选择服务商", "Choose provider")}
        value={provider?.name ?? ""}
        options={options}
        onSelect={setSelection}
        className="w-full"
      />
      <ProviderEditor key={provider?.name ?? ""} api={api} t={t} provider={provider} onSaved={setSelection} />
    </div>
  );
}

const emptySkill: SaveSkillRequest = { name: "", description: "", prompt_guidance: "" };

function SkillsEditor({ api, t }: TabProps) {
  const skills = useWorkspaceStore((s) => s.skills);
  const refreshSkills = useWorkspaceStore((s) => s.refreshSkills);
  const [draft, setDraft] = useState<SaveSkillRequest | null>(null);
  const { busy, error, run } = useTask();
  const edit = (skill: SkillTemplateModel) => setDraft({
    slug: skill.id.slice("ws:".length), name: skill.name, description: skill.description, prompt_guidance: skill.prompt_guidance,
  });
  const save = (event: FormEvent) => {
    event.preventDefault();
    if (!draft) return;
    void run(async () => {
      const saved = await api.saveSkill({ ...draft, name: draft.name.trim() });
      await refreshSkills();
      edit(saved);
    });
  };
  return (
    <section className={divider}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className={heading}>{t("工作区技能", "Workspace skills")}</h2>
        <Button size="sm" disabled={busy} onClick={() => setDraft(emptySkill)}>{t("新建技能", "New skill")}</Button>
      </div>
      <ul className="divide-y divide-border-subtle">
        {skills.filter((skill) => skill.source === "workspace").map((skill) => (
          <li key={skill.id} className="flex items-center justify-between gap-2 py-1.5">
            <div className="min-w-0 break-words">
              <p className="text-[13px] font-medium">{skill.name}</p>
              {skill.description && <p className={hint}>{skill.description}</p>}
            </div>
            <div className="flex shrink-0 gap-1">
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => edit(skill)}>{t("编辑", "Edit")}</Button>
              <Button size="sm" variant="danger" disabled={busy} onClick={() => void run(async () => {
                await api.deleteSkill(skill.id);
                await refreshSkills();
                if (draft?.slug === skill.id.slice("ws:".length)) setDraft(null);
              })}>{t("删除", "Delete")}</Button>
            </div>
          </li>
        ))}
      </ul>
      {draft && (
        <form className="space-y-3 rounded-md border border-border-subtle p-3" onSubmit={save}>
          <Field label={t("技能名称", "Skill name")}><Input required value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></Field>
          <Field label={t("技能描述", "Skill description")}><Input value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} /></Field>
          <Field label={t("提示词指南", "Prompt guidance")}><Textarea required rows={4} value={draft.prompt_guidance} onChange={(e) => setDraft({ ...draft, prompt_guidance: e.target.value })} /></Field>
          <div className="flex gap-2">
            <Button size="sm" variant="primary" type="submit" disabled={busy || !draft.name.trim() || !draft.prompt_guidance.trim()}>{t("保存技能", "Save skill")}</Button>
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => setDraft(null)}>{t("取消", "Cancel")}</Button>
          </div>
        </form>
      )}
      <Feedback error={error} />
      <details className="text-[13px] text-ink-secondary">
        <summary className="cursor-pointer font-medium">{t("内置技能（只读）", "Built-in skills (read-only)")}</summary>
        <ul className="space-y-2 py-2">
          {skills.filter((skill) => skill.source === "builtin").map((skill) => (
            <li key={skill.id}><p className="font-medium text-ink-primary">{skill.name}</p><p className={hint}>{skill.description}</p></li>
          ))}
        </ul>
      </details>
    </section>
  );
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
    <>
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
      <SkillsEditor api={api} t={t} />
    </>
  );
}

const cliNames: Record<CodingAgentId, string> = { claude: "Claude Code", codex: "Codex", agy: "Antigravity (agy)", dsh: "DSH", custom: "Custom" };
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
        defaultExecutionMode: saved.default_execution_mode,
        ...(workspace?.repo ? { workspace: {
          ...workspace,
          repo: {
            ...workspace.repo,
            preferred_coding_agent: saved.preferred_coding_agent,
            default_execution_mode: saved.default_execution_mode,
            auto_sync_drift_after_code_run: saved.auto_sync_drift_after_code_run,
          },
        } } : {}),
      }));
      setMessage(t("已保存编码代理设置", "Coding preferences saved"));
    });
  };
  if (!draft) return <Feedback error={loadError} message={t("正在读取编码代理设置…", "Loading coding preferences…")} />;
  const agentLabel = (id: CodingAgentId) => id === "custom" ? t("自定义", "Custom") : cliNames[id];
  return (
    <form className={section} onSubmit={save}>
      <fieldset disabled={busy} className="grid gap-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <p className="text-[13px] font-medium">{t("默认编码代理", "Preferred coding agent")}</p>
            <SelectMenu ariaLabel={t("默认编码代理", "Preferred coding agent")} className="w-full"
              value={draft.preferred_coding_agent} options={cliIds.map((id) => ({ value: id, label: agentLabel(id) }))}
              onSelect={(preferred_coding_agent) => setDraft({ ...draft, preferred_coding_agent })} />
          </div>
          <div className="space-y-1.5">
            <p className="text-[13px] font-medium">{t("默认执行模式", "Default execution mode")}</p>
            <SegmentedControl ariaLabel={t("默认执行模式", "Default execution mode")} fullWidth value={draft.default_execution_mode}
              options={[{ value: "direct", label: t("直接", "Direct") }, { value: "worktree", label: "Worktree" }]}
              onChange={(default_execution_mode) => setDraft({ ...draft, default_execution_mode })} />
          </div>
        </div>
        <label className="flex items-start gap-2 text-[13px]">
          <input type="checkbox" className="mt-0.5" checked={draft.auto_sync_drift_after_code_run}
            onChange={(e) => setDraft({ ...draft, auto_sync_drift_after_code_run: e.target.checked })} />
          {t("编码任务结束后自动检测代码漂移", "Detect drift automatically after coding runs")}
        </label>
        <section className={divider}>
          <h2 className={heading}>{t("CLI 可执行文件路径", "CLI executable paths")}</h2>
          {cliIds.map((id) => {
            const agent = agents.find((item) => item.id === id);
            return (
              <div key={id} className="grid items-end gap-1 sm:grid-cols-[minmax(0,1fr)_auto] sm:gap-3">
                <Field label={agentLabel(id)}>
                  <Input value={draft.cli_overrides[id] ?? ""} placeholder={agent?.executable ?? t("自动发现", "Auto-discover")}
                    onChange={(e) => setDraft({ ...draft, cli_overrides: { ...draft.cli_overrides, [id]: e.target.value } })} />
                </Field>
                <Badge className="mb-1 max-w-full justify-self-start overflow-hidden" tone={agent?.available ? "success" : "neutral"}>
                  <span className="truncate" title={agent?.version ?? undefined}>{probing ? t("检测中…", "Probing…")
                    : agent?.available ? agent.version || t("可用", "Available") : t("未发现", "Unavailable")}</span>
                </Badge>
              </div>
            );
          })}
        </section>
      </fieldset>
      <Button size="sm" type="submit" variant="primary" disabled={busy}>{t("保存编码设置", "Save coding preferences")}</Button>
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
      <section className={section}>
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
      <section className={divider}>
        <h2 className={heading}>{t("工作区备份", "Workspace backup")}</h2>
        <Button size="sm" disabled={task.busy} onClick={() => void task.run(async () => {
          setMessage("");
          await backup();
          setMessage(t("已发起 ZIP 下载", "ZIP download started"));
        })}>{t("下载工作区 ZIP", "Download workspace ZIP")}</Button>
      </section>
      <form className={divider} onSubmit={(e) => {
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

export function SettingsModal() {
  const open = useModalStore((s) => s.settingsModalOpen);
  const tab = useModalStore((s) => s.settingsModalTab);
  const openTab = useModalStore((s) => s.openSettingsModal);
  const close = useModalStore((s) => s.closeSettingsModal);
  const api = useWorkspaceStore((s) => s.client);
  const workspaceDir = useWorkspaceStore((s) => s.workspace?.workspace_dir);
  const locale = useWorkspaceStore((s) => s.locale);
  const t: Translate = (zh, en) => locale === "zh" ? zh : en;
  const title = t("设置", "Settings");
  const tabs: Array<{ value: SettingsModalTab; label: string }> = [
    { value: "providers", label: t("服务商", "Providers") },
    { value: "memory", label: t("记忆与技能", "Memory & skills") },
    { value: "coding", label: t("编码代理", "Coding agents") },
    { value: "backup", label: t("导出与备份", "Export & backup") },
  ];
  return (
    <Dialog open={open} onClose={close} title={title} closeLabel={t("关闭设置", "Close settings")}>
      <div className="sticky top-0 z-10 border-b border-border-subtle bg-surface px-5 py-2.5">
        <SegmentedControl ariaLabel={title} options={tabs} value={tab} onChange={openTab} fullWidth />
      </div>
      <div key={workspaceDir} role="tabpanel" aria-label={tabs.find((item) => item.value === tab)?.label} className="space-y-4 px-5 py-4">
        {!api ? <Feedback message={t("正在连接服务…", "Connecting to server…")} /> : <>
          {tab === "providers" && <ProvidersTab api={api} t={t} />}
          {tab === "memory" && <MemoryTab api={api} t={t} />}
          {tab === "coding" && <CodingTab api={api} t={t} />}
          {tab === "backup" && <BackupTab t={t} />}
        </>}
      </div>
    </Dialog>
  );
}
