import { useEffect, useState } from "react";

import type { ImportRepoRequest, InitFromRepoRequest } from "../../api/types";
import { buildCanvasHierarchyTree } from "../../components/canvasHierarchy";
import { Button, Dialog, Input, SegmentedControl, SelectMenu } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { isTauriRuntime, pickWorkspaceFolder } from "../../platform/bridge";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

export function WorkspaceModal() {
  const open = useModalStore((s) => s.workspaceModalOpen);
  const close = useModalStore((s) => s.closeWorkspaceModal);
  const mode = useModalStore((s) => s.workspaceModalTab);
  const setMode = useModalStore((s) => s.setWorkspaceModalTab);

  const locale = useWorkspaceStore((s) => s.locale);
  const workspace = useWorkspaceStore((s) => s.workspace);
  const openWorkspaceDir = useWorkspaceStore((s) => s.openWorkspaceDir);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);

  const t = TRANSLATIONS[locale];
  const [projectName, setProjectName] = useState("");
  const [path, setPath] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const rootDir = workspace?.workspaces_root ?? "";
  const workspaceDir = workspace?.workspace_dir ?? "";
  const knownWorkspaces = workspace?.known_workspaces ?? [];
  const cleanFolderName = projectName
    .trim()
    .replace(/[\\/:*?"<>|]+/g, "-")
    .replace(/\s+/g, "-");
  const resolvedCreatePath =
    rootDir && cleanFolderName ? `${rootDir.replace(/\/$/, "")}/${cleanFolderName}` : "";

  useEffect(() => {
    if (open) {
      setProjectName("");
      setPath(workspaceDir);
    }
  }, [open, workspaceDir]);

  const targetDir = mode === "create" ? resolvedCreatePath : path.trim();

  const handleSubmit = async () => {
    if (!targetDir || mode === "repo" || mode === "import") return;
    setSubmitting(true);
    try {
      const canvases = await openWorkspaceDir(targetDir);
      const edges = useWorkspaceStore.getState().workspace?.hierarchy_edges ?? [];
      const firstRootId =
        buildCanvasHierarchyTree(canvases, edges)[0]?.canvas.id ?? canvases[0]?.id ?? null;
      await selectCanvas(firstRootId);
      pushToast(
        mode === "create"
          ? locale === "zh"
            ? `已创建并切换至项目工作区「${cleanFolderName}」`
            : `Created project workspace "${cleanFolderName}"`
          : targetDir,
        "success"
      );
      close();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog
      open={open}
      onClose={close}
      title={locale === "zh" ? "项目工作区管理" : mode === "repo" || mode === "import" ? "Project Workspaces" : t.workspaceModalTitle}
      description={
        mode === "repo" || mode === "import" ? undefined : locale === "zh"
          ? "每个项目建议使用独立工作区文件夹，避免不同项目的画布混在一起。"
          : t.workspaceModalDesc
      }
      size="sm"
      footer={
        mode !== "repo" && mode !== "import" && <>
          <Button variant="secondary" size="md" onClick={close} disabled={submitting}>
            {t.cancel}
          </Button>
          <Button
            variant="primary"
            size="md"
            disabled={submitting || !targetDir}
            onClick={() => void handleSubmit()}
          >
            {mode === "create"
              ? locale === "zh"
                ? "创建并打开"
                : "Create & Open"
              : t.confirm}
          </Button>
        </>
      }
    >
      <div className="space-y-3 p-5">
        <SegmentedControl
          ariaLabel={locale === "zh" ? "工作区操作" : "Workspace action"}
          value={mode}
          onChange={(tab) => { if (!submitting) setMode(tab); }}
          fullWidth
          size="sm"
          options={[
            {
              value: "import",
              label: locale === "zh" ? "导入项目" : "Import Repo",
            },
            {
              value: "create",
              label: locale === "zh" ? "新建项目" : "New Project",
            },
            {
              value: "open",
              label: locale === "zh" ? "打开目录" : "Open Folder",
            },
            {
              value: "repo",
              label: locale === "zh" ? "绑定仓库" : "Bind Repo",
            },
          ]}
        />

        {mode === "import" ? (
          <ImportRepoSettings submitting={submitting} setSubmitting={setSubmitting} />
        ) : mode === "create" ? (
          <div className="space-y-2">
            <Input
              autoFocus
              value={projectName}
              onChange={(e) => setProjectName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && targetDir && !submitting) {
                  void handleSubmit();
                }
              }}
              placeholder={
                locale === "zh" ? "例如：audio-player 或 检索课题" : "e.g. audio-player"
              }
            />
            {resolvedCreatePath && (
              <div className="truncate rounded-sm bg-surface-subtle px-2.5 py-1.5 font-mono text-xs text-ink-muted">
                {resolvedCreatePath}
              </div>
            )}
          </div>
        ) : mode === "open" ? (
          <div className="space-y-2.5">
            {knownWorkspaces.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {knownWorkspaces.map((item) => (
                  <button
                    key={item.workspace_dir}
                    type="button"
                    onClick={() => setPath(item.workspace_dir)}
                    className={`rounded-sm border px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer ${
                      path === item.workspace_dir
                        ? "border-accent-link bg-surface-active text-accent-link"
                        : "border-border-default bg-surface text-ink-secondary hover:text-ink-primary"
                    }`}
                  >
                    {item.name}
                  </button>
                ))}
              </div>
            )}
            <label htmlFor="workspace-dir-input" className="sr-only">
              {t.workspaceModalTitle}
            </label>
            <Input
              id="workspace-dir-input"
              autoFocus
              value={path}
              onChange={(e) => setPath(e.target.value)}
              className="font-mono"
              onKeyDown={(e) => {
                if (e.key === "Enter" && targetDir && !submitting) {
                  void handleSubmit();
                }
              }}
              placeholder="/path/to/workspace"
            />
          </div>
        ) : (
          <RepoWorkspaceSettings key={workspaceDir} submitting={submitting} setSubmitting={setSubmitting} />
        )}
      </div>
    </Dialog>
  );
}

