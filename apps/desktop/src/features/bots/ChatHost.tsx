import { NoteSender, type SendFileNotes } from "../chat/diffNotes";
import { ComposerDock } from "../chat/ComposerDock";
import { DockedPromptCard } from "../chat/DockedPromptCard";
import { WorkerPeekPane } from "./WorkerPeekPane";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { Columns2, Laptop } from "lucide-react";
import { isEditableTarget } from "../../components/ui";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { AgentsStage, InboxPrompt } from "../agents/AgentsStage";
import { ThreadComposer } from "../agents/ThreadComposer";
import { lazy, Suspense, useRef, useState } from "react";
import { InlineGoal } from "../chat/InlineGoal";
import { ChatReferences } from "../memory/MemoryActions";
import { Timeline } from "./Timeline";
import type { DeskNavigation } from "./useDeskNavigation";

const TaskPlanWorkbench = lazy(() =>
  import("../coordination/TaskPlanWorkbench").then((m) => ({ default: m.TaskPlanWorkbench })),
);

export function ChatHost({ desk }: { desk: DeskNavigation }) {
  const {
    view,
    request,
    activePage,
    deskTool,
    sessionsById,
    zh,
    t,
    bot,
    cid,
    home,
    reading,
    dual,
    archived,
  } = desk;
  const sender = useRef<SendFileNotes>(null);
  const [peek, setPeek] = useState<string>();
  const { questions, tasks } = desk.model;
  const dockHomePrompts = !archived && !!home && view.writable;
  const homePrompts = dockHomePrompts
    ? questions.filter(([, item]) => item.session_id === bot.home_session_id)
    : [];
  const otherPrompts = dockHomePrompts
    ? questions.filter(([, item]) => item.session_id !== bot.home_session_id)
    : questions;
  const { workspace } = useWorkspaceStore();
  const {
    setTaskSnapshot,
    focusRequest,
    setFocusRequest,
    taskId,
    taskSource,
    activeTaskId,
    seedGoal,
    setSeedGoal,
    setActiveTaskId,
    draftSeedNodes,
    setDraftSeedNodes,
    jump,
    taskForSession,
  } = desk.plan;
  const { inlineGoal, setInlineGoal } = desk.plan;
  const { active, main, lastEditor, openSession } = desk.tabs;
  const { monitor, restoreFocus, watch, startWatch } = desk.watcher;
  function created(newId: string, createdGoal: string, advanced = false) {
    if (useCanvasStore.getState().activeCanvasId !== cid) return;
    const threads = useAgentThreadsStore.getState();
    // Consume only a plain message that became the saved goal without edits.
    if (
      seedGoal &&
      seedGoal === createdGoal &&
      threads.draftsBySession[bot.home_session_id]?.trim() === seedGoal
    ) {
      threads.setDraft(bot.home_session_id, "");
    }
    setActiveTaskId(advanced ? newId : null);
    void request();
  }
  return (
    <NoteSender.Provider value={sender}>
      <div
        className="desk-pane chat-host"
        hidden={!!deskTool}
        onFocusCapture={(e) => {
          if (isEditableTarget(e.target)) lastEditor.current = e.target;
        }}
      >
        {taskId && !inlineGoal && (
          <aside
            tabIndex={-1}
            autoFocus
            className="desk-pane chat-task-drawer"
            aria-label={t("分工详情", "Plan details")}
            hidden={!!taskSource}
          >
            <Suspense fallback={<p role="status">{t("加载分工详情…", "Loading details…")}</p>}>
              <TaskPlanWorkbench
                initialSection={desk.plan.editPlan ? "draft" : "execution"}
                workspaceId={view.workspace_id}
                key={bot.id + ":" + taskId}
                canvasId={cid}
                bot={bot}
                taskId={taskId === "new" ? null : taskId}
                initialNodeIds={draftSeedNodes}
                initialGoal={seedGoal}
                onSnapshot={setTaskSnapshot}
                focusRequest={focusRequest}
                zh={zh}
                onClose={() => {
                  desk.tabs.select(bot.home_session_id);
                  setActiveTaskId(null);
                  setDraftSeedNodes(undefined);
                }}
                onCreated={(newId, createdGoal) => created(newId, createdGoal, true)}
                onOpenSession={openSession}
                onWatchPair={(pair) => {
                  restoreFocus.current = document.activeElement as HTMLElement;
                  watch(pair);
                }}
              />
            </Suspense>
          </aside>
        )}
        <div className="desk-pane" hidden={!main} inert={!!activeTaskId} aria-hidden={!!activeTaskId}>
          <Timeline
            peek={setPeek}
            reading={reading.current}
            key={bot.id}
            bot={bot}
            view={view}
            tasks={tasks}
            zh={zh}
            openSession={openSession}
            more={() => request({ before: view.before! })}
            onEdit={(task) => setActiveTaskId(task.source_id, true)}
            onTask={(task, attempt) => {
              jump(task);
              if (attempt) setFocusRequest({ task: task.source_id, attempt });
            }}
            inbox={otherPrompts}
            drawerTask={activeTaskId}
            inlineGoal={
              inlineGoal && view.writable && !archived ? (
                <InlineGoal
                  key={JSON.stringify([bot.id, seedGoal])}
                  bot={bot}
                  zh={zh}
                  initialGoal={seedGoal}
                  nodes={draftSeedNodes}
                  onCreated={created}
                  cancel={() => setActiveTaskId(null)}
                  edit={(goal) => {
                    setSeedGoal(goal);
                    setInlineGoal(false);
                  }}
                />
              ) : null
            }
            newPlan={() => setActiveTaskId("new")}
            visible={activePage === "bots" && !deskTool && main && !monitor && !activeTaskId}
          />
          {!archived && home && view.writable && (
            <>
              <ChatReferences
                sessionId={home.id}
                zh={zh}
                start={(ids, goal) => {
                  setActiveTaskId("new");
                  setDraftSeedNodes(ids);
                  setSeedGoal(goal);
                }}
              />
              <ComposerDock tasks={tasks} inbox={otherPrompts} zh={zh} peek={setPeek} />
              <DockedPromptCard
                items={homePrompts}
                zh={zh}
                renderItem={(item) => <InboxPrompt item={item} inline />}
              />
              <ThreadComposer session={home} key={home.id} compact />
            </>
          )}
          {archived && <p className="desk-note">{t("已归档，仅供查阅", "Archived · read only")}</p>}
        </div>
        {main && !activeTaskId && peek && tasks.some((t) => t.session_ids.includes(peek)) && (
          <WorkerPeekPane
            sessionId={peek}
            composerId={!archived && view.writable ? home?.id : undefined}
            canvasId={cid}
            tasks={tasks}
            zh={zh}
            select={setPeek}
            close={() => setPeek(undefined)}
          />
        )}
        {!main &&
          !activeTaskId &&
          (sessionsById[active] ? (
            <AgentsStage key={active} compact session={sessionsById[active]} task={taskForSession(active)} />
          ) : (
            <p className="desk-note">{t("来源会话不可用", "Source unavailable")}</p>
          ))}
        <div className="desk-sub" hidden={!!activeTaskId}>
          <Laptop />
          <span>
            {workspace?.name} · {main ? bot.name : sessionsById[active]?.title}
          </span>
          <button className="desk-link ml-auto" onClick={(e) => startWatch(bot, e.currentTarget)}>
            <Columns2 />
            {dual}
          </button>
        </div>
      </div>
    </NoteSender.Provider>
  );
}
