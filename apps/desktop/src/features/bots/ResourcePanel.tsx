import { PatrolButton, SuggestionsCard } from "./SuggestionsCard";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import {
  ChevronDown,
  Ellipsis,
  Files,
  GitBranch,
  ListChecks,
  Network,
  PanelRight,
  Pencil,
  Plus,
} from "lucide-react";
import { reportError } from "../agents/dispatch";
import { AutomationRulesSection } from "../coordination/AutomationRulesSection";
import { Icon } from "./DeskControls";
import { Status, statusName } from "./Status";
import type { DeskNavigation } from "./useDeskNavigation";
import { WORK_STATES, workStateLabel } from "./workItems";

export function ResourcePanel({ desk }: { desk: DeskNavigation }) {
  const { showDeskTool, sessionsById, zh, t, bot, cid, homeLabel, show, archived } = desk;
  const { pending, waiting, tasks, workState, count } = desk.model;
  const { repoStatus, openRepoDiff } = useWorkspaceStore();
  const { showInspector, right, setRight, resource, setResource, search, match } = desk.layout;
  const {
    taskSnapshot,
    setFocusRequest,
    taskId,
    setActiveTaskId,
    highlight,
    returnToTask,
    jump,
    focusInStory,
  } = desk.plan;
  const { chooseBot } = desk.tabs;
  const { monitor, setMonitor } = desk.watcher;
  const panes = [
    ["home", t("任务", "Tasks"), ListChecks],
    ["files", t("文件", "Files"), Files],
  ] as const;
  const groups = WORK_STATES.map((state) => [state, workStateLabel(state, zh)] as const);
  const visibleTasks = tasks.filter((task) => match("#" + task.number + " " + task.title) || match(bot.name));
  const resourceToggle = (
    <Icon label={t("切换资源栏", "Toggle resources")} onClick={() => setRight(!right)}>
      <PanelRight />
    </Icon>
  );
  return (
    <aside className="desk-resources" hidden={!right || !!monitor || showInspector}>
      <div className="desk-bar">
        <div className="desk-res-pills">
          {panes.map(([key, title, Glyph]) => (
            <button
              key={key}
              className="desk-link"
              aria-pressed={resource === key}
              onClick={() => setResource(key)}
            >
              <Glyph />
              {title}
            </button>
          ))}
        </div>
        {resourceToggle}
      </div>
      <div className="desk-list">
        <div className="desk-owner">
          <div>
            <strong>{bot.name}</strong>
            <small className="min-w-0 truncate" title={bot.role || undefined}>{count(bot)}</small>
          </div>
          <PatrolButton zh={zh} />
          {!archived && (
            <Icon label={t("编辑 Bot", "Edit bot")} onClick={() => show("edit")}>
              <Pencil />
            </Icon>
          )}
          <Icon label={t("更多操作", "Actions")} onClick={() => show("commands")}>
            <Ellipsis />
          </Icon>
        </div>
        <div hidden={resource !== "home"}>
          <SuggestionsCard zh={zh} />
          {waiting.length > 0 && (
            <section className="desk-waiting" aria-label={t("等你处理", "Needs you")}>
              <h3>
                {t("等你处理", "Needs you")} <span>{waiting.length}</span>
              </h3>
              {waiting.map(({ key, item, task, attempt }) => {
                const name =
                  attempt?.title ||
                  (item.session_id && sessionsById[item.session_id]?.title) ||
                  task?.title ||
                  homeLabel;
                const prompt =
                  item.kind === "decision"
                    ? item.prompt
                    : item.kind === "question"
                      ? item.questions[0]?.question
                      : item.name === "codex.command"
                        ? t("运行命令", "Run command")
                        : item.name === "codex.fileChange"
                          ? t("修改文件", "Change files")
                          : item.name;
                return (
                  <button
                    type="button"
                    className="desk-link desk-request"
                    data-pending={key}
                    key={key}
                    title={prompt}
                    onClick={() => {
                      if (task) jump(task, key);
                      else {
                        chooseBot(bot);
                        focusInStory(key);
                      }
                    }}
                  >
                    <Status status={item.kind} zh={zh} />
                    <span>
                      <strong>
                        {task && "#" + task.number + " · "}
                        {name}
                      </strong>
                      <small>{prompt}</small>
                    </span>
                    <small>{statusName(item.kind, zh)}</small>
                  </button>
                );
              })}
            </section>
          )}
          {groups.map(([key, title]) => {
            const groupRows = visibleTasks.filter((task) => workState(task) === key);
            if (!groupRows.length) return null;
            return (
              <details key={key} open={key !== "canceled"} className="desk-group" data-work-group={key}>
                <summary>
                  <ChevronDown />
                  {title}
                </summary>
                {groupRows.map((task) => {
                  const state = workState(task);
                  return (
                  <div key={task.number} data-work-state={state}>
                    <button
                      className="desk-row"
                      aria-pressed={
                        task.kind === "task" ? task.source_id === taskId : highlight === task.number
                      }
                      onClick={() => jump(task)}
                      title={task.title}
                    >
                      <Status status={state} zh={zh} />
                      <small>#{task.number}</small>
                      <span>{task.title || task.source_id}</span>
                      <small>
                        {state === "needs_you" ? statusName(task.status, zh) : workStateLabel(state, zh)}
                      </small>
                    </button>
                    {task.kind === "task" &&
                      task.source_id === taskId &&
                      taskSnapshot?.task.id === taskId && (
                        <div className="desk-task-threads">
                          {taskSnapshot.items.map((item) => {
                            const request = pending(task).find(
                              ([, q]) =>
                                q.attempt_id === item.attempt_id ||
                                (q.kind !== "decision" && q.run_id === item.run_id),
                            );
                            const state = request?.[1].kind ?? item.status;
                            return (
                              <button
                                type="button"
                                className="desk-row"
                                key={item.id}
                                data-task-thread={item.item_key}
                                title={item.title}
                                onClick={() => {
                                  setMonitor(undefined);
                                  returnToTask();
                                  setFocusRequest({ task: task.source_id, attempt: item.attempt_id });
                                }}
                              >
                                <Status status={state} zh={zh} />
                                <span>{item.title || item.item_key}</span>
                                <small>{statusName(state, zh)}</small>
                              </button>
                            );
                          })}
                        </div>
                      )}
                  </div>
                  );
                })}
              </details>
            );
          })}
          {!visibleTasks.length && (
            <p className="desk-note">
              {search
                ? t("没有匹配的任务", "No matching tasks")
                : t(
                    "创建目标分工或关联会话后，任务会出现在这里。",
                    "Create a goal plan or link a session to track tasks here.",
                  )}
            </p>
          )}
          {!archived && (
            <div className="desk-actions">
              <button className="desk-link" onClick={() => setActiveTaskId("new")}>
                <Plus />
                {t("新建目标分工", "New goal plan")}
              </button>
              <button className="desk-link" onClick={() => show("link")}>
                <Plus />
                {t("关联独立会话", "Link a session")}
              </button>
              <button className="desk-link" onClick={() => show("plan")}>
                <ListChecks />
                {t("按节点分工", "Plan from nodes")}
              </button>
            </div>
          )}
          <AutomationRulesSection canvasId={cid} zh={zh} />
        </div>
        {resource === "files" && (
          <>
            <button className="desk-row" onClick={() => showDeskTool("files")}>
              <GitBranch />
              {repoStatus?.branch || t("文件与 Git", "Files & Git")}
              <small>{repoStatus?.head_sha?.slice(0, 8)}</small>
            </button>
            {repoStatus?.dirty_files.map((f) => (
              <button
                className="desk-row"
                key={f.path}
                onClick={() => void openRepoDiff(f.path, f.status[1] === " ").catch(reportError)}
              >
                <Files />
                <span>{f.path}</span>
                <small>{f.status}</small>
              </button>
            ))}
            {tasks.flatMap((task) =>
              task.attempts
                .filter((a) => a.checkout_id)
                .map((a) => (
                  <button
                    className="desk-row"
                    key={a.attempt_id}
                    onClick={() => void openRepoDiff(undefined, false, a.checkout_id!).catch(reportError)}
                  >
                    <GitBranch />
                    <span>
                      #{task.number} · {a.node_id}
                    </span>
                    <small>{a.checkout_id?.slice(-6)}</small>
                  </button>
                )),
            )}
            <button className="desk-row" onClick={() => showDeskTool("canvas")}>
              <Network />
              {t("查看项目结构", "Project structure")}
            </button>
          </>
        )}
      </div>
    </aside>
  );
}
