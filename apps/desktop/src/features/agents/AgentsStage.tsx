import { useStageRuns, useSessionInbox } from "../../stores/threadSelectors";
import { NoteSender, type SendFileNotes } from "../chat/diffNotes";
import { InlineTurnDiff } from "../chat/InlineTurnDiff";
import { Message, followUps } from "../chat/Message";
import { TurnStatusLine } from "../chat/TurnStatusLine";
import { MessageRail } from "../chat/MessageRail";
import { MemoryReceiptRow } from "../chat/MemoryReceiptRow";
import { CalmCard } from "../chat/CalmCard";
import { ChevronRight, GitBranch, PanelRight, Workflow } from "lucide-react";
import { useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import type {
  AgentInboxItem,
  AgentSession,
  BotTask,
  CompiledContextResponse,
  NodeModel,
} from "../../api/types";
import { Button, IconButton } from "../../components/ui";
import { inboxKey, useAgentThreadsStore, type ThreadRun } from "../../stores/useAgentThreadsStore";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { AgentProcessView } from "../inspector/AgentTraceList";
import { ApprovalReviewCard } from "../inspector/ApprovalReviewCard";
import { TaskQuestionnaire } from "../coordination/TaskQuestionnaire";
import { MarkdownView } from "../inspector/MarkdownView";
import { QuestionOptionCard } from "../inspector/QuestionOptionCard";
import { reportError } from "./dispatch";
import { ThreadComposer } from "./ThreadComposer";

function BoundNodes({ nodes }: { nodes: NodeModel[] }) {
  const focus = useWorkspaceStore((s) => s.focusCanvasNode);
  return nodes.map((n) => (
    <Button key={n.id} size="xs" className="max-w-52" onClick={() => focus(n.id, n.canvas_id)}>
      <Workflow size={13} />
      <span className="truncate">{n.title}</span>
    </Button>
  ));
}

function ThreadContextDrawer({
  session,
  run,
  nodes,
}: {
  session: AgentSession;
  run?: ThreadRun;
  nodes: NodeModel[];
}) {
  const { client, locale, openRepoDiff, repoStatus } = useWorkspaceStore();
  const zh = locale === "zh";
  const [preview, setPreview] = useState<CompiledContextResponse>();
  const summary =
    run?.result?.coding_summary ?? run?.result?.cost?.coding_summary ?? run?.record?.cost?.coding_summary;
  const budget = summary?.packet_budget;
  const candidate = summary?.candidate_drift;
  const edges = useCanvasStore((s) => s.detail?.edges);
  const caveats =
    edges?.filter(
      (e) => e.status === "active" && ["contradicts", "qualifies", "supersedes"].includes(e.relation),
    ) ?? [];
  const steps = run?.result?.traces ?? run?.record?.traces ?? run?.liveSteps ?? [];
  useEffect(() => {
    let live = true;
    void client
      ?.compileCanvasContext(session.canvas_id, {
        query: run?.prompt,
        focused_node_ids: session.bound_node_ids,
        token_budget: 2400,
      })
      .then((res) => {
        if (live) setPreview(res);
      })
      .catch((err) => {
        if (live) reportError(err);
      });
    return () => {
      live = false;
    };
  }, [client, session.id, run?.id]);
  return (
    <aside className="w-64 shrink-0 space-y-4 overflow-y-auto border-l border-border-subtle bg-surface-subtle p-4 text-xs text-ink-secondary xl:w-72">
      <h2 className="text-sm font-semibold text-ink-primary">{zh ? "上下文" : "Context"}</h2>
      <BoundNodes nodes={nodes} />
      {run && (
        <section className="space-y-1">
          <h3 className="font-medium">{zh ? "运行用量" : "Run usage"}</h3>
          {steps.map((s) => (
            <p key={s.step}>
              {zh ? "步骤" : "Step"} {s.step} · {s.compiled_tokens} tokens
            </p>
          ))}
          {budget && (
            <p>
              {zh ? "源码" : "Code"} {budget.code_ref_tokens} · {zh ? "红线" : "Caveats"}{" "}
              {budget.caveat_tokens}
            </p>
          )}
        </section>
      )}
      {summary && (
        <>
          {summary.checkout_id && (
            <section className="space-y-1">
              <h3 className="font-medium">{zh ? "候选变更" : "Candidate changes"}</h3>
              <button
                className="break-all text-left font-mono text-accent-link hover:underline"
                onClick={() => void openRepoDiff(undefined, false, summary.checkout_id ?? undefined)}
              >
                {summary.branch}
              </button>
              {candidate &&
                ("error" in candidate ? (
                  <p>{candidate.error}</p>
                ) : (
                  <p>
                    {zh ? "漂移引用" : "Stale references"} · {candidate.stale_items.length}
                    {" / "}
                    {zh ? "受影响节点" : "Affected nodes"} · {candidate.impact.affected_node_ids.length}
                  </p>
                ))}
            </section>
          )}
          <section className="space-y-1">
            <h3 className="font-medium">
              {zh ? "变更文件" : "Changed files"} · {summary.changed_files.length}
            </h3>
            {summary.changed_files.map((path) => (
              <button
                key={path}
                className="block w-full truncate text-left text-accent-link hover:underline"
                title={path}
                onClick={() =>
                  void openRepoDiff(
                    path,
                    !summary.checkout_id &&
                      repoStatus?.dirty_files.some((f) => f.path === path && f.status[1] === " "),
                    summary.checkout_id ?? undefined,
                  )
                }
              >
                {path}
              </button>
            ))}
          </section>
          <section>
            <h3 className="font-medium">
              {zh ? "注入红线" : "Injected caveats"} · {summary.injected_caveats.length}
            </h3>
            {summary.injected_caveats.map((c, i) => (
              <p key={i} className="mt-1 break-words">
                {c.summary || String(c.rationale || c.src_summary || c.ref || c.kind)}
              </p>
            ))}
          </section>
        </>
      )}
      {!summary && caveats.length > 0 && (
        <section className="space-y-1">
          <h3 className="font-medium">{zh ? "画布红线" : "Canvas caveats"}</h3>
          {caveats.map((e) => (
            <p key={e.id}>
              {e.relation} · {e.rationale}
            </p>
          ))}
        </section>
      )}
      {preview && (
        <section className="space-y-2">
          <h3 className="font-medium">
            {zh ? "当前画布编译预览" : "Current canvas preview"} · {preview.estimated_tokens} tokens
          </h3>
          {preview.report?.node_decisions.map((n) => (
            <div key={n.node_ref}>
              <span className="font-medium text-ink-primary">{n.title}</span> · {n.decision} · {n.tokens}
              <p className="text-ink-muted">{n.reason}</p>
            </div>
          ))}
          {preview.warnings.map((w) => (
            <p key={w} className="text-warning-ink">
              {w}
            </p>
          ))}
        </section>
      )}
    </aside>
  );
}

export function InboxPrompt({ item, inline = false }: { item: AgentInboxItem; inline?: boolean }) {
  const [expanded, setExpanded] = useState(false);
  const locale = useWorkspaceStore((s) => s.locale);
  const nodes = useCanvasStore((s) => s.detail?.nodes) ?? [];
  const { approve, answer, checkReply } = useAgentThreadsStore.getState();
  const key = inboxKey(item);
  const reply = useAgentThreadsStore((s) => s.replies[key]);
  if (item.kind === "decision") {
    return (
      <div data-inbox={item.interaction_id} tabIndex={-1}>
        <TaskQuestionnaire decision={item} zh={locale === "zh"} />
      </div>
    );
  }
  if (reply)
    return (
      <div data-inbox={item.run_id} role="status">
        {reply === "unknown" ? (
          <>
            {locale === "zh" ? "尚未确认答复是否送达" : "Delivery unconfirmed"}
            <button className="desk-link" onClick={() => void checkReply(key)}>
              {locale === "zh" ? "核实结果" : "Check outcome"}
            </button>
          </>
        ) : reply === "checking" ? (
          locale === "zh" ? (
            "正在核实答复…"
          ) : (
            "Checking reply…"
          )
        ) : locale === "zh" ? (
          "正在提交…"
        ) : (
          "Sending…"
        )}
      </div>
    );
  if (inline && !expanded && item.kind === "question" && item.questions.length === 1) {
    const q = item.questions[0];
    if (
      !q.multi_select &&
      q.options?.length &&
      q.options.length <= 4 &&
      q.options.every((o) => !o.description && o.label.length <= 32)
    ) {
      return (
        <div data-inbox={item.run_id}>
          <p>{q.question}</p>
          <div className="desk-choices">
            {q.options.map((o) => (
              <button
                key={o.label}
                onClick={() =>
                  void answer(item.run_id, {
                    question_id: item.question_id,
                    answers: [{ question: q.question, selected: [o.label] }],
                  }).catch(reportError)
                }
              >
                {o.label}
              </button>
            ))}
            <button onClick={() => setExpanded(true)}>{locale === "zh" ? "其他回答" : "Other answer"}</button>
          </div>
        </div>
      );
    }
  }
  return (
    <div data-inbox={item.run_id} tabIndex={-1}>
      {item.kind === "approval" ? (
        <ApprovalReviewCard
          page="agents"
          pending={item}
          nodes={nodes}
          locale={locale}
          onRespond={(approved, reason, all) =>
            approve(item.run_id, {
              approval_id: item.approval_id,
              approved,
              reason,
              approve_all_in_run: all,
            }).catch(reportError)
          }
        />
      ) : (
        <QuestionOptionCard
          pending={item}
          locale={locale}
          onSubmit={(answers, skipped) =>
            answer(item.run_id, { question_id: item.question_id, answers, skipped }).catch(reportError)
          }
        />
      )}
    </div>
  );
}

function RunPrompt({
  run,
  task,
  zh,
  sessionId,
}: {
  sessionId?: string;
  run: ThreadRun;
  task?: BotTask;
  zh: boolean;
}) {
  const attempt = task?.attempts.find((a) => a.session_id === run.sessionId && a.run_id === run.id);
  if (!task || !attempt) {
    return (
      <Message
        message={{ id: run.id, text: run.prompt }}
        zh={zh}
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
  const sessionId = peek ? composerId : session.archived ? undefined : session.id;
  const messages = runs.flatMap((run) => [
    ...(task?.attempts.some((a) => a.run_id === run.id && a.session_id === run.sessionId)
      ? []
      : [{ id: run.id, text: run.prompt }]),
    ...followUps(run),
  ]);
  const pending = Object.entries(inboxById);
  const scroll = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const pane = scroll.current;
    const content = pane?.firstElementChild;
    if (!pane || !content) return;
    let following = true;
    let lastBottom = -1;
    const distance = () => pane.scrollHeight - pane.clientHeight - pane.scrollTop;
    const onScroll = () => {
      // Hidden panes report zero geometry. A delayed scroll from a previous
      // auto-follow may also arrive after the next burst grew the log.
      if (!pane.clientHeight || pane.scrollTop === lastBottom) return;
      following = distance() < 60;
      if (!following) lastBottom = -1;
    };
    const fit = () => {
      if (!following || !pane.clientHeight) return;
      // Respect an upward scroll even before the browser delivers its event.
      if (pane.scrollTop < lastBottom && distance() >= 60) {
        following = false;
        lastBottom = -1;
        return;
      }
      pane.scrollTop = pane.scrollHeight;
      lastBottom = pane.scrollTop;
    };
    fit();
    if (typeof ResizeObserver === "undefined") return;
    // Observe rendered height, not every incoming token. Reopening a hidden
    // split pane also changes its size, even if the stream has stopped.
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
      <main className="flex min-w-0 flex-1 flex-col">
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
        <div className="relative flex min-h-0 flex-1 flex-col">
          <div data-thread={session.id} ref={scroll} className="min-h-0 flex-1 overflow-auto">
            <div className="chat-column space-y-6 py-5">
              {runs.map((r) => {
                const steps =
                  r.result?.traces ?? (r.liveSteps.length ? r.liveSteps : (r.record?.traces ?? []));
                const text = r.result?.final_answer || r.record?.final_answer || r.streamingText;
                return (
                  <article key={r.id} data-run-status={r.status} className="space-y-3">
                    <RunPrompt run={r} task={task} zh={zh} sessionId={sessionId} />
                    <MemoryReceiptRow rowId={r.id} hits={r.record?.memory_hits ?? r.memoryHits} zh={zh} />
                    {followUps(r).map((input) => (
                      <Message key={input.id} message={input} zh={zh} sessionId={sessionId} />
                    ))}
                    <TurnStatusLine runId={r.id} running={r.status === "running"} run={r} zh={zh}>
                      {r.streamingReasoning || steps.length > 0 ? (
                        <>
                          {r.streamingReasoning && (
                            <details className="mc-disclosure text-ink-muted">
                              <summary>{zh ? "推理过程" : "Reasoning"}</summary>
                              <p className="whitespace-pre-wrap">{r.streamingReasoning}</p>
                            </details>
                          )}
                          {!!steps.length && (
                            <AgentProcessView
                              steps={steps}
                              nodes={nodes}
                              locale={locale}
                              onFocusTool={(args) => {
                                if (typeof args.node_id === "string")
                                  focusCanvasNode(args.node_id, session.canvas_id);
                              }}
                            />
                          )}
                        </>
                      ) : null}
                    </TurnStatusLine>
                    {text && (
                      <Message
                        message={{ id: r.id + ":answer", text }}
                        sessionId={sessionId}
                        time={r.finishedAt ?? r.record?.finished_at ?? undefined}
                        zh={zh}
                      >
                        {compact && r.status === "running" ? (
                          <div className="whitespace-pre-wrap break-words text-ink-secondary">{text}</div>
                        ) : (
                          <MarkdownView
                            content={text}
                            nodes={nodes}
                            onFocusNode={(id) => focusCanvasNode(id, session.canvas_id)}
                          />
                        )}
                      </Message>
                    )}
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
              {!latest && (
                <p className="pt-16 text-center text-ink-muted">
                  {zh ? "输入第一条消息开始会话" : "Send a message to begin."}
                </p>
              )}
            </div>
          </div>
          <MessageRail messages={messages} viewport={scroll} zh={zh} />
        </div>
        {!peek && !!pending.length && (
          <div className="max-h-[46%] shrink-0 overflow-auto">
            {pending.map(([key, item]) => (
              <CalmCard key={key}>
                <InboxPrompt item={item} />
              </CalmCard>
            ))}
          </div>
        )}
        {!peek && !session.archived && (
          <ThreadComposer session={session} compact={compact} parallel={parallel || !!task} />
        )}
      </main>
      {drawer && <ThreadContextDrawer session={session} run={latest} nodes={bound} />}
    </NoteSender.Provider>
  );
}
