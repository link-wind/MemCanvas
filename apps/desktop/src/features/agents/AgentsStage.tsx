import { useStageRuns, useSessionInbox } from "../../stores/threadSelectors";
import { useEntityEntry } from "../../stores/keyed";
import { NoteSender, type SendFileNotes } from "../chat/diffNotes";
import { InlineTurnDiff } from "../chat/InlineTurnDiff";
import { Message, followUps } from "../chat/Message";
import { TurnWorkingStatus } from "../chat/TurnWorkingStatus";
import { JumpToLatestButton } from "../chat/JumpToLatestButton";
import { MessageRail } from "../chat/MessageRail";
import { MemoryUpdatedRow } from "../chat/MemoryUpdatedRow";
import { MemoryReceiptRow } from "../chat/MemoryReceiptRow";
import { DockedPromptCard } from "../chat/DockedPromptCard";
import { ChevronRight, GitBranch, PanelRight } from "lucide-react";
import { useContext, useLayoutEffect, useRef, useState } from "react";
import type { AgentSession, BotTask } from "../../api/types";
import { Button, IconButton } from "../../components/ui";
import { useAgentThreadsStore, type ThreadRun } from "../../stores/useAgentThreadsStore";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { RideAlongBadge } from "../chat/RideAlongBadge";
import { BotOfferCard, stripBotOffer } from "../bots/BotOfferCard";
import { PendingMessage } from "../chat/PendingMessage";
import { InboxPrompt } from "./InboxPrompt";
import { MarkdownView } from "../inspector/MarkdownView";
import { reportError } from "./dispatch";
import { BoundNodes, ThreadContextDrawer } from "./ThreadContextDrawer";
import { ThreadComposer } from "./ThreadComposer";

export { InboxPrompt } from "./InboxPrompt";

function RunPrompt({
  run,
  rewind,
  task,
  zh,
  sessionId,
}: {
  sessionId?: string;
  run: ThreadRun;
  rewind: boolean;
  task?: BotTask;
  zh: boolean;
}) {
  const attempt = task?.attempts.find((a) => a.session_id === run.sessionId && a.run_id === run.id);
  if (!task || !attempt) {
    return (
      <Message
        message={{ id: run.id, text: run.prompt }}
        zh={zh}
        runId={rewind ? run.id : undefined}
        time={run.startedAt}
        sessionId={sessionId}
      />
    );
  }
  return (
    <div className="desk-assignment">
      <p title={task.title}>
        #{task.number} {task.title}
      </p>
      <div>
        <strong>{attempt.title || attempt.item_key}</strong>
        <span>
          {zh ? "尝试" : "Attempt"} #{attempt.attempt}
        </span>
        {attempt.current === false && <span>{zh ? "历史" : "History"}</span>}
        {attempt.checkout_id && (
          <code title={attempt.checkout_id}>
            <GitBranch size={13} />
            {attempt.checkout_id.slice(0, 11)}
          </code>
        )}
      </div>
      <details className="desk-work">
        <summary>
          <ChevronRight size={14} />
          {zh ? "派工原文与输入" : "Original assignment and inputs"}
        </summary>
        <pre>{run.prompt}</pre>
      </details>
    </div>
  );
}

