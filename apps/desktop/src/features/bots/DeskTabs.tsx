import { Columns2, GitBranch, Network, PanelLeft, PanelRight, X } from "lucide-react";
import { Avatar, Icon } from "./DeskControls";
import type { DeskNavigation } from "./useDeskNavigation";

export function DeskTabs({ desk }: { desk: DeskNavigation }) {
  const { deskTool, showDeskTool, sessionsById, t, bot, dual } = desk;
  const { waiting } = desk.model;
  const { showDirectory, showInspector, left, setLeft, right, setRight } = desk.layout;
  const { taskId, taskSource, setTaskSource, activeTaskId, currentTask, setActiveTaskId, returnToTask } =
    desk.plan;
  const { tools, active, tabs, main, returnToOrigin, closeTool, select, openSession, closeTab } = desk.tabs;
  const { startWatch } = desk.watcher;
  const sidebarToggle = (
    <Icon label={t("切换侧栏", "Toggle sidebar")} onClick={() => setLeft(!left)}>
      <PanelLeft />
    </Icon>
  );
  const resourceToggle = (
    <span className="desk-toggle-wrap">
      <Icon label={t("切换资源栏", "Toggle resources")} onClick={() => setRight(!right)}>
        <PanelRight />
      </Icon>
      {waiting.length > 0 && <i className="desk-badge-dot" aria-hidden />}
    </span>
  );
  return (
    <div className="desk-bar desk-tabs" data-tauri-drag-region="">
      {!left && !showDirectory && sidebarToggle}
      <button
        className="desk-tab"
        aria-label={deskTool && main && !activeTaskId ? t("Bot 主页", "Bot Home") : undefined}
        aria-pressed={main && !activeTaskId && !deskTool}
        onClick={() => {
          if (taskId && !taskSource) setTaskSource(active);
          returnToOrigin();
          select(bot.home_session_id);
        }}
      >
        <Avatar bot={bot} />
        <span>{bot.name}</span>
      </button>
      {tabs.map((id) => (
        <div key={id} className="desk-tab" data-active={id === active && !activeTaskId && !deskTool}>
          <button onClick={() => openSession(id)}>{sessionsById[id]?.title || id}</button>
          <button aria-label={t("关闭标签", "Close tab")} onClick={() => closeTab(id)}>
            <X />
          </button>
        </div>
      ))}
      {taskId && !desk.plan.inlineGoal && (
        <div className="desk-tab" data-active={!!activeTaskId && !deskTool}>
          <button onClick={returnToTask} title={currentTask?.title}>
            {currentTask
              ? "#" + currentTask.number + " " + currentTask.title
              : taskId === "new"
                ? t("新目标", "New goal")
                : t("协作任务", "Task")}
          </button>
          <button aria-label={t("关闭任务标签", "Close task tab")} onClick={() => setActiveTaskId(null)}>
            <X />
          </button>
        </div>
      )}
      {tools.map((tool) => {
        const canvas = tool === "canvas";
        const name = canvas ? t("项目画布", "Canvas") : t("文件与 Git", "Files & Git");
        return (
          <div className="desk-tab" key={tool} data-active={tool === deskTool}>
            {canvas ? <Network size={14} /> : <GitBranch size={14} />}
            <button onClick={() => showDeskTool(tool)}>{name}</button>
            <button aria-label={t("关闭", "Close ") + name} onClick={() => closeTool(tool)}>
              <X />
            </button>
          </div>
        );
      })}
      <div className="ml-auto" />
      {!activeTaskId && !deskTool && (
        <Icon label={dual} onClick={(e) => startWatch(bot, e.currentTarget)}>
          <Columns2 />
        </Icon>
      )}
      {!right && !showInspector && !deskTool && resourceToggle}
    </div>
  );
}
