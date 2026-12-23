import { Patrol, usePatrol } from "./SuggestionsCard";
import { ComposerBots, ComposerCommands } from "../chat/composer/ComposerAutocompleteMenu";
import { useComposerMediaStore } from "../chat/composer/useComposerMediaStore";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { ArrowLeft, FolderOpen } from "lucide-react";
import type { BotView } from "../../api/types";
import { ResizablePaneShell } from "../../components/ui";
import { isMacTauri } from "../../platform/bridge";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useAttentionSync } from "../../stores/useAttentionStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { CanvasOverlayHost } from "./CanvasOverlayHost";
import { CanvasDetails } from "./CanvasPanels";
import { BotOfferActions } from "./BotOfferCard";
import { ChatHost } from "./ChatHost";
import "./desk.css";
import { DeskDialog } from "./DeskDialog";
import { DeskTabs } from "./DeskTabs";
import { ExecutionDesk } from "./ExecutionDesk";
import { ResourcePanel } from "./ResourcePanel";
import { useBotHome } from "./useBotHome";
import { useDeskNavigation } from "./useDeskNavigation";
import { WorkspaceRail } from "./WorkspaceRail";

export function BotHome({ conversationCanvas }: { conversationCanvas?: string | null }) {
  const { workspace, locale, setActivePage } = useWorkspaceStore();
  const cid = useCanvasStore((s) => conversationCanvas ?? s.activeCanvasId);
  const zh = locale === "zh";
  if (workspace && cid) return <Workspace cid={cid} dir={workspace.workspace_dir} />;
  return (
    <div className="desk desk-empty" data-tauri-drag-region="">
      <h1>{workspace?.name || "MemCanvas"}</h1>
      <div className="desk-actions">
        {!workspace?.project_id && <button className="desk-primary"
          onClick={() => useModalStore.getState().openCreateCanvasModal()}>
          {zh ? "新建空白画布" : "New blank canvas"}
        </button>}
        <button className="desk-link" onClick={() => useModalStore.getState().openWorkspaceModal()}>
          <FolderOpen />
          {zh ? "打开项目" : "Open Project"}
        </button>
      </div>
      <button className="desk-link" onClick={() => setActivePage("canvas")}>
        <ArrowLeft />
        {zh ? "返回画布" : "Back to canvas"}
      </button>
    </div>
  );
}

type Request = ReturnType<typeof useBotHome>["request"];
function Workspace({ cid, dir }: { cid: string; dir: string }) {
  const { view, request, error } = useBotHome(cid, dir);
  const { locale, setActivePage } = useWorkspaceStore();
  if (!view)
    return (
      <div className="desk desk-empty" data-tauri-drag-region="">
        <p role="status">{error || (locale === "zh" ? "正在读取会话…" : "Loading conversations…")}</p>
        {error && (
          <button className="desk-link" onClick={() => void request()}>
            {locale === "zh" ? "重试" : "Retry"}
          </button>
        )}
        <button className="desk-link" onClick={() => setActivePage("canvas")}>
          <ArrowLeft />
          {locale === "zh" ? "返回画布" : "Back to canvas"}
        </button>
      </div>
    );
  return <Desktop view={view} request={request} />;
}

