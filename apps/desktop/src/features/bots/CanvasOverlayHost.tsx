import { ArrowLeft } from "lucide-react";
import { lazy, Suspense, type ReactNode } from "react";
import { CanvasSlot } from "../../components/CanvasSurface";
import { ErrorBoundary } from "../../components/ErrorBoundary";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { MemoryActions } from "../memory/MemoryActions";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { CanvasTools } from "./CanvasPanels";
import type { DeskNavigation } from "./useDeskNavigation";
const ProjectMemoryListView = lazy(() =>
  import("../memory/ProjectMemoryListView").then(m => ({ default: m.ProjectMemoryListView })),
);
const RepoPage = lazy(() => import("../repo/RepoPage").then((m) => ({ default: m.RepoPage })));
function LinkedCanvas({ cid, zh, children }: { cid: string; zh: boolean; children: ReactNode }) {
  const loading = useCanvasStore((s) => s.loadingCanvas);
  const ready = useCanvasStore((s) => s.detail?.canvas.id === cid);
  if (loading)
    return (
      <p role="status" className="desk-note m-auto">
        {zh ? "正在打开画布…" : "Opening canvas…"}
      </p>
    );
  if (!ready)
    return (
      <div role="alert" className="m-auto flex items-center gap-3">
        {zh ? "无法打开画布" : "Could not open canvas"}
        <button className="desk-primary" onClick={() => void useCanvasStore.getState().selectCanvas(cid)}>
          {zh ? "重试" : "Retry"}
        </button>
      </div>
    );
  return (
    <>
      <CanvasSlot active />
      {children}
    </>
  );
}

export function CanvasOverlayHost({ desk }: { desk: DeskNavigation }) {
  const mode = useWorkspaceStore(s => s.memoryViewMode);
  const setMode = useWorkspaceStore(s => s.setMemoryViewMode);
  const { view, deskTool, sessionsById, zh, t, bot, cid, boardId, archived } = desk;
  const { activeTaskId, setSeedGoal, currentTask, closed, draftTarget, setActiveTaskId, setDraftSeedNodes } =
    desk.plan;
  const { active, main, returnToOrigin, openSession } = desk.tabs;
  return (
    <>
      {deskTool && (
        <div className="desk-context">
          <button className="desk-link" onClick={returnToOrigin}>
            <ArrowLeft />
            {activeTaskId
              ? deskTool === "files"
                ? t("返回协作任务", "Return to task")
                : t("返回任务", "Back to task")
              : t("返回对话", "Back to chat")}
          </button>
          <span>
            {currentTask && activeTaskId
              ? "#" + currentTask.number + " " + currentTask.title
              : activeTaskId === "new"
                ? t("新建协作目标", "New goal")
                : main
                  ? bot.name
                  : sessionsById[active]?.title}
          </span>
          {deskTool === "canvas" && (
            <div className="memory-mode" role="group" aria-label={t("记忆视图", "Memory view")}>
              <button type="button" aria-pressed={mode === "list"} onClick={() => setMode("list")}>
                {t("清单", "List")}
              </button>
              <button type="button" aria-pressed={mode === "graph"} onClick={() => setMode("graph")}>
                {t("空间图谱", "Graph")}
              </button>
            </div>
          )}
          {deskTool === "canvas" && mode === "graph" && <CanvasTools zh={zh} />}
        </div>
      )}
      {deskTool === "canvas" && mode === "list" && (
        <ErrorBoundary fallbackTitle={t("项目记忆", "Project memory")}>
          <Suspense fallback={<p role="status" className="desk-note m-auto">{t("正在加载…", "Loading…")}</p>}>
            <ProjectMemoryListView key={boardId} canvasId={boardId} zh={zh} />
          </Suspense>
        </ErrorBoundary>
      )}
      {deskTool === "canvas" && mode === "graph" && (
        <div className="desk-linked-canvas">
          <LinkedCanvas cid={boardId} zh={zh}>
            {boardId !== cid ? (
              <div className="desk-memory-actions">
                <span>
                  {t("当前画布与对话不同，引用仅限原画布", "References are scoped to the original canvas")}
                </span>
                <button
                  className="desk-link"
                  onClick={() => void useCanvasStore.getState().selectCanvas(cid)}
                >
                  {t("回到原画布", "Original canvas")}
                </button>
              </div>
            ) : (
              <MemoryActions
                zh={zh}
                task={draftTarget}
                sessionId={active}
                archived={archived || !view.writable}
                onDraft={(ids, goal) => {
                  if (!draftTarget) setActiveTaskId("new");
                  setSeedGoal(closed && activeTaskId ? "" : (goal ?? ""));
                  setDraftSeedNodes(ids);
                  returnToOrigin();
                }}
              />
            )}
          </LinkedCanvas>
        </div>
      )}
      {deskTool === "files" && (
        <div className="desk-linked-git">
          <ErrorBoundary fallbackTitle="Git">
            <Suspense fallback={null}>
              <RepoPage linked sourceTaskId={activeTaskId} onOpenSession={openSession} />
            </Suspense>
          </ErrorBoundary>
        </div>
      )}
    </>
  );
}
