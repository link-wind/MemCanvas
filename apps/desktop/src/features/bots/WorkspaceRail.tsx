import { ProjectPicker } from "./ProjectPicker";
import { useEntityEntry } from "../../stores/keyed";
import { useAttentionStore } from "../../stores/useAttentionStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useState } from "react";
import {
  ArrowLeft,
  ChevronDown,
  GitBranch,
  Home,
  ListChecks,
  MessagesSquare,
  Network,
  PanelLeft,
  Plus,
  Search,
  Settings,
  SunMoon,
} from "lucide-react";
import { SelectMenu } from "../../components/ui";
import { ActionMenu } from "../../components/ui/ActionMenu";
import { CanvasDirectory } from "./CanvasPanels";
import { Avatar, Icon, SessionRow } from "./DeskControls";
import { SessionDirectory } from "./SessionDirectory";
import { Status } from "./Status";
import type { DeskNavigation } from "./useDeskNavigation";

function BotUnreadDot({ botId, zh }: { botId: string; zh: boolean }) {
  const unread = useEntityEntry(useAttentionStore, "unreadDoneByBot", botId) ?? 0;
  if (!unread) return null;
  return (
    <i
      className="desk-unread-dot"
      data-unread-done="true"
      role="status"
      aria-label={zh ? "有已完成更新" : "Unread completion"}
    />
  );
}