function AiAnalysisControls({
  zh,
  submitting,
  runAiAnalysis,
  setRunAiAnalysis,
  aiAutoApply,
  setAiAutoApply,
  onOpenAiSettings,
}: {
  zh: boolean;
  submitting: boolean;
  runAiAnalysis: boolean;
  setRunAiAnalysis: (value: boolean) => void;
  aiAutoApply: boolean;
  setAiAutoApply: (value: boolean) => void;
  onOpenAiSettings: () => void;
}) {
  const providers = useWorkspaceStore((s) => s.providers);
  const selectedProvider = useWorkspaceStore((s) => s.selectedProvider);
  const selectProvider = useWorkspaceStore((s) => s.selectProvider);
  const models = useWorkspaceStore((s) => s.models);

  const configuredProviders = providers.filter((p) => p.configured);
  const activeProvider =
    configuredProviders.find((p) => p.name === selectedProvider) ?? configuredProviders[0] ?? null;
  const activeModel = models.find((m) => m.tool_call)?.id || models[0]?.id || "";

  return (
    <div className="space-y-2 rounded-md border border-border-subtle bg-surface-subtle p-2.5">
      <label className="flex items-center gap-2 text-xs font-medium text-ink-primary">
        <input
          type="checkbox"
          className="size-4 shrink-0 accent-accent-primary"
          checked={runAiAnalysis}
          disabled={submitting}
          onChange={(e) => setRunAiAnalysis(e.target.checked)}
        />
        <span>
          {zh
            ? "初始化后立即使用 AI 深度分析项目架构"
            : "Automatically run AI architecture analysis after init"}
        </span>
      </label>

      {runAiAnalysis && (
        activeProvider ? (
          <div className="space-y-2 pl-6">
            <div className="flex flex-wrap items-center gap-2">
              <SelectMenu
                ariaLabel={zh ? "AI 分析服务商" : "AI analysis provider"}
                value={activeProvider.name}
                onSelect={(name) => void selectProvider(name)}
                size="xs"
                variant="outline"
                options={configuredProviders.map((item) => ({
                  value: item.name,
                  label: item.name,
                }))}
              />
              {activeModel && (
                <span className="truncate font-mono text-[11px] text-ink-muted" title={activeModel}>
                  {activeModel}
                </span>
              )}
            </div>
            <label className="flex items-center gap-2 text-xs text-ink-secondary">
              <input
                type="checkbox"
                className="size-3.5 shrink-0 accent-accent-primary"
                checked={aiAutoApply}
                disabled={submitting}
                onChange={(e) => setAiAutoApply(e.target.checked)}
              />
              <span>
                {zh
                  ? "AI 直接更新画布与 MEMORY.md（取消则每步写入前需确认）"
                  : "Auto-apply AI graph & MEMORY.md updates (uncheck to review each write)"}
              </span>
            </label>
          </div>
        ) : (
          <div className="ml-6 flex flex-wrap items-center justify-between gap-2 rounded-sm border border-warning-border bg-warning-bg px-2.5 py-1.5 text-xs text-warning-ink">
            <span>
              {zh
                ? "尚未配置 AI 大模型密钥，将先执行静态扫描并预填提示词。"
                : "No AI provider key configured yet; will run static scan & prefill prompt."}
            </span>
            <Button size="sm" variant="secondary" disabled={submitting} onClick={onOpenAiSettings}>
              {zh ? "配置 AI…" : "Configure AI…"}
            </Button>
          </div>
        )
      )}
    </div>
  );
}