export function AgentsStage({
  session,
  compact = false,
  parallel = false,
  peek = false,
  composerId,
  task,
}: {
  session: AgentSession;
  compact?: boolean;
  parallel?: boolean;
  peek?: boolean;
  composerId?: string;
  task?: BotTask;
}) {
  const sender = useRef<SendFileNotes>(null);
  const mainSender = useContext(NoteSender);
  const [drawer, showDrawer] = useState(false);
  const { locale, focusCanvasNode } = useWorkspaceStore();
  const zh = locale === "zh";
  const nodes = useCanvasStore((s) => s.detail?.nodes) ?? [];
  const bound = nodes.filter((n) => session.bound_node_ids.includes(n.id));
  const inboxById = useSessionInbox(session.id);
  const reconnect = useAgentThreadsStore(s => s.reconnect);
  const runs = useStageRuns(session.id)
  const latest = runs.at(-1);
  const latestAnswer = runs.filter(r => r.result?.final_answer || r.record?.final_answer || r.streamingText).at(-1);
  const delivery = useAgentThreadsStore(s => s.deliveryBySession[session.id]);
  const sessionId = peek ? composerId : session.archived ? undefined : session.id;
  const messages = runs.flatMap((run) => [
    ...(task?.attempts.some((a) => a.run_id === run.id && a.session_id === run.sessionId)
      ? []
      : [{ id: run.id, text: run.prompt }]),
    ...followUps(run),
  ]);
  const pending = Object.entries(inboxById);
  const activeRunId = useEntityEntry(useAgentThreadsStore, "activeRunBySession", session.id);
  const scroll = useRef<HTMLDivElement>(null);
  const followRef = useRef(true);
  const snap = delivery?.body.idempotency_key ?? activeRunId;
  const prevRunRef = useRef(snap);
  const [away, setAway] = useState(false);
  const jumpToLatest = () => {
    followRef.current = true;
    setAway(false);
    if (scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  };
  useLayoutEffect(() => {
    if (snap && snap !== prevRunRef.current) jumpToLatest();
    prevRunRef.current = snap;
  }, [snap]);
  useLayoutEffect(() => {
    const pane = scroll.current;
    const content = pane?.firstElementChild;
    if (!pane || !content) return;
    followRef.current = true;
    setAway(false);
    let lastBottom = -1;
    const distance = () => pane.scrollHeight - pane.clientHeight - pane.scrollTop;
    const onScroll = () => {
      if (!pane.clientHeight || pane.scrollTop === lastBottom) return;
      const dist = distance();
      followRef.current = dist < 60;
      if (followRef.current) setAway(false);
      else {
        lastBottom = -1;
        setAway(true);
      }
    };
    const fit = () => {
      if (!followRef.current || !pane.clientHeight) return;
      if (pane.scrollTop < lastBottom && distance() >= 60) {
        followRef.current = false;
        lastBottom = -1;
        setAway(true);
        return;
      }
      pane.scrollTop = pane.scrollHeight;
      lastBottom = pane.scrollTop;
    };
    fit();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(fit);
    observer.observe(pane);
    observer.observe(content);
    pane.addEventListener("scroll", onScroll);
    return () => {
      observer.disconnect();
      pane.removeEventListener("scroll", onScroll);
    };
  }, [session.id]);
  return (
    <NoteSender.Provider value={peek ? mainSender : sender}>
      <main className="mc-chat-pane flex min-w-0 flex-1 flex-col">
        {!compact && (
          <header className="flex min-h-12 items-center gap-2 border-b border-border-subtle px-5">
            <h1 className="truncate text-sm font-semibold">
              {session.title || (zh ? "新会话" : "New session")}
            </h1>
            <BoundNodes nodes={bound} />
            <IconButton
              className="ml-auto"
              aria-label={zh ? "上下文" : "Context"}
              aria-expanded={drawer}
              active={drawer}
              onClick={() => showDrawer(!drawer)}
            >
              <PanelRight size={16} />
            </IconButton>
          </header>
        )}
        <div className="mc-transcript relative flex flex-1 flex-col">
          <div data-thread={session.id} ref={scroll} className="min-h-0 flex-1 overflow-auto">
            <div className="chat-column space-y-6 py-5">
              {runs.map((r) => {
                const deltas = r.result?.coding_summary?.ride_along ?? r.result?.cost?.coding_summary?.ride_along ??
                  r.record?.cost?.coding_summary?.ride_along;
                const offer = r.result?.coding_summary?.bot_offer ?? r.result?.cost?.coding_summary?.bot_offer ??
                  r.record?.cost?.coding_summary?.bot_offer;
                const text = stripBotOffer(r.result?.final_answer || r.record?.final_answer || r.streamingText || "", offer);
                return (
                  <article key={r.id} data-run-status={r.status} className="space-y-3">
                    <RunPrompt run={r} task={task}
                      rewind={!peek && !activeRunId && r.status !== "running" && (!task || task.kind === "session")
                        && !r.record?.follow_up_of_attempt_id && !r.record?.artifacts?.coordination_attempt_id} zh={zh} sessionId={sessionId} />
                    {!!deltas?.length && <RideAlongBadge entries={deltas} zh={zh} />}
                    <MemoryReceiptRow rowId={r.id} hits={r.record?.memory_hits ?? r.memoryHits} zh={zh} />
                    {followUps(r).map((input) => (
                      <Message key={input.id} message={input} zh={zh} sessionId={sessionId} />
                    ))}
                    <TurnWorkingStatus runId={r.id} running={r.status === "running"} status={r.status} run={r} zh={zh} />
                    {text && (
                      <Message
                        message={{ id: r.id + ":answer", text }}
                        sessionId={sessionId}
                        latest={r === latestAnswer}
                        runId={!peek && r.status !== "running" ? r.id : undefined}
                        time={r.finishedAt ?? r.record?.finished_at ?? undefined}
                        zh={zh}
                      >
                        <MarkdownView streaming={r.status === "running"} content={text}
                          nodes={nodes} onFocusNode={(id) => focusCanvasNode(id, session.canvas_id)} />
                      </Message>
                    )}
                    {offer && <BotOfferCard offer={offer} canvasId={session.canvas_id} runId={r.id} zh={zh} />}
                    <MemoryUpdatedRow runId={r.id} canvasId={session.canvas_id} zh={zh}
                      updates={r.result?.coding_summary?.memory_updates ?? r.record?.cost?.coding_summary?.memory_updates} />
                    <InlineTurnDiff
                      runId={r.id}
                      zh={zh}
                      sessionId={sessionId}
                      taskId={task?.kind === "task" ? task.source_id : undefined}
                      worker={task?.attempts.find((a) => a.run_id === r.id)}
                      files={
                        (
                          r.result?.coding_summary ??
                          r.result?.cost?.coding_summary ??
                          r.record?.cost?.coding_summary
                        )?.changed_file_stats
                      }
                    />
                    {(r.error || !["running", "completed"].includes(r.status)) && (
                      <p role="status" className="text-xs text-ink-muted">
                        {r.error ||
                          (compact && zh
                            ? (
                                {
                                  running: "进行中",
                                  completed: "已完成",
                                  cancelled: "已取消",
                                  failed: "失败",
                                  interrupted: "已中断",
                                } as Record<string, string>
                              )[r.status] || r.status
                            : r.status)}
                      </p>
                    )}
                    {r.gap && (
                      <p className="text-xs text-warning-ink">
                        {zh ? "部分输出已超出回放范围" : "Some output is no longer available."}
                      </p>
                    )}
                    {r.disconnected && (
                      <Button onClick={() => void reconnect(r.id).catch(reportError)}>
                        {zh ? "重新连接" : "Reconnect"}
                      </Button>
                    )}
                  </article>
                );
              })}
              <PendingMessage sid={session.id} zh={zh} />
              {!latest && !delivery && (
                <p className="pt-16 text-center text-ink-muted">
                  {zh ? "输入第一条消息开始会话" : "Send a message to begin."}
                </p>
              )}
            </div>
          </div>
          <MessageRail messages={messages} viewport={scroll} zh={zh} onJump={() => { followRef.current = false; setAway(true); }} />
          <JumpToLatestButton visible={away} zh={zh} onClick={jumpToLatest} />
        </div>
        <div className="mc-chat-dock">
          {!peek && <DockedPromptCard items={pending} zh={zh} restoreFocus={!parallel} renderItem={(item) => <InboxPrompt item={item} />} />}
          {!peek && !session.archived && (
            <ThreadComposer session={session} compact={compact} parallel={parallel || !!task} />
          )}
        </div>
      </main>
      {drawer && <ThreadContextDrawer session={session} run={latest} nodes={bound} />}
    </NoteSender.Provider>
  );
}
