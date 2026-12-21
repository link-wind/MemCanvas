import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import {
  ChevronDown,
  Ellipsis,
  Files,
  GitBranch,
  Home,
  Laptop,
  ListChecks,
  MessagesSquare,
  Network,
  PanelRight,
  Pencil,
  Plug,
  Plus,
  Settings,
} from "lucide-react";
import { reportError } from "../agents/dispatch";
import { AutomationRulesSection } from "../coordination/AutomationRulesSection";
import { Avatar, Icon, SessionRow } from "./DeskControls";
import { Status, statusName } from "./Status";
import type { DeskNavigation } from "./useDeskNavigation";

export function ResourcePanel({ desk }: { desk: DeskNavigation }) {
  const { showDeskTool, sessionsById, zh, t, bot, cid, workers, homeLabel, show, archived } = desk;
  const { pending, waiting, mine, tasks, group, count } = desk.model;
  const { discoveringCodingAgents, preferredCodingAgent, codingAgents, repoStatus, openRepoDiff } =
    useWorkspaceStore();
  const { openSettingsModal } = useModalStore.getState();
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
    ["home", t("主页", "Home"), Home],
    ["connections", t("连接", "Connections"), Plug],
    ["chats", t("会话", "Chats"), MessagesSquare],
    ["files", t("文件", "Files"), Files],
  ] as const;
  const groups = [
    ["working", t("进行中", "In progress")],
    ["planned", t("计划中", "Planned")],
    ["closed", t("已结束", "Closed")],
  ] as const;
  const visibleTasks = tasks.filter((task) => match("#" + task.number + " " + task.title) || match(bot.name));
  const resourceToggle = (
    <Icon label={t("切换资源栏", "Toggle resources")} onClick={() => setRight(!right)}>
      <PanelRight />
    </Icon>
  );
  return (
    <>
      <aside className="desk-resources" hidden={!right || !!monitor || showInspector}>
        <div className="desk-bar">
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
          {resourceToggle}
        </div>
        <div className="desk-list">
          <div className="desk-owner">
            <Avatar bot={bot} />
            <div>
              <strong>{bot.name}</strong>
              <small>{count(bot)}</small>
            </div>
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
              const groupRows = visibleTasks.filter((task) => group(task) === key);
              if (!groupRows.length) return null;
              return (
                <details key={key} open className="desk-group">
                  <summary>
                    <ChevronDown />
                    {title}
                  </summary>
                  {groupRows.map((task) => (
                    <div key={task.number}>
                      <button
                        className="desk-row"
                        aria-pressed={
                          task.kind === "task" ? task.source_id === taskId : highlight === task.number
                        }
                        onClick={() => jump(task)}
                        title={task.title}
                      >
                        <Status status={task.status} zh={zh} />
                        <small>#{task.number}</small>
                        <span>{task.title || task.source_id}</span>
                        <small>{statusName(task.status, zh)}</small>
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
                  ))}
                </details>
              );
            })}
            {!visibleTasks.length && (
              <p className="desk-note">
                {search
                  ? t("没有匹配的任务", "No matching tasks")
                  : t(
                      "关联会话或创建计划后，任务会出现在这里。",
                      "Link a session or create a plan to see its tasks.",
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
          {resource === "connections" && (
            <>
              <p className="desk-heading">{t("本机 Agent", "Local agents")}</p>
              <button className="desk-link" onClick={() => openSettingsModal("coding")}>
                <Settings />
                {t("管理 Agent", "Manage agents")}
              </button>
              <button className="desk-link" onClick={() => openSettingsModal("accounts")}>
                <Laptop />
                {t("AI 提供商账户", "AI provider accounts")}
              </button>
              {discoveringCodingAgents && (
                <p className="desk-note" role="status">
                  {t("正在检测…", "Scanning…")}
                </p>
              )}
              {codingAgents.map((a) => (
                <button key={a.id} className="desk-row" onClick={() => openSettingsModal("coding", a.id)}>
                  <Laptop />
                  {a.name}
                  <small>
                    {!a.available
                      ? t("未检测到", "Not detected")
                      : a.id === preferredCodingAgent
                        ? t("默认", "Default")
                        : t("已安装", "Installed")}
                  </small>
                </button>
              ))}
            </>
          )}
          {resource === "chats" && (
            <>
              <button className="desk-row" onClick={() => chooseBot(bot)}>
                <Home />
                {homeLabel}
              </button>
              {workers
                .filter((s) => mine.has(s.id))
                .map((session) => (
                  <SessionRow key={session.id} session={session} desk={desk} />
                ))}
              {!archived && (
                <button className="desk-row" onClick={() => show("link")}>
                  <Plus />
                  {t("关联独立会话", "Link a session")}
                </button>
              )}
            </>
          )}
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
    </>
  );
}