function RepoWorkspaceSettings({
  submitting,
  setSubmitting,
}: {
  submitting: boolean;
  setSubmitting: (value: boolean) => void;
}) {
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  const workspaceDir = useWorkspaceStore((s) => s.workspace?.workspace_dir);
  const repoRoot = useWorkspaceStore((s) => s.workspace?.repo_root);
  const repoStatus = useWorkspaceStore((s) => s.repoStatus);
  const client = useWorkspaceStore((s) => s.client);
  const providers = useWorkspaceStore((s) => s.providers);
  const selectedProvider = useWorkspaceStore((s) => s.selectedProvider);
  const selectProvider = useWorkspaceStore((s) => s.selectProvider);
  const bindRepo = useWorkspaceStore((s) => s.bindRepo);
  const initFromRepo = useWorkspaceStore((s) => s.initFromRepo);
  const refreshWorkspaceLists = useWorkspaceStore((s) => s.refreshWorkspaceLists);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);
  const prepareAgentSyncPrompt = useInspectorStore((s) => s.prepareAgentSyncPrompt);
  const startProjectAiAnalysis = useInspectorStore((s) => s.startProjectAiAnalysis);
  const close = useModalStore((s) => s.closeWorkspaceModal);
  const openSettingsModal = useModalStore((s) => s.openSettingsModal);

  const [directory, setDirectory] = useState(repoRoot ?? "");
  const [title, setTitle] = useState("");
  const [initMode, setInitMode] = useState<NonNullable<InitFromRepoRequest["mode"]>>("auto");
  const [writeGuides, setWriteGuides] = useState(false);
  const [runAiAnalysis, setRunAiAnalysis] = useState(true);
  const [aiAutoApply, setAiAutoApply] = useState(true);
  const [error, setError] = useState("");
  const blocked = submitting || !client;
  const canBind = !blocked && Boolean(directory.trim()) && directory.trim() !== repoRoot;
  const configuredProviders = providers.filter((p) => p.configured);
  const activeConfiguredProvider =
    configuredProviders.find((p) => p.name === selectedProvider) ?? configuredProviders[0] ?? null;

  const updateBinding = async (repoPath: string | null) => {
    setError("");
    setSubmitting(true);
    try {
      await bindRepo({ repo_root: repoPath });
      setDirectory(useWorkspaceStore.getState().workspace?.repo_root ?? "");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  const pickRepo = async () => {
    try {
      const path = await pickWorkspaceFolder(zh ? "选择代码仓库目录" : "Select Code Repository");
      if (path) setDirectory(path);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const initialize = async () => {
    setError("");
    setSubmitting(true);
    try {
      const result = await initFromRepo({
        mode: initMode,
        title: title.trim() || null,
        write_agent_guides: writeGuides,
      });
      if (!result || useWorkspaceStore.getState().workspace?.workspace_dir !== workspaceDir) return;
      await refreshWorkspaceLists().catch((err: unknown) => {
        pushToast(err instanceof Error ? err.message : String(err), "error");
      });
      if (useWorkspaceStore.getState().workspace?.workspace_dir !== workspaceDir) return;
      await selectCanvas(result.canvas_id);
      const count = result.seeded_node_ids.length;
      const basePrompt = result.suggested_onboarding_prompt?.trim() ?? "";
      if (runAiAnalysis && basePrompt) {
        const aiPrompt = zh
          ? `${basePrompt}\n请使用中文撰写画布节点标题、架构说明、决策依据与最终总结。`
          : basePrompt;
        if (activeConfiguredProvider) {
          if (selectedProvider !== activeConfiguredProvider.name) {
            await selectProvider(activeConfiguredProvider.name);
          }
          pushToast(
            zh
              ? `画布骨架已生成（${count} 节点），正在启动 AI 深度分析…`
              : `Canvas skeleton ready (${count} nodes) · starting AI analysis…`,
            "success"
          );
          close();
          void startProjectAiAnalysis(aiPrompt, {
            permissionMode: aiAutoApply ? "auto" : "ask",
            maxSteps: 32,
          });
          return;
        }
        prepareAgentSyncPrompt(aiPrompt);
        pushToast(
          zh
            ? `画布骨架已生成（${count} 节点）；请先在设置中配置 AI 密钥后再运行分析`
            : `Canvas skeleton ready (${count} nodes); configure an AI key to run analysis`,
          "info"
        );
        close();
        return;
      }
      pushToast(zh ? `画布已初始化，生成 ${count} 个节点` : `Canvas initialized · ${count} nodes added`, "success");
      close();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-4">
      {repoRoot && (
        <div className="flex items-start justify-between gap-3 rounded-md border border-border-subtle bg-surface-subtle px-3 py-2.5">
          <div className="min-w-0 space-y-1 text-xs">
            <p className="m-0 break-all font-mono text-ink-primary">{repoRoot}</p>
            {repoStatus?.repo_root === repoRoot && (
              <div className="flex flex-wrap gap-x-3 gap-y-1 text-ink-secondary">
                {repoStatus.branch && <span className="break-all font-mono">{repoStatus.branch}</span>}
                <span>{zh ? `${repoStatus.dirty_files.length} 个变更文件` : `Changed files: ${repoStatus.dirty_files.length}`}</span>
                <span>{zh ? `${repoStatus.stale_code_ref_count} 处过期引用` : `Stale refs: ${repoStatus.stale_code_ref_count}`}</span>
              </div>
            )}
          </div>
          <Button size="sm" variant="ghost" disabled={blocked} onClick={() => void updateBinding(null)}>
            {zh ? "解绑" : "Unbind"}
          </Button>
        </div>
      )}

      <form className="space-y-1.5" onSubmit={(event) => {
        event.preventDefault();
        if (canBind) void updateBinding(directory.trim());
      }}>
        <label htmlFor="repo-directory" className="text-xs font-medium text-ink-secondary">
          {zh ? "本地仓库目录" : "Local repository folder"}
        </label>
        <div className="flex flex-wrap items-center gap-2">
          <Input
            id="repo-directory"
            value={directory}
            onChange={(event) => setDirectory(event.target.value)}
            placeholder="/path/to/repository"
            className="min-w-0 flex-1 font-mono"
            disabled={submitting}
          />
          {isTauriRuntime() && (
            <Button size="md" disabled={submitting} onClick={() => void pickRepo()}>
              {zh ? "浏览…" : "Browse…"}
            </Button>
          )}
          <Button size="md" type="submit" variant="primary" disabled={!canBind}>
            {zh ? "绑定" : "Bind"}
          </Button>
        </div>
      </form>

      {repoRoot && (
        <form className="space-y-3 border-t border-border-subtle pt-3" onSubmit={(event) => {
          event.preventDefault();
          if (!blocked) void initialize();
        }}>
          <h2 className="m-0 text-sm font-semibold text-ink-primary">
            {zh ? "从仓库初始化画布" : "Initialize Canvas from Repo"}
          </h2>
          <SegmentedControl
            ariaLabel={zh ? "仓库初始化模式" : "Repository initialization mode"}
            value={initMode}
            onChange={(mode) => { if (!submitting) setInitMode(mode); }}
            size="sm"
            fullWidth
            options={[
              { value: "auto", label: zh ? "自动识别" : "Auto-detect" },
              { value: "new", label: zh ? "新项目" : "New Project" },
              { value: "existing", label: zh ? "已有仓库" : "Existing Repo" },
            ]}
          />
          <div className="space-y-1">
            <label htmlFor="repo-canvas-title" className="text-xs font-medium text-ink-secondary">
              {zh ? "画布标题（可选）" : "Canvas title (optional)"}
            </label>
            <Input id="repo-canvas-title" value={title} disabled={submitting} onChange={(event) => setTitle(event.target.value)} />
          </div>
          <AiAnalysisControls
            zh={zh}
            submitting={submitting}
            runAiAnalysis={runAiAnalysis}
            setRunAiAnalysis={setRunAiAnalysis}
            aiAutoApply={aiAutoApply}
            setAiAutoApply={setAiAutoApply}
            onOpenAiSettings={() => {
              close();
              openSettingsModal("providers");
            }}
          />
          <label className="flex items-center gap-2 text-xs text-ink-secondary">
            <input
              type="checkbox"
              className="size-4 shrink-0 accent-accent-primary"
              checked={writeGuides}
              disabled={submitting}
              onChange={(event) => setWriteGuides(event.target.checked)}
            />
            <span>{zh ? "写入 Agent 指南" : "Write agent guides"} (.mcp.json, MEMCANVAS.md)</span>
          </label>
          <div className="flex justify-end">
            <Button size="sm" type="submit" variant="primary" disabled={blocked}>
              {runAiAnalysis && activeConfiguredProvider
                ? (zh ? "初始化并启动 AI 分析" : "Initialize & Run AI Analysis")
                : (zh ? "初始化画布" : "Initialize Canvas")}
            </Button>
          </div>
        </form>
      )}
      {submitting && <p role="status" className="m-0 text-xs text-ink-secondary">{zh ? "正在处理…" : "Working…"}</p>}
      {error && <p role="alert" className="m-0 break-words text-xs text-danger-ink">{error}</p>}
    </div>
  );
}

function ImportRepoSettings({
  submitting,
  setSubmitting,
}: {
  submitting: boolean;
  setSubmitting: (value: boolean) => void;
}) {
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  const client = useWorkspaceStore((s) => s.client);
  const providers = useWorkspaceStore((s) => s.providers);
  const selectedProvider = useWorkspaceStore((s) => s.selectedProvider);
  const selectProvider = useWorkspaceStore((s) => s.selectProvider);
  const importRepo = useWorkspaceStore((s) => s.importRepo);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);
  const prepareAgentSyncPrompt = useInspectorStore((s) => s.prepareAgentSyncPrompt);
  const startProjectAiAnalysis = useInspectorStore((s) => s.startProjectAiAnalysis);
  const close = useModalStore((s) => s.closeWorkspaceModal);
  const openSettingsModal = useModalStore((s) => s.openSettingsModal);

  const [repoPath, setRepoPath] = useState("");
  const [strategy, setStrategy] = useState<NonNullable<ImportRepoRequest["workspace_strategy"]>>("in_repo");
  const [initMode, setInitMode] = useState<NonNullable<ImportRepoRequest["mode"]>>("auto");
  const [writeGuides, setWriteGuides] = useState(false);
  const [runAiAnalysis, setRunAiAnalysis] = useState(true);
  const [aiAutoApply, setAiAutoApply] = useState(true);
  const [error, setError] = useState("");
  const blocked = submitting || !client || !repoPath.trim();
  const configuredProviders = providers.filter((p) => p.configured);
  const activeConfiguredProvider =
    configuredProviders.find((p) => p.name === selectedProvider) ?? configuredProviders[0] ?? null;

  const pickRepo = async () => {
    try {
      const selected = await pickWorkspaceFolder(zh ? "选择已有项目仓库目录" : "Select Existing Project Folder");
      if (selected) setRepoPath(selected);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleImport = async () => {
    if (blocked) return;
    setError("");
    setSubmitting(true);
    try {
      const res = await importRepo({
        repo_root: repoPath.trim(),
        workspace_strategy: strategy,
        mode: initMode,
        write_agent_guides: writeGuides,
      });
      if (!res) return;
      await selectCanvas(res.init.canvas_id);
      const count = res.init.seeded_node_ids.length;
      const basePrompt = res.init.suggested_onboarding_prompt?.trim() ?? "";
      if (runAiAnalysis && basePrompt) {
        const aiPrompt = zh
          ? `${basePrompt}\n请使用中文撰写画布节点标题、架构说明、决策依据与最终总结。`
          : basePrompt;
        if (activeConfiguredProvider) {
          if (selectedProvider !== activeConfiguredProvider.name) {
            await selectProvider(activeConfiguredProvider.name);
          }
          pushToast(
            zh
              ? `已生成「${res.name}」初始骨架（${count} 节点），正在启动 AI 深度分析…`
              : `Seeded "${res.name}" (${count} nodes) · starting AI analysis…`,
            "success"
          );
          close();
          void startProjectAiAnalysis(aiPrompt, {
            permissionMode: aiAutoApply ? "auto" : "ask",
            maxSteps: 32,
          });
          return;
        }
        prepareAgentSyncPrompt(aiPrompt);
        pushToast(
          zh
            ? `已生成「${res.name}」静态骨架（${count} 节点）；请先配置 AI 密钥再运行深度分析`
            : `Initialized "${res.name}" (${count} nodes); configure an AI key to run deep analysis`,
          "info"
        );
        close();
        return;
      }
      pushToast(
        zh
          ? `已初始化项目「${res.name}」（${count} 个初始节点）`
          : `Initialized "${res.name}" · ${count} nodes seeded`,
        "success"
      );
      close();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        void handleImport();
      }}
    >
      <p className="m-0 text-xs leading-relaxed text-ink-secondary">
        {zh
          ? "适合开发中途接入现有项目：先快速创建 .memcanvas/（自带 .gitignore）并生成静态骨架，再自动调用 AI 阅读 README 与核心源码深化架构图和记忆。"
          : "Adopt MemCanvas mid-development: quickly create .memcanvas/ (auto-gitignored) with a static skeleton, then run AI to read your README and source code and build a real architecture map."}
      </p>

      <div className="space-y-1.5">
        <label htmlFor="import-repo-directory" className="text-xs font-medium text-ink-secondary">
          {zh ? "已有项目仓库目录" : "Existing project folder"}
        </label>
        <div className="flex flex-wrap items-center gap-2">
          <Input
            id="import-repo-directory"
            autoFocus
            value={repoPath}
            onChange={(e) => setRepoPath(e.target.value)}
            placeholder="/path/to/my-project"
            className="min-w-0 flex-1 font-mono"
            disabled={submitting}
          />
          {isTauriRuntime() && (
            <Button size="md" disabled={submitting} onClick={() => void pickRepo()}>
              {zh ? "浏览…" : "Browse…"}
            </Button>
          )}
        </div>
      </div>

      <div className="space-y-1">
        <span className="text-xs font-medium text-ink-secondary">
          {zh ? "工作区存放位置" : "Workspace location"}
        </span>
        <SegmentedControl
          ariaLabel={zh ? "工作区存放位置" : "Workspace location"}
          value={strategy}
          onChange={(next) => { if (!submitting) setStrategy(next); }}
          size="sm"
          fullWidth
          options={[
            { value: "in_repo", label: zh ? "仓库内 .memcanvas/" : "In-repo .memcanvas/" },
            { value: "central", label: zh ? "集中 ~/.memcanvas/" : "Central ~/.memcanvas/" },
          ]}
        />
      </div>

      <SegmentedControl
        ariaLabel={zh ? "导入初始化模式" : "Import initialization mode"}
        value={initMode}
        onChange={(next) => { if (!submitting) setInitMode(next); }}
        size="sm"
        fullWidth
        options={[
          { value: "auto", label: zh ? "自动识别" : "Auto-detect" },
          { value: "existing", label: zh ? "已有仓库" : "Existing Repo" },
          { value: "new", label: zh ? "新项目" : "New Project" },
        ]}
      />

      <AiAnalysisControls
        zh={zh}
        submitting={submitting}
        runAiAnalysis={runAiAnalysis}
        setRunAiAnalysis={setRunAiAnalysis}
        aiAutoApply={aiAutoApply}
        setAiAutoApply={setAiAutoApply}
        onOpenAiSettings={() => {
          close();
          openSettingsModal("providers");
        }}
      />

      <div className="space-y-1.5">
        <label className="flex items-center gap-2 text-xs text-ink-secondary">
          <input
            type="checkbox"
            className="size-4 shrink-0 accent-accent-primary"
            checked={writeGuides}
            disabled={submitting}
            onChange={(e) => setWriteGuides(e.target.checked)}
          />
          <span>{zh ? "写入 Agent 指南" : "Write agent guides"} (.mcp.json, MEMCANVAS.md)</span>
        </label>
      </div>

      <div className="flex justify-end">
        <Button size="sm" type="submit" variant="primary" disabled={blocked}>
          {submitting
            ? (zh ? "正在初始化…" : "Initializing…")
            : runAiAnalysis && activeConfiguredProvider
              ? (zh ? "初始化并启动 AI 分析" : "Initialize & Run AI Analysis")
              : (zh ? "初始化并打开项目" : "Initialize & Open")}
        </Button>
      </div>

      {error && <p role="alert" className="m-0 break-words text-xs text-danger-ink">{error}</p>}
    </form>
  );
}