function Desktop({ view, request }: { view: BotView; request: Request }) {
  const desk = useDeskNavigation(view, request);
  useAttentionSync(desk);
  const { deskTool, showDeskTool, zh, t, bot, workers, independent, sheet, setSheet, root, dual, show, back } =
    desk;
  const { openSettingsModal } = useModalStore.getState();
  const { showDirectory, showInspector, left, right } = desk.layout;
  const { setActiveTaskId, setDraftSeedNodes, setSeedGoal, taskForSession } = desk.plan;
  const { openSession } = desk.tabs;
  const { monitor, storage, watch, startWatch } = desk.watcher;
  const startPlanFromDraft = () => {
    const draft = (useAgentThreadsStore.getState().draftsBySession[bot.home_session_id] ?? "").trim();
    const refs = useComposerMediaStore.getState().memoryRefsBySession[bot.home_session_id] ?? [];
    setActiveTaskId("new");
    if (refs.length) {
      setDraftSeedNodes(refs.map((r) => r.nodeId));
      useComposerMediaStore.getState().clearMemoryRefs(bot.home_session_id);
    }
    if (draft) setSeedGoal(draft);
  };
  const patrol = usePatrol(bot, view.writable, right, () => desk.tabs.chooseBot(bot));
  const actions = [
    { name: "plan", label: t("新建目标分工", "New goal plan"), run: startPlanFromDraft },
    { name: "split", label: dual, run: () => startWatch() },
    ...(bot.archived ? [] : [{ name: "link", label: t("关联独立会话", "Link a session"), run: () => show("link") }]),
    { name: "session", label: t("新建独立会话", "New independent session"), run: () => show("session") },
    { name: "new", label: t("新建独立会话", "New session"), run: () => show("session") },
    { name: "nodes", label: t("按节点分工", "Plan from nodes"), run: () => show("plan") },
    { name: "settings", label: t("配置本机 Agent", "Configure local agents"), run: () => openSettingsModal("coding") },
    { name: "canvas", label: t("查看项目结构", "Project structure"), run: () => showDeskTool("canvas") },
    { name: "files", label: t("文件与 Git", "Files & Git"), run: () => showDeskTool("files") },
    { name: "diff", label: t("查看文件与变更", "Files & Git diff"), run: () => showDeskTool("files") },
    ...(patrol.allowed ? [
      { name: "look-around", label: t("快速巡检", "Quick patrol"), run: () => void patrol.run("quick") },
      { name: "deep-patrol", label: t("深度巡检", "Deep patrol"), run: () => void patrol.run("deep") },
    ] : []),
  ];
  const hasLeft = left || showDirectory;
  const hasRight = showInspector || (right && !monitor && !deskTool);
  const rightSlot = showInspector ? (
    <CanvasDetails zh={zh} />
  ) : right && !monitor && !deskTool ? (
    <ResourcePanel desk={desk} />
  ) : undefined;
  return (
    <div ref={root} data-overlay-root="" className={"desk" + (isMacTauri() ? " desk-mac" : "")}>
      <BotOfferActions.Provider value={{ writable: view.writable, request: async params => {
        const next = await request(params);
        if (next) {
          desk.watcher.setMonitor(undefined);
          setActiveTaskId(null);
        }
        return next;
      } }}>
      <Patrol.Provider value={patrol}>
      <ComposerBots.Provider value={view}>
      <ComposerCommands.Provider value={actions}>
        <div className="desk-body">
          <ResizablePaneShell
            storageId="mc:desk-shell"
            left={hasLeft ? <WorkspaceRail desk={desk} /> : undefined}
            right={rightSlot}
            leftLabel={t("调整左侧栏宽度", "Resize sidebar")}
            rightLabel={t("调整右侧栏宽度", "Resize inspector")}
          >
            <div
              className={
                "desk-main" +
                (!hasLeft ? " desk-wide" : "") +
                (hasRight ? " desk-has-right" : "")
              }
              hidden={!!monitor}
            >
              <DeskTabs desk={desk} />
              <CanvasOverlayHost desk={desk} />
              <ChatHost desk={desk} />
            </div>
            {monitor && (
              <ExecutionDesk
                pair={monitor}
                taskForSession={taskForSession}
                sessions={workers}
                onChange={watch}
                close={back}
                zh={zh}
                storage={storage}
              />
            )}
          </ResizablePaneShell>
        </div>
      </ComposerCommands.Provider>
      </ComposerBots.Provider>
      </Patrol.Provider>
      </BotOfferActions.Provider>
      {sheet && (
        <DeskDialog
          key={sheet.kind}
          sheet={sheet}
          close={() => setSheet(undefined)}
          zh={zh}
          sessions={workers}
          independent={independent}
          request={request}
          change={(kind) => show(kind, sheet.bot)}
          watch={watch}
          actions={actions}
          startPlan={(ids) => {
            setActiveTaskId("new");
            setDraftSeedNodes(ids);
          }}
          openSession={openSession}
        />
      )}
    </div>
  );
}
