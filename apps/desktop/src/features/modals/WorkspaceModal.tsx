import { useState } from "react";

import type { ImportRepoRequest, InitFromRepoResponse } from "../../api/types";
import { buildCanvasHierarchyTree } from "../../components/canvasHierarchy";
import { Button, Dialog, Disclosure, Input, SelectMenu } from "../../components/ui";
import { findLocalWorkspace, isTauriRuntime, pickWorkspaceFolder } from "../../platform/bridge";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

export function WorkspaceModal() {
  const open = useModalStore((s) => s.workspaceModalOpen);
  const close = useModalStore((s) => s.closeWorkspaceModal);
  const advancedOpen = useModalStore((s) => s.workspaceAdvancedOpen);
  const zh = useWorkspaceStore((s) => s.locale === "zh");

  return (
    <Dialog open={open} onClose={close} title={zh ? "打开项目" : "Open Project"} size="sm">
      {open && <ProjectForm advancedOpen={advancedOpen} close={close} zh={zh} />}
    </Dialog>
  );
}

function ProjectForm({ advancedOpen, close, zh }: {
  advancedOpen: boolean;
  close: () => void;
  zh: boolean;
}) {
  const workspace = useWorkspaceStore((s) => s.workspace);
  const client = useWorkspaceStore((s) => s.client);
  const providers = useWorkspaceStore((s) => s.providers);
  const selectedProvider = useWorkspaceStore((s) => s.selectedProvider);
  const openSettings = useModalStore((s) => s.openSettingsModal);
  const [folder, setFolder] = useState("");
  const [blankName, setBlankName] = useState("");
  const [strategy, setStrategy] = useState<NonNullable<ImportRepoRequest["workspace_strategy"]>>("in_repo");
  const [mode, setMode] = useState<NonNullable<ImportRepoRequest["mode"]>>("auto");
  const [title, setTitle] = useState("");
  const [writeGuides, setWriteGuides] = useState(false);
  const [runAi, setRunAi] = useState(true);
  const [autoApply, setAutoApply] = useState(false);
  const [provider, setProvider] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const configured = providers.filter((item) => item.configured);
  const aiProvider = [provider, selectedProvider, configured[0]?.name]
    .find((name) => configured.some((item) => item.name === name));
  const blocked = !client || submitting;
  const t = (cn: string, en: string) => zh ? cn : en;

  const run = async (operation: () => Promise<void>) => {
    if (blocked) return;
    setError("");
    setSubmitting(true);
    try {
      await operation();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  const openExisting = async (directory: string) => {
    const store = useWorkspaceStore.getState();
    if (directory !== store.workspace?.workspace_dir) {
      const canvases = await store.openWorkspaceDir(directory);
      const edges = useWorkspaceStore.getState().workspace?.hierarchy_edges ?? [];
      await useCanvasStore.getState().selectCanvas(
        buildCanvasHierarchyTree(canvases, edges)[0]?.canvas.id ?? canvases[0]?.id ?? null
      );
    }
    close();
  };

  const finishInitialization = async (result: InitFromRepoResponse) => {
    await useCanvasStore.getState().selectCanvas(result.canvas_id);
    const prompt = result.suggested_onboarding_prompt?.trim();
    const { pushToast, selectProvider } = useWorkspaceStore.getState();
    const { prepareAgentSyncPrompt, startProjectAiAnalysis } = useInspectorStore.getState();
    const ready = t("项目画布已就绪", "Project canvas is ready");
    close();
    if (!runAi || !prompt) {
      pushToast(ready, "success");
      return;
    }
    const localizedPrompt = zh ? `${prompt}\n请使用中文撰写画布节点标题、架构说明、决策依据与最终总结。` : prompt;
    if (!aiProvider) {
      prepareAgentSyncPrompt(localizedPrompt);
      pushToast(t("项目画布已就绪，配置模型密钥后可继续 AI 分析", "Project canvas is ready. Configure a model key to run AI analysis."), "info");
      return;
    }
    const initWorkspace = useWorkspaceStore.getState().workspace?.workspace_dir;
    if (useWorkspaceStore.getState().selectedProvider !== aiProvider) {
      useInspectorStore.getState().setSelectedModel("");
      await selectProvider(aiProvider);
    }
    if (useWorkspaceStore.getState().workspace?.workspace_dir !== initWorkspace ||
      useCanvasStore.getState().activeCanvasId !== result.canvas_id) return;
    void startProjectAiAnalysis(localizedPrompt, { permissionMode: autoApply ? "auto" : "ask" });
  };

  const pathKey = (path: string) => path.replaceAll("\\", "/").replace(/\/+$/, "");
  const openFolder = () => run(async () => {
    const directory = folder.trim();
    if (!directory) return;
    const known = workspace?.known_workspaces?.find(({ workspace_dir }) => {
      const key = pathKey(workspace_dir);
      return key === pathKey(directory) || key === `${pathKey(directory)}/.memcanvas`;
    })?.workspace_dir;
    const existing = known
      ?? (workspace?.repo_root && pathKey(directory) === pathKey(workspace.repo_root) ? workspace.workspace_dir : undefined)
      ?? await findLocalWorkspace(directory, workspace?.workspaces_root);
    if (existing) return openExisting(existing);

    if (strategy === "central") {
      const basename = pathKey(directory).split("/").at(-1) ?? "";
      const stem = basename.replace(/[^A-Za-z0-9_.-]+/g, "_").replace(/^[._-]+|[._-]+$/g, "").slice(0, 80).replace(/\.+$/, "");
      const name = !stem || /^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)/i.test(stem) ? "project" : stem;
      if (workspace?.known_workspaces?.some((item) =>
        pathKey(item.workspace_dir).toLowerCase() === `${pathKey(workspace.workspaces_root ?? "")}/${name}`.toLowerCase()
      )) {
        throw new Error(t("集中存放位置已有同名工作区，请使用项目内存放。", "Central storage has a workspace with this name. Choose in-project storage."));
      }
    }

    const res = await useWorkspaceStore.getState().importRepo({
      repo_root: directory,
      workspace_strategy: strategy,
      mode,
      title: title.trim() || undefined,
      write_agent_guides: writeGuides,
    });
    if (res) await finishInitialization(res.init);
  });

  const createBlank = () => run(async () => {
    const clean = blankName.trim().replace(/[\\/:*?"<>|]+/g, "-").replace(/\s+/g, "-");
    if (!workspace?.workspaces_root) return;
    if (!clean || /^[.-]+$/.test(clean)) {
      throw new Error(t("请输入有效的项目名称。", "Enter a valid project name."));
    }
    const target = `${pathKey(workspace.workspaces_root)}/${clean}`;
    if (workspace.known_workspaces?.some((item) => pathKey(item.workspace_dir).toLowerCase() === target.toLowerCase())) {
      throw new Error(t("同名项目已存在，请使用其他名称。", "A project with that name exists. Choose another name."));
    }
    await openExisting(target);
  });

  const pickFolder = async () => {
    try {
      const picked = await pickWorkspaceFolder(t("选择项目文件夹", "Select Project Folder"));
      if (picked) setFolder(picked);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const initialize = () => run(async () => {
    const store = useWorkspaceStore.getState();
    const result = await store.initFromRepo({ mode, title: title.trim() || null, write_agent_guides: writeGuides });
    if (!result || store.workspace?.workspace_dir !== useWorkspaceStore.getState().workspace?.workspace_dir) return;
    await store.refreshWorkspaceLists();
    await finishInitialization(result);
  });

  return (
    <div className="space-y-4 p-5">
      <form className="space-y-2" onSubmit={(event) => { event.preventDefault(); void openFolder(); }}>
        <label htmlFor="project-folder" className="text-xs font-medium text-ink-primary">{t("本地项目文件夹", "Local project folder")}</label>
        <div className="flex gap-2">
          <Input id="project-folder" autoFocus value={folder} onChange={(event) => setFolder(event.target.value)}
            disabled={submitting} className="min-w-0 flex-1" placeholder="/path/to/project" />
          {isTauriRuntime() && (
            <Button size="md" disabled={submitting} onClick={() => void pickFolder()}>{t("浏览…", "Browse…")}</Button>
          )}
          <Button size="md" variant="primary" type="submit" disabled={blocked || !folder.trim()}>{t("打开项目", "Open Project")}</Button>
        </div>
      </form>

      <Disclosure
        className="border-t border-border-subtle pt-3"
        summary={t("新建空白项目", "New Blank Project")}
        summaryClassName="rounded-sm text-sm font-medium text-ink-secondary"
      >
        <form className="mt-2 flex gap-2" onSubmit={(event) => { event.preventDefault(); void createBlank(); }}>
          <Input aria-label={t("项目名称", "Project name")} placeholder={t("项目名称", "Project name")} value={blankName}
            onChange={(event) => setBlankName(event.target.value)} disabled={submitting} className="min-w-0 flex-1" />
          <Button size="md" type="submit" disabled={blocked || !workspace?.workspaces_root || !blankName.trim()}>
            {t("创建", "Create")}
          </Button>
        </form>
      </Disclosure>

      <Disclosure
        open={advancedOpen || undefined}
        className="border-t border-border-subtle pt-3"
        summary={t("高级", "Advanced")}
        summaryClassName="rounded-sm text-xs font-medium text-ink-secondary"
      >
        <fieldset disabled={submitting} className="mt-3 min-w-0 space-y-3 border-0 p-0">
          <div className="flex flex-wrap items-center gap-2">
            <SelectMenu ariaLabel={t("工作区存放位置", "Workspace location")} value={strategy} onSelect={setStrategy} options={[
                { value: "in_repo", label: t("项目内 .memcanvas/", "In project (.memcanvas/)") },
                { value: "central", label: t("集中存放", "Central storage") },
              ]} />
            <SelectMenu ariaLabel={t("扫描方式", "Scan mode")} value={mode} onSelect={setMode} options={[
              { value: "auto", label: t("自动扫描", "Automatic scan") },
              { value: "existing", label: t("扫描现有项目", "Scan existing project") },
              { value: "new", label: t("新项目骨架", "New project skeleton") },
            ]} />
          </div>
          <Input aria-label={t("画布标题（可选）", "Canvas title (optional)")} value={title} disabled={submitting}
            onChange={(event) => setTitle(event.target.value)} placeholder={t("画布标题（可选）", "Canvas title (optional)")} />
          <label className="flex items-center gap-2 text-xs text-ink-secondary">
            <input type="checkbox" className="accent-accent-primary" checked={writeGuides} disabled={submitting}
              onChange={(event) => setWriteGuides(event.target.checked)} />
            {t("写入 Agent 指南（.mcp.json、MEMCANVAS.md）", "Write agent guides (.mcp.json, MEMCANVAS.md)")}
          </label>
          <label className="flex items-center gap-2 text-xs text-ink-secondary">
            <input type="checkbox" className="accent-accent-primary" checked={runAi} disabled={submitting}
              onChange={(event) => setRunAi(event.target.checked)} />
            {t("初始化后运行 AI 架构分析", "Run AI architecture analysis after initialization")}
          </label>
          {runAi && (aiProvider ? (
            <div className="space-y-2 pl-4">
              <SelectMenu ariaLabel={t("AI 分析服务商", "AI analysis provider")} value={aiProvider} onSelect={setProvider}
                options={configured.map((item) => ({ value: item.name, label: item.name }))} />
              <label className="flex items-center gap-2 text-xs text-ink-secondary">
                <input type="checkbox" className="accent-accent-primary" checked={autoApply} disabled={submitting}
                  onChange={(event) => setAutoApply(event.target.checked)} />
                {t("自动应用 AI 更新", "Auto-apply AI updates")}
              </label>
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-2 pl-4 text-xs text-ink-secondary">
              {t("配置模型密钥后可运行 AI 分析。", "Add a model key to run AI analysis.")}
              <Button size="sm" variant="ghost" disabled={submitting} onClick={() => { close(); openSettings("providers"); }}>
                {t("配置模型", "Configure models")}
              </Button>
            </div>
          ))}
          {workspace && (
            <div className="space-y-2 border-t border-border-subtle pt-3">
              <p className="m-0 text-xs font-medium text-ink-primary">{t("当前项目的源文件夹", "Current project source folder")}</p>
              {workspace.repo_root && <p className="m-0 break-all text-xs text-ink-secondary">{workspace.repo_root}</p>}
              <div className="flex flex-wrap gap-2">
                <Button size="sm" disabled={blocked || !folder.trim() || folder.trim() === workspace.repo_root}
                  onClick={() => void run(() => useWorkspaceStore.getState().bindRepo({ repo_root: folder.trim() }))}>
                  {t("将上方文件夹绑定到当前项目", "Bind folder to current project")}
                </Button>
                {workspace.repo_root && <>
                  <Button size="sm" disabled={blocked} onClick={() => void initialize()}>{t("初始化画布", "Initialize Canvas")}</Button>
                  <Button size="sm" variant="ghost" disabled={blocked}
                    onClick={() => void run(() => useWorkspaceStore.getState().bindRepo({ repo_root: null }))}>
                    {t("解绑", "Unbind")}
                  </Button>
                </>}
              </div>
            </div>
          )}
        </fieldset>
      </Disclosure>
      {submitting && <p role="status" className="m-0 text-xs text-ink-secondary">{t("正在处理…", "Working…")}</p>}
      {error && <p role="alert" className="m-0 break-words text-xs text-danger-ink">{error}</p>}
    </div>
  );
}