export function WorkspaceRail({ desk }: { desk: DeskNavigation }) {
  const {
    view,
    request,
    deskTool,
    showDeskTool,
    zh,
    t,
    bot,
    workers,
    independent,
    dual,
    homeLabel,
    show,
    back,
    busy,
  } = desk;
  const { byBot, related, forBot, mine, count, ordered, matchesState } = desk.model;
  const { setActivePage, wsConnected, repoStatus, toggleThemeQuick } = useWorkspaceStore();
  const { openWorkspaceModal, openSettingsModal } = useModalStore.getState();
  const [filter, setFilter] = useState(false);
  const [taskState, setTaskState] = useState("");
  const [ownerId, setOwnerId] = useState("");

  const {
    directory,
    setDirectory,
    showDirectory,
    query,
    setQuery,
    left,
    setLeft,
    setRight,
    setResource,
    searchBox,
    search,
    match,
  } = desk.layout;
  const { taskSource, activeTaskId, jump } = desk.plan;
  const { tools, active, main, openSession, chooseBot } = desk.tabs;
  const { monitor, setMonitor, startWatch } = desk.watcher;
  const results = ordered.filter(
    (task) =>
      (!filter || ((!ownerId || task.bot_id === ownerId) && matchesState(task, taskState))) &&
      (match("#" + task.number + " " + task.title) ||
        match(view.bots.find((b) => b.id === task.bot_id)?.name ?? "")),
  );
  const visibleBots = view.bots.filter(
    (b) =>
      (!b.archived || search || bot.id === b.id) &&
      (match(b.name + " " + b.role) ||
        byBot(b).some((a) => match("#" + a.number + " " + a.title)) ||
        workers.some((s) => related(b).has(s.id) && match(s.title))),
  );
  const botWorkers = workers.filter((s) => mine.has(s.id));
  const dirtyCount = repoStatus?.dirty_files.length ?? 0;
  const sidebarToggle = (
    <Icon label={t("切换侧栏", "Toggle sidebar")} onClick={() => setLeft(!left)}>
      <PanelLeft />
    </Icon>
  );
  const sidebarSettings = (
    <div className="desk-tools">
      <Icon label={t("设置", "Settings")} onClick={() => openSettingsModal()}>
        <Settings />
      </Icon>
      {(!wsConnected || busy > 0) && (
        <span className="desk-live-chip" role="status">
          <i className={"desk-live-dot" + (!wsConnected ? " is-offline" : "")} aria-hidden />
          {!wsConnected
            ? t("正在重连", "Reconnecting")
            : t(`${busy} 运行中`, `${busy} running`)}
        </span>
      )}
      <div className="ml-auto" />
      <Icon label={t("切换主题", "Toggle theme")} onClick={() => toggleThemeQuick()}>
        <SunMoon />
      </Icon>
    </div>
  );
  return (
    <>
      {showDirectory && <CanvasDirectory zh={zh}>{sidebarSettings}</CanvasDirectory>}
      {left && (
        <aside className="desk-side" hidden={showDirectory}>
          <div className="desk-bar desk-brand" data-tauri-drag-region="">
            <strong data-tauri-drag-region="">MemCanvas</strong>
            {sidebarToggle}
            <div className="ml-auto" />
            {(deskTool || monitor || activeTaskId || taskSource || !main || tools.length > 0) && (
              <Icon label={t("返回", "Back")} onClick={back}>
                <ArrowLeft />
              </Icon>
            )}
          </div>
          <ProjectPicker zh={zh} add={() => openWorkspaceModal()} />
          <label className="desk-search">
            <Search />
            <input
              ref={searchBox}
              type="search"
              value={query}
              aria-label={t("搜索", "Search")}
              placeholder={t("搜索任务、Bot 或会话", "Search tasks, bots or chats")}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
          <button
            className="desk-row"
            aria-pressed={deskTool === "canvas"}
            onClick={() => useWorkspaceStore.getState().openProjectMemoryList()}
          >
            <Network />
            {t("项目记忆", "Project memory")}
          </button>
          <button
            className="desk-row"
            aria-label={t("文件与 Git", "Files & Git")}
            aria-pressed={deskTool === "files"}
            onClick={() => showDeskTool("files")}
          >
            <GitBranch />
            <span>{t("文件与 Git", "Files & Git")}</span>
            <small>{dirtyCount || ""}</small>
          </button>
          <button
            className="desk-row"
            aria-pressed={filter}
            onClick={() => {
              setDirectory(false);
              setFilter(!filter);
              setRight(true);
              setResource("home");
              setMonitor(undefined);
            }}
          >
            <ListChecks />
            {t("任务", "Tasks")}
            <small>{view.tasks.length || ""}</small>
          </button>
          <button
            className="desk-row"
            aria-pressed={directory}
            onClick={() => {
              setDirectory(!directory);
              setFilter(false);
            }}
          >
            <MessagesSquare />
            {t("所有会话", "All sessions")}
          </button>
          <div className="desk-list">
            {directory ? (
              <SessionDirectory
                bots={view.bots}
                workers={workers}
                independent={independent}
                related={related}
                match={match}
                zh={zh}
                renderSession={(session) => <SessionRow key={session.id} session={session} desk={desk} />}
                active={activeTaskId || deskTool || monitor ? null : active}
                openHome={(b) => void openSession(b.home_session_id)}
                add={() => show("session")}
                manage={() => setActivePage("agents")}
              />
            ) : (
              <>
                {filter || search ? (
                  <div className="desk-section">
                    {filter && (
                      <div className="grid grid-cols-2 gap-1">
                        <SelectMenu
                          ariaLabel={t("任务状态", "Task status")}
                          variant="ghost"
                          size="xs"
                          value={taskState}
                          onSelect={setTaskState}
                          options={[
                            { value: "", label: t("全部状态", "All states") },
                            { value: "needs_you", label: t("待你处理", "Needs you") },
                            { value: "working", label: t("进行中", "Working") },
                            { value: "waiting", label: t("等待中", "Waiting") },
                            { value: "done", label: t("已完成", "Done") },
                            { value: "canceled", label: t("已取消", "Canceled") },
                            { value: "question", label: t("待回复", "Needs reply") },
                            { value: "decision", label: t("待决策", "Needs decision") },
                            { value: "approval", label: t("待审批", "Needs approval") },
                            { value: "failed", label: t("失败", "Failed") },
                            { value: "awaiting_verification", label: t("待验收", "Awaiting review") },
                          ]}
                        />
                        <SelectMenu
                          ariaLabel={t("负责人", "Owner")}
                          variant="ghost"
                          size="xs"
                          value={ownerId}
                          onSelect={setOwnerId}
                          options={[
                            { value: "", label: t("全部负责人", "All owners") },
                            ...view.bots.map((b) => ({ value: b.id, label: b.name })),
                          ]}
                        />
                      </div>
                    )}
                    {filter && !results.length && (
                      <p className="desk-note">{t("没有匹配的任务", "No matching tasks")}</p>
                    )}
                    {results.map((task) => (
                      <button
                        key={task.number}
                        className="desk-row"
                        onClick={async () => {
                          if (task.bot_id !== bot.id && !(await request({ bot_id: task.bot_id }))) return;
                          jump(task);
                        }}
                      >
                        <Status status={task.status} zh={zh} />
                        <span>
                          #{task.number}　{task.title}
                        </span>
                      </button>
                    ))}
                  </div>
                ) : null}
                <div className="desk-heading">
                  <ChevronDown />
                  Bots
                  <div className="ml-auto" />
                  <Icon label={t("新建 Bot", "New bot")} onClick={() => show("create")}>
                    <Plus />
                  </Icon>
                </div>
                {visibleBots.map((b) => (
                  <div key={b.id}>
                    <ActionMenu
                      items={[
                        { label: dual, run: () => startWatch(b) },
                        {
                          label: t("编辑 Bot", "Edit bot"),
                          disabled: !!b.archived,
                          run: () => show("edit", b),
                        },
                        {
                          label: t("关联独立会话", "Link a session"),
                          disabled: !!b.archived,
                          run: () => show("link", b),
                        },
                        {
                          label: t("归档 Bot", "Archive bot"),
                          disabled: !!b.coordinator || !!b.archived,
                          run: () => show("archive", b),
                        },
                      ]}
                      trigger={
                        <button
                          className="desk-bot"
                          data-bot={b.id}
                          aria-pressed={b.id === bot.id}
                          onClick={() => chooseBot(b)}
                        >
                          <Avatar bot={b} />
                          <span>
                            <strong>{b.name}</strong>
                            <small>{count(b)}</small>
                          </span>
                          {forBot(b).length > 0 ? (
                            <Status status="needs_you" zh={zh} />
                          ) : (
                            <BotUnreadDot botId={b.id} zh={zh} />
                          )}
                        </button>
                      }
                    />
                    {b.id === bot.id && botWorkers.length > 0 && (
                      <div className="desk-children">
                        <button
                          className="desk-row"
                          aria-current={main && !monitor && !activeTaskId ? "page" : undefined}
                          onClick={() => chooseBot(b)}
                        >
                          <Home />
                          {homeLabel}
                        </button>
                        {botWorkers.map((session) => (
                          <SessionRow key={session.id} session={session} desk={desk} />
                        ))}
                      </div>
                    )}
                  </div>
                ))}
                <div className="desk-heading">
                  <ChevronDown />
                  {t("独立会话", "Independent")}
                  <div className="ml-auto" />
                  <Icon label={t("新建独立会话", "New independent session")} onClick={() => show("session")}>
                    <Plus />
                  </Icon>
                </div>
                {independent
                  .filter((s) => match(s.title))
                  .map((session) => (
                    <SessionRow key={session.id} session={session} desk={desk} />
                  ))}
                {search && !visibleBots.length && !independent.some((s) => match(s.title)) && (
                  <p className="desk-note">{t("没有匹配的记录", "No results")}</p>
                )}
              </>
            )}
          </div>
          {sidebarSettings}
        </aside>
      )}
    </>
  );
}
