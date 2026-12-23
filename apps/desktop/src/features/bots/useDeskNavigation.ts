import { useDeskThreads } from "../../stores/threadSelectors";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { BotTask, BotView, TaskSnapshot, WorkbenchBot } from "../../api/types";
import { hasOpenModalOrMenu, isEditableTarget, isImeComposing } from "../../components/ui";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { reportError } from "../agents/dispatch";
import { type Sheet, type SheetState } from "./DeskDialog";
import { type Pair } from "./ExecutionDesk";
import { useDeskReading } from "./deskReading";
import { deskModel } from "./deskModel";
import { readPreference, savePreference, useBotHome } from "./useBotHome";
type DeskTool = "canvas" | "files";
type Request = ReturnType<typeof useBotHome>["request"];
type Resource = "home" | "files";


export type DeskNavigation = ReturnType<typeof useDeskNavigation>;

export function useDeskNavigation(view: BotView, request: Request) {
  const {
    locale,
    activePage,
    deskTool,
    showDeskTool,
    memoryPanelOpen,
    setMemoryPanelOpen,
    canvasDirectoryOpen,
    canvasInspectorOpen,
    setLeftSidebarOpen,
    setRightSidebarOpen,
    sessionDirectoryOpen: directory,
    setSessionDirectoryOpen: setDirectory,
    pendingDeskSession,
    pushToast,
    pendingDraftNodeIds,
    pendingTaskId,
    consumePendingDraftNodes,
    consumePendingTaskId,
  } = useWorkspaceStore();
  const { sessionsById, inbox, activeRunBySession, runsById } = useDeskThreads(view.canvas_id);
  const zh = locale === "zh";
  const t = (cn: string, en: string) => (zh ? cn : en);
  const bot = view.bots.find((b) => b.id === view.bot_id)!;
  const cid = view.canvas_id;
  const boardId = useCanvasStore((s) => s.activeCanvasId) ?? cid;
  const showDirectory = deskTool === "canvas" && canvasDirectoryOpen;
  const showInspector = deskTool === "canvas" && canvasInspectorOpen;
  const sessions = Object.values(sessionsById);
  const home = sessionsById[bot.home_session_id];
  const workers = sessions.filter((s) => !view.bots.some((b) => b.home_session_id === s.id));
  const independent = workers.filter(
    (s) => !s.archived && !view.tasks.some((task) => task.session_ids.includes(s.id)),
  );
  const [query, setQuery] = useState("");
  const [left, setLeft] = useState(true);
  const [right, setRight] = useState(false);
  const [resource, setResource] = useState<Resource>("home");
  const searchBox = useRef<HTMLInputElement>(null);
  const [sheet, setSheet] = useState<SheetState>();
  const [monitor, setMonitor] = useState<Pair>();
  const [taskSnapshot, setTaskSnapshot] = useState<TaskSnapshot>();
  const [focusRequest, setFocusRequest] = useState<{ task: string; attempt: string; interaction?: string }>();
  const [taskId, setTaskId] = useState<string | null>(null);
  const [taskSource, setTaskSource] = useState<string | null>(null);
  const [editPlan, setEditPlan] = useState(false);
  const [inlineGoal, setInlineGoal] = useState(false);
  const activeTaskId = taskSource || inlineGoal ? null : taskId;
  const [tools, setTools] = useState<DeskTool[]>([]);
  const [seedGoal, setSeedGoal] = useState("");
  const origin = useRef<HTMLElement | null>(null);
  const previousTool = useRef<DeskTool | null>(null);
  const currentTask = view.tasks.find((task) => task.kind === "task" && task.source_id === taskId);
  const closed = currentTask && ["completed", "cancelled"].includes(currentTask.status);
  const draftTarget = closed ? null : activeTaskId;
  function setActiveTaskId(id: string | null, edit = false) {
    setEditPlan(edit);
    showDeskTool(null);
    setTaskSource(null);
    if (id !== taskId) setTaskSnapshot(undefined);
    setFocusRequest(undefined);
    setTaskId(id);
    setInlineGoal(id === "new");
    if (id === "new") {
      select(bot.home_session_id);
      setMonitor(undefined);
    }
    setDraftSeedNodes(undefined);
    setSeedGoal("");
  }
  const [draftSeedNodes, setDraftSeedNodes] = useState<string[] | undefined>(undefined);
  const { perBot, setTabs, reading } = useDeskReading(view.workspace_id, cid);

  useEffect(() => {
    if (pendingDraftNodeIds && pendingDraftNodeIds.length > 0) {
      const nodes = consumePendingDraftNodes();
      if (nodes?.length) {
        setMonitor(undefined);
        if (!draftTarget) setActiveTaskId("new");
        setDraftSeedNodes(nodes);
      }
    }
  }, [pendingDraftNodeIds, consumePendingDraftNodes]);

  useEffect(() => {
    if (pendingTaskId) {
      const tid = consumePendingTaskId();
      if (tid) {
        setMonitor(undefined);
        const target = view.tasks.find((task) => task.kind === "task" && task.source_id === tid);
        if (target && target.bot_id !== bot.id) {
          setActiveTaskId(null);
          setTools([]);
          void request({ bot_id: target.bot_id }).then((next) => {
            if (next?.bot_id === target.bot_id) setActiveTaskId(tid);
          });
        } else setActiveTaskId(tid);
      }
    }
  }, [pendingTaskId, consumePendingTaskId]);
  const [highlight, setHighlight] = useState<number>();

  const root = useRef<HTMLDivElement>(null);
  const restoreFocus = useRef<HTMLElement | null>(null);
  const active = perBot[bot.id]?.active || bot.home_session_id;
  const tabs = perBot[bot.id]?.tabs ?? [];
  const main = active === bot.home_session_id;
  // Record the focused editor before the toolbar takes focus. Hidden panes stay
  // mounted so their native selection and reading position survive a round trip.
  const lastEditor = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    if (deskTool) {
      setMonitor(undefined);
      if (!previousTool.current)
        origin.current = lastEditor.current ?? (document.activeElement as HTMLElement);
      setTools((prev) => (prev.includes(deskTool) ? prev : [...prev, deskTool]));
    } else if (previousTool.current) {
      const target = origin.current;
      if (target?.getClientRects().length) target.focus({ preventScroll: true });
      origin.current = null;
    }
    previousTool.current = deskTool;
  }, [deskTool]);
  useEffect(() => {
    root.current
      ?.querySelector(".desk-tabs [data-active=true]")
      ?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [deskTool, tools, taskId, active]);
  function returnToOrigin() {
    showDeskTool(null);
  }
  function closeTool(tool: DeskTool) {
    if (deskTool === tool) returnToOrigin();
    setTools((prev) => prev.filter((item) => item !== tool));
  }
  function returnToTask() {
    if (taskSource) select(taskSource);
    setTaskSource(null);
    returnToOrigin();
  }
  const search = query.trim().toLowerCase();
  const match = (text: string) => text.toLowerCase().includes(search);
  const storage = JSON.stringify(["mc:pair", view.workspace_id, cid, bot.id]);
  const dual = t("并排查看", "View side by side");
  const homeLabel = t("主对话", "Home chat");
  const show = (kind: Sheet, owner = bot) => setSheet({ kind, bot: owner });
  const model = deskModel(view, bot, runsById, activeRunBySession, inbox, zh);
  const { byBot, pending } = model;
  function select(id: string, owner = bot) {
    setTabs((prev) => {
      const previous = prev[owner.id]?.tabs ?? [];
      const tabs = id === owner.home_session_id || previous.includes(id) ? previous : [...previous, id];
      return { ...prev, [owner.id]: { active: id, tabs } };
    });
  }
  async function openSession(id: string) {
    const threads = useAgentThreadsStore.getState();
    const ownerId = view.tasks.find((task) => task.session_ids.includes(id))?.bot_id;
    const owner = view.bots.find((b) => b.home_session_id === id || b.id === ownerId) ?? bot;
    if (threads.sessionsById[id]?.canvas_id !== cid) {
      pushToast(t("来源会话已失效", "Source session unavailable"), "error");
      return;
    }
    if (owner.id !== bot.id) {
      const next = await request({ bot_id: owner.id });
      if (next?.bot_id !== owner.id) return;
      setActiveTaskId(null);
      setTools([]);
      setHighlight(undefined);
    } else if (activeTaskId && !taskSource) setTaskSource(active);
    setMonitor(undefined);
    returnToOrigin();
    select(id, owner);
    void threads.loadHistory(cid, id).catch(reportError);
  }
  useEffect(() => {
    if (!pendingDeskSession || activePage !== "bots") return;
    const { id, canvasId, botId } = pendingDeskSession;
    let disposed = false;
    async function locate() {
      const threads = useAgentThreadsStore.getState();
      if (canvasId === cid && !threads.sessionsById[id]) await threads.loadSessions(cid);
      if (disposed || useWorkspaceStore.getState().pendingDeskSession !== pendingDeskSession) return;
      useWorkspaceStore.setState({ pendingDeskSession: null });
      if (canvasId === cid && botId) chooseBot({ id: botId });
      else if (canvasId === cid) void openSession(id);
    }
    void locate().catch((err) => {
      if (disposed || useWorkspaceStore.getState().pendingDeskSession !== pendingDeskSession) return;
      useWorkspaceStore.setState({ pendingDeskSession: null });
      reportError(err);
    });
    return () => { disposed = true; };
  }, [pendingDeskSession, cid, activePage]);
  function closeTab(id: string) {
    const destination = taskSource && taskSource !== id ? taskSource : bot.home_session_id;
    if (active === id && !activeTaskId) {
      setTaskSource(null);
      returnToOrigin();
    } else if (taskSource === id) setTaskSource(bot.home_session_id);
    setTabs((prev) => ({
      ...prev,
      [bot.id]: { active: active === id ? destination : active, tabs: tabs.filter((t) => t !== id) },
    }));
  }
  function chooseBot(b: Pick<WorkbenchBot, "id">) {
    setMonitor(undefined);
    setActiveTaskId(null);
    setHighlight(undefined);
    if (b.id === bot.id) select(bot.home_session_id);
    else {
      setTools([]);
      void request({ bot_id: b.id });
    }
  }
  function watch(pair: Pair) {
    returnToOrigin();
    savePreference(storage, JSON.stringify(pair));
    setMonitor(pair);
  }
  function startWatch(owner = bot, trigger?: HTMLElement) {
    const from = root.current?.querySelector<HTMLElement>('[data-bot="' + owner.id + '"]');
    restoreFocus.current = trigger ?? from ?? (document.activeElement as HTMLElement);
    if (owner.id !== bot.id) {
      void request({ bot_id: owner.id }).then((next) => {
        if (next) setSheet({ kind: "watch", bot: owner });
      });
      return;
    }
    let saved: unknown;
    try {
      saved = JSON.parse(readPreference(storage));
    } catch {
      /* No previous pair */
    }
    if (
      Array.isArray(saved) &&
      saved.length === 2 &&
      saved[0] !== saved[1] &&
      saved.every((id) => workers.some((s) => s.id === id))
    )
      return watch([saved[0], saved[1]]);
    const owned = byBot(bot)
      .flatMap((task) => task.session_ids)
      .map((id) => sessionsById[id])
      .filter((s) => s && !s.archived);
    if (owned.length === 2) return watch([owned[0].id, owned[1].id]);
    show("watch");
  }
  function back() {
    if (deskTool) returnToOrigin();
    else if (monitor) {
      setMonitor(undefined);
      requestAnimationFrame(() => restoreFocus.current?.focus({ preventScroll: true }));
    } else if (taskSource) returnToTask();
    else if (activeTaskId || inlineGoal) {
      setActiveTaskId(null);
    } else if (!main) select(bot.home_session_id);
    else if (tools.length) showDeskTool(tools.at(-1)!);
  }
  useEffect(() => {
    if (activePage !== "bots") return;
    const key = (e: KeyboardEvent) => {
      if (e.defaultPrevented || isImeComposing(e) || hasOpenModalOrMenu()) return;
      if (
        !e.ctrlKey &&
        !e.metaKey &&
        !e.altKey &&
        !isEditableTarget(e.target) &&
        !document.querySelector("[data-mc-overlay='true']") &&
        ["[", "]", "?"].includes(e.key)
      ) {
        e.preventDefault();
        if (e.key === "?") useModalStore.getState().toggleShortcutsModal();
        else if (deskTool === "canvas" && e.key === "[") setLeftSidebarOpen(!showDirectory);
        else if (deskTool === "canvas") setRightSidebarOpen(!showInspector);
        else if (e.key === "[") setLeft((value) => !value);
        else if (!monitor) setRight((value) => !value);
        return;
      }
      if ((e.metaKey || e.ctrlKey) && !e.shiftKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (showDirectory) setLeftSidebarOpen(false);
        setLeft(true);
        requestAnimationFrame(() => {
          searchBox.current?.focus();
          searchBox.current?.select();
        });
        return;
      }
      if (e.key !== "Escape") return;
      if (e.target === searchBox.current && search) {
        e.preventDefault();
        setQuery("");
        return;
      }
      if (isEditableTarget(e.target) || document.querySelector("[data-mc-overlay='true']")) return;
      if (deskTool === "canvas" && memoryPanelOpen) {
        e.preventDefault();
        setMemoryPanelOpen(false);
        return;
      }
      if (showInspector || showDirectory) {
        e.preventDefault();
        if (showInspector) setRightSidebarOpen(false);
        else setLeftSidebarOpen(false);
        return;
      }
      if (deskTool || monitor || taskId || !main) {
        e.preventDefault();
        back();
      } else if (search) setQuery("");
      else if (directory) setDirectory(false);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });
  function jump(task: BotTask, key?: string) {
    setHighlight(task.number);
    setResource("home");
    setRight(true);
    setMonitor(undefined);
    if (task.kind === "task") {
      const requests = pending(task);
      const selected = key
        ? requests.find(([id]) => id === key)
        : requests.length === 1
          ? requests[0]
          : undefined;
      setActiveTaskId(task.source_id);
      if (selected) {
        const [id, entry] = selected;
        setFocusRequest({
          task: task.source_id,
          attempt: entry.attempt_id ?? "",
          interaction: entry.kind === "decision" ? entry.interaction_id : id,
        });
      }
      return;
    }
    setActiveTaskId(null);
    const questions = pending(task);
    const owner = view.bots.find((b) => b.id === task.bot_id);
    if (!owner) return;
    setTabs((prev) => ({
      ...prev,
      [owner.id]: { active: owner.home_session_id, tabs: prev[owner.id]?.tabs ?? [] },
    }));
    focusInStory(key ?? questions[0]?.[0], task);
  }
  function focusInStory(question?: string, task?: BotTask) {
    requestAnimationFrame(() => {
      const container = root.current;
      if (!container) return;
      let element = question
        ? Array.from(container.querySelectorAll<HTMLElement>("[data-question]")).find(
            (el) => el.dataset.question === question,
          )
        : Array.from(container.querySelectorAll<HTMLElement>(".desk-story [data-run]"))
            .reverse()
            .find((el) => {
              const rid = el.dataset.run!;
              return task?.session_ids.includes(
                runsById[rid]?.sessionId ?? view.timeline.find((r) => r.id === rid)?.session_id ?? "",
              );
            });
      if (!element && !question && task) {
        element = container.querySelector<HTMLElement>('[data-task="' + task.number + '"]') ?? undefined;
        const group = element?.closest("details");
        if (group) group.open = true;
      }
      if (!element) {
        pushToast(t("记录已失效，请刷新", "Record unavailable. Refresh to check."), "error");
        return;
      }
      element.focus({ preventScroll: true });
      element.scrollIntoView({ block: "center" });
    });
  }
  function taskForSession(id: string) {
    return view.tasks.find((task) => task.kind === "task" && task.session_ids.includes(id));
  }
  const busy = Object.values(activeRunBySession).length;
  const archived = !!bot.archived;
  return {
    view,
    request,
    activePage,
    deskTool,
    showDeskTool,
    sessionsById,
    activeRunBySession,
    zh,
    t,
    bot,
    cid,
    boardId,
    home,
    workers,
    independent,
    sheet,
    setSheet,
    reading,
    root,
    dual,
    homeLabel,
    show,
    back,
    archived,
    busy,
    model,
    layout: {
      showDirectory,
      showInspector,
      query,
      setQuery,
      left,
      setLeft,
      right,
      setRight,
      resource,
      setResource,
      searchBox,
      search,
      match,
      directory,
      setDirectory,
    },
    plan: {
      taskSnapshot,
      setTaskSnapshot,
      focusRequest,
      setFocusRequest,
      taskId,
      taskSource,
      setTaskSource,
      activeTaskId,
      editPlan,
      inlineGoal,
      setInlineGoal,
      seedGoal,
      setSeedGoal,
      currentTask,
      closed,
      draftTarget,
      setActiveTaskId,
      draftSeedNodes,
      setDraftSeedNodes,
      highlight,
      returnToTask,
      jump,
      focusInStory,
      taskForSession,
    },
    tabs: {
      active,
      tabs,
      main,
      lastEditor,
      returnToOrigin,
      closeTool,
      tools,
      select,
      openSession,
      closeTab,
      chooseBot,
    },
    watcher: { monitor, setMonitor, storage, restoreFocus, watch, startWatch },
  };
}
