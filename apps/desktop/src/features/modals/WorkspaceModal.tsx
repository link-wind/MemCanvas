import { useEffect, useState } from "react";

import { buildCanvasHierarchyTree } from "../../components/canvasHierarchy";
import { Button, Dialog, Input, SegmentedControl } from "../../components/ui";
import { TRANSLATIONS } from "../../i18n/translations";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

export function WorkspaceModal() {
  const open = useModalStore((s) => s.workspaceModalOpen);
  const close = useModalStore((s) => s.closeWorkspaceModal);

  const locale = useWorkspaceStore((s) => s.locale);
  const workspace = useWorkspaceStore((s) => s.workspace);
  const openWorkspaceDir = useWorkspaceStore((s) => s.openWorkspaceDir);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const selectCanvas = useCanvasStore((s) => s.selectCanvas);

  const t = TRANSLATIONS[locale];
  const [mode, setMode] = useState<"create" | "open">("create");
  const [projectName, setProjectName] = useState("");
  const [path, setPath] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const rootDir = workspace?.workspaces_root ?? "";
  const knownWorkspaces = workspace?.known_workspaces ?? [];
  const cleanFolderName = projectName
    .trim()
    .replace(/[\\/:*?"<>|]+/g, "-")
    .replace(/\s+/g, "-");
  const resolvedCreatePath =
    rootDir && cleanFolderName ? `${rootDir.replace(/\/$/, "")}/${cleanFolderName}` : "";

  useEffect(() => {
    if (open) {
      setMode("create");
      setProjectName("");
      setPath(workspace?.workspace_dir ?? "");
    }
  }, [open, workspace]);

  const targetDir = mode === "create" ? resolvedCreatePath : path.trim();

  const handleSubmit = async () => {
    if (!targetDir) return;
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
      title={locale === "zh" ? "项目工作区管理" : t.workspaceModalTitle}
      description={
        locale === "zh"
          ? "每个项目建议使用独立工作区文件夹，避免不同项目的画布混在一起。"
          : t.workspaceModalDesc
      }
      size="sm"
      footer={
        <>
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
          ariaLabel="Workspace mode"
          value={mode}
          onChange={setMode}
          fullWidth
          size="sm"
          options={[
            {
              value: "create",
              label: locale === "zh" ? "新建独立项目" : "New Project",
            },
            {
              value: "open",
              label: locale === "zh" ? "切换/打开目录" : "Open Folder",
            },
          ]}
        />

        {mode === "create" ? (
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
        ) : (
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
        )}
      </div>
    </Dialog>
  );
}
