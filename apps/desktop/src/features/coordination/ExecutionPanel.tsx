import { formatErrorCode } from "./planValidation";
import {
  CheckCircle2, ChevronDown, Eye, FileText, GitBranch, GitMerge, Pause, Play, RotateCcw,
  MessageSquare, Sparkles, X, XCircle,
} from "lucide-react";
import { inboxKey } from "../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { reportError } from "../agents/dispatch";
import { Status, statusName } from "../bots/Status";
import { InboxPrompt } from "../agents/AgentsStage";
import { LiveProgress, TaskConversation } from "./TaskConversation";
import { CoordinatorFollowUp } from "./CoordinatorFollowUp";
import { type useTaskActions } from "./useTaskActions";

export function ExecutionPanel(model: NonNullable<ReturnType<typeof useTaskActions>>) {
  const {
    workspaceId, bot, zh, onOpenSession, t, client, inspectNumber, snapshot, cancelPrompt,
    setCancelPrompt, busy, draftAgent, inspectedAttemptId, setInspectedAttemptId, inspectedInputs,
    setInspectedInputs, inspectedEvidence, setInspectedEvidence, memoryCompare, lastMsgReceipt,
    refresh, handleGenerateMemoryCandidates, handleCompareNodeMemory, handleControl, handleItemAction,
    inspectAttempt, replyTo, manifest, pendingDecisions, activePlan, visibleSection, needsDecision,
    liveRequests, canRevise, focusAssignment,
  } = model;
  return (<>
        {snapshot && activePlan && visibleSection === "execution" && (
          <div className="coord-execution">
            <p className="desk-user">{snapshot.drafts.find(d => d.revision === activePlan.draft_revision)?.goal ?? snapshot.task.goal}</p>
            <div className="coord-card-head">
              <strong>{bot.name}</strong>
              <div className="coord-row-actions">
                {snapshot.items.some((i) => i.status === "verified") && (
                  <button
                    type="button"
                    className="coord-btn"
                    disabled={!!busy}
                    onClick={() => void handleGenerateMemoryCandidates()}
                  >
                    <Sparkles size={14} /> {t("生成记忆候选", "Generate memory candidates")}
                  </button>
                )}
                {snapshot.task.status === "running" && (
                  <button type="button" className="coord-btn" disabled={!!busy} onClick={() => void handleControl("pause")}>
                    <Pause size={14} /> {t("暂停新派工", "Pause dispatch")}
                  </button>
                )}
                {snapshot.task.status === "paused" && (
                  <button type="button" className="coord-btn" disabled={!!busy} onClick={() => void handleControl("resume")}>
                    <Play size={14} /> {t("恢复派工", "Resume")}
                  </button>
                )}
                {!["completed", "cancelled"].includes(snapshot.task.status) && (
                  cancelPrompt ? <>
                    <button type="button" className="coord-btn" onClick={() => setCancelPrompt(false)}>
                      {t("保留任务", "Keep task")}
                    </button>
                    <button type="button" className="coord-btn" disabled={!!busy} onClick={() => {
                      setCancelPrompt(false);
                      void handleControl("cancel");
                    }}>{t("确认停止并取消", "Stop and cancel")}</button>
                  </> : <button type="button" className="coord-btn" disabled={!!busy} onClick={() => setCancelPrompt(true)}>
                    <XCircle size={14} /> {t("取消任务", "Cancel task")}
                  </button>
                )}
              </div>
            </div>

            {snapshot.briefing && client && <CoordinatorFollowUp
              key={JSON.stringify([workspaceId, snapshot.task.id])}
              brief={snapshot.briefing} taskId={snapshot.task.id} zh={zh} defaultAgent={draftAgent}
              onRefresh={() => refresh(snapshot.task.id)}
              onLocate={key => {
                const attempt = snapshot.items.find(i => i.item_key === key)?.attempt_id;
                if (!attempt) return;
                const requestId = snapshot.briefing?.interactions[attempt];
                const request = requestId && snapshot.inbox.find(i => i.interaction_id === requestId);
                const interaction = request && request.kind !== "decision" ? inboxKey(request) : requestId;
                if (!interaction || !focusAssignment(attempt, interaction)) focusAssignment(attempt);
              }} />}

            <TaskConversation key={snapshot.task.id} snapshot={snapshot} zh={zh} receipt={lastMsgReceipt}
              open={onOpenSession} renderItem={item => {
                const itemAttempts = snapshot.attempts.filter((a) => a.item_id === item.id);
                const latestAttempt = itemAttempts.find((a) => a.id === item.attempt_id);
                const handoff = latestAttempt?.handoff;
                const checkoutId = handoff?.merged_checkout_id ?? latestAttempt?.checkout_id;
                const candidate = latestAttempt?.candidate_checkout_id;
                const needsMerge = item.execution_location === "worktree" && item.permission_mode !== "read-only" &&
                  !handoff?.merged_sha;
                const dependencies = snapshot.items.filter((i) => item.depends_on_item_ids.includes(i.id));
                const reasons = (snapshot.blocking_reasons[item.id] ?? []).filter(r => r !== item.status);
                const prompts = liveRequests.filter(([,entry]) => entry.run_id === item.run_id);
                const attention = needsDecision(item.attempt_id) ? "decision" :
                  prompts.some(([,entry]) => entry.kind === "question") ? "question" : prompts[0]?.[1].kind ?? item.status;
                const blocked = needsMerge || !!item.stale || !!prompts.length || pendingDecisions.some(dec =>
                  dec.attempt_id === item.attempt_id || dec.blocking_item_ids.includes(item.id));
                const openChanges = (id: string) => void useWorkspaceStore.getState().openRepoDiff(undefined, false, id).catch(reportError);
                return (
                  <article key={item.attempt_id} className="coord-trace-item" data-plan-item={item.item_key}
                    data-attempt={item.attempt_id} tabIndex={-1}>
                    <div className="coord-trace-head">
                      <Status status={attention} zh={zh} />
                      <strong>
                        {item.item_key} · {item.title}
                      </strong>
                      <span className="coord-badge">
                        {t(`尝试 #${item.attempt}`, `Attempt #${item.attempt}`)} · {statusName(attention, zh)}
                      </span>
                    </div>
                    <div className="coord-assignment">
                      <span>{item.executor === "builtin" ? item.model || item.provider : item.executor}</span>
                      {dependencies.length > 0 && <span>{t("依赖", "After")} {dependencies.map(i => i.title || i.item_key).join("、")}</span>}
                      {!!handoff?.changed_files?.length && <span>{t(`${handoff.changed_files.length} 个文件`, `${handoff.changed_files.length} files`)}</span>}
                      {handoff?.merged_sha && <span><GitMerge size={13} /> {t("已合入", "Merged")} <code>{handoff.merged_sha.slice(0, 8)}</code></span>}
                      {needsMerge && <span>{t("尚未合入", "Not merged")}</span>}
                    </div>
                    {reasons.length > 0 && (
                      <p className="coord-muted">{reasons.map(code => formatErrorCode({code}, zh)).join(" · ")}</p>
                    )}
                    {!prompts.length && <LiveProgress item={item} zh={zh} />}
                    {handoff?.summary && (handoff.summary.length > 280 ?
                      <details className="coord-summary"><summary>{handoff.summary.slice(0, 140)}…</summary>
                        <p>{handoff.summary}</p></details> : <p className="coord-result">{handoff.summary}</p>)}
                    {!!handoff?.changed_files?.length && <div className="coord-files">
                      {handoff.changed_files.map(path => <code key={path}>{path}</code>)}
                    </div>}
                    {handoff?.candidate_test_summary && <p className="coord-muted">{t("复测", "Retested")} · {handoff.candidate_test_summary}</p>}
                    {prompts.map(([id, entry]) => (
                      <section className="desk-question" key={id} tabIndex={-1} data-interaction={id}>
                        <InboxPrompt item={entry} inline />
                      </section>
                    ))}
                    <div className="coord-trace-actions">
                        {checkoutId && (
                          <button type="button" className={needsMerge && !candidate && item.status === "awaiting_verification" ? "coord-btn coord-btn-primary" : "coord-btn"} onClick={() => openChanges(checkoutId)}>
                            <GitBranch size={13} /> {t("差异与合入", "Diff & merge")}
                          </button>
                        )}
                        {candidate && <button type="button" className="coord-btn coord-btn-primary" onClick={() => openChanges(candidate)}>
                          {t("打开重放候选", "Review candidate")}
                        </button>}
                        {item.session_id && (
                          <button type="button" className="coord-btn" onClick={() => onOpenSession(item.session_id!)}>
                            {t("打开会话", "Open chat")}
                          </button>
                        )}
                        {latestAttempt && (
                          <button
                            type="button"
                            className="coord-btn"
                            onClick={() => void inspectAttempt(latestAttempt)}
                          >
                            <Eye size={13} /> {t("证据与输入", "Evidence & Inputs")}
                          </button>
                        )}
                        {item.status === "awaiting_verification" && (
                          <button
                            type="button"
                            className={blocked ? "coord-btn" : "coord-btn coord-btn-primary"}
                            disabled={!!busy || blocked}
                            onClick={() =>
                              void handleItemAction(item.id, "verify", item.attempt, item.attempt_id)
                            }
                          >
                            <CheckCircle2 size={13} /> {t("验收通过", "Verify")}
                          </button>
                        )}
                        {["running", "awaiting_verification"].includes(item.status) && !snapshot.task.cancel_requested &&
                          <button type="button" className="coord-btn" onClick={() => replyTo(item.attempt_id)}>
                            <MessageSquare size={13} />{t("反馈", "Feedback")}
                          </button>}
                        {canRevise && !snapshot.task.cancel_requested && ["failed", "interrupted", "cancelled", "awaiting_verification", "uncertain"].includes(
                          item.status,
                        ) && (
                          <button
                            type="button"
                            className="coord-btn"
                            disabled={!!busy}
                            onClick={() =>
                              void handleItemAction(item.id, "retry", item.attempt, item.attempt_id)
                            }
                          >
                            <RotateCcw size={13} /> {t("定点重试", "Retry")}
                          </button>
                        )}
                    </div>
                    {needsMerge && item.status === "awaiting_verification" && (
                      <p className="coord-muted">{t("合入并验收后，依赖此项的任务才能启动。", "Dependent tasks need both a merge and verification.")}</p>
                    )}
                    {latestAttempt?.error && <p className="coord-alert-err">{latestAttempt.error}</p>}
                    {itemAttempts.length > 1 && (
                      <details className="coord-history">
                        <summary>
                          <ChevronDown size={13} />{" "}
                          {t(`历史尝试 (${itemAttempts.length})`, `Attempt history (${itemAttempts.length})`)}
                        </summary>
                        {itemAttempts.map((a) => (
                          <div key={a.id} className="coord-attempt-row">
                            <span>
                              #{a.attempt} · {a.status} {a.error ? `(${a.error})` : ""}
                            </span>
                            <button type="button" className="desk-link" onClick={() => void inspectAttempt(a)}>
                              {t("查看记录", "Inspect")}
                            </button>
                          </div>
                        ))}
                      </details>
                    )}
                  </article>
                );
              }} />

            {/* Inspected Attempt Evidence & Delivered Inputs */}
            {inspectedAttemptId && (
              <div tabIndex={-1} className="coord-inspector" data-testid="attempt-evidence-inspector">
                <div className="coord-card-head">
                  <strong>
                    <FileText size={14} /> {t("交接证据与实际输入", "Handoff Evidence & Delivered Inputs")}
                  </strong>
                  <button
                    type="button"
                    className="desk-icon"
                    aria-label={t("关闭详情", "Close inspector")}
                    onClick={() => {
                      inspectNumber.current++;
                      setInspectedAttemptId(null);
                      setInspectedInputs(null);
                      setInspectedEvidence(null);
                    }}
                  >
                    <X />
                  </button>
                </div>
                {inspectedEvidence && (
                  <div className="coord-evidence-block">
                    <p>
                      <strong>{t("产出摘要", "Summary")}</strong>{" "}
                      {String(inspectedEvidence.summary || t("（无摘要）", "(none)"))}
                    </p>
                    <p>
                      <strong>{t("执行时版本", "Runner version")}</strong>{" "}
                      <code>{String(inspectedEvidence.version || inspectedEvidence.tested_sha || "-")}</code>
                    </p>
                    {!!inspectedEvidence.merged_sha && <p>{t("合入版本", "Merged commit")} · <code>{String(inspectedEvidence.merged_sha)}</code></p>}
                    {!!inspectedEvidence.candidate_tested_sha && <p>{t("复测版本", "Retested commit")} · <code>{String(inspectedEvidence.candidate_tested_sha)}</code> {String(inspectedEvidence.candidate_test_summary ?? "")}</p>}
                    {Array.isArray(inspectedEvidence.unexpected_source_changes) &&
                      inspectedEvidence.unexpected_source_changes.length > 0 && (
                        <p className="coord-alert-err">
                          {t("检测到意外源码改动，已阻止验收：", "Unexpected source changes blocking verification: ")}{" "}
                          {inspectedEvidence.unexpected_source_changes.join(", ")}
                        </p>
                      )}
                  </div>
                )}
                {inspectedInputs && (
                  <div className="coord-evidence-block" data-testid="delivered-inputs-panel">
                    <strong>{t("实际收到的上游交接包", "Delivered upstream handoff packets")}</strong>
                    {Array.isArray(inspectedInputs.upstream) && inspectedInputs.upstream.length > 0 ? (
                      <ul>
                        {(inspectedInputs.upstream as Array<Record<string, unknown>>).map((u) => (
                          <li key={String(u.upstream_attempt_id)}>
                            <strong>{String(u.item_key)}</strong> ({String(u.upstream_attempt_id).slice(0, 12)}) —{" "}
                            {String(u.summary ?? "")}
                            {!!u.merged_sha && <p>{t("已合入", "Merged")} · <code>{String(u.merged_sha).slice(0, 8)}</code></p>}
                            {!!u.candidate_test_summary && <p>{t("复测", "Retested")} · {String(u.candidate_test_summary)}</p>}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="coord-muted">{t("无上游依赖输入", "No upstream handoff inputs")}</p>
                    )}
                    {!!manifest?.selected_refs?.length && (
                      <div className="mt-2">
                        <strong>{t("运行时记忆输入", "Runtime memory inputs")}</strong>
                        <ul>{manifest.selected_refs.map(mn => (
                          <li key={mn.node_id}>
                            {mn.title} · r{mn.working_rev}
                            <button type="button" className="desk-link"
                              onClick={() => void handleCompareNodeMemory(mn.node_id, inspectedAttemptId)}>
                              {t("对比当前状态", "Compare with current")}
                            </button>
                          </li>
                        ))}</ul>
                      </div>
                    )}
                    {manifest?.omitted_refs?.map(ref => <p key={ref.node_id} className="coord-muted">
                      {t("未发送", "Omitted")} · {ref.title} · {ref.reason === "token_budget_exceeded"
                        ? t("超出上下文预算", "Over token budget") : ref.reason}
                    </p>)}
                    {memoryCompare && (
                      <div className="coord-evidence-block" data-testid="runtime-memory-compare">
                        <strong>
                          {t("记忆版本对照（只读）", "Memory version compare (read-only)")}: {memoryCompare.node_id}
                        </strong>
                        <p className="coord-muted">
                          {memoryCompare.changed
                            ? t("当前版本相较运行时已变化", "Changed since runtime")
                            : t("与当前版本一致", "Matches current")}
                        </p>
                        <div className="coord-review-version">
                          <strong>{t("执行时", "At execution")} · {String(memoryCompare.historical?.title ?? "")}</strong>
                          <p>{String(memoryCompare.historical?.content ?? "—")}</p>
                          <strong>{t("当前", "Now")} · {String(memoryCompare.current?.title ?? "")}</strong>
                          <p>{String(memoryCompare.current?.content ?? t("已删除", "Deleted"))}</p>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

          </div>
        )}
  </>);
}
