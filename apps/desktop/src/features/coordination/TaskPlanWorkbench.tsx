import { AlertTriangle, CheckCircle2, ChevronRight, Columns2, RefreshCw, X } from "lucide-react";
import { Status, statusName } from "../bots/Status";
import { ProjectMemoryPanel } from "../memory/ProjectMemoryPanel";
import { FeedbackComposer } from "./TaskConversation";
import { TaskQuestionnaire } from "./TaskQuestionnaire";
import "./coordination.css";
import { useTaskEditor } from "./useTaskEditor";
import { useTaskActions } from "./useTaskActions";
import { GoalEditor } from "./GoalEditor";
import { DraftEditor } from "./DraftEditor";
import { ExecutionPanel } from "./ExecutionPanel";

export function TaskPlanWorkbench(props: Parameters<typeof useTaskEditor>[0]) {
  const model = useTaskActions(useTaskEditor(props));
  const {
    canvasId, bot, taskId, zh, onClose, onWatchPair, t, section, setSection, memoryRefresh, body,
    snapshot, setShowGoal, loading, busy, goal, editingActive, draftChanged, setEditing,
    msgTargetAttempt, setMsgTargetAttempt, composer, setLastMsgReceipt, hydrateFromSnapshot, refresh,
    receipt, handleGenerateMemoryCandidates, pendingDecisions, draft, activePlan, visibleSection,
    verified, reviewCount, taskStatus, simpleGoal, watchableSessions,
  } = model;
  return (
    <section className="coord-workbench" aria-label={t("目标分工工作台", "Goal & Plan Workbench")}>
      <header className="coord-head">
        <div>
          <h3>
            {snapshot
              ? `#${snapshot.task.task_number} ${snapshot.task.title}`
              : t("新建协作目标", "New collaboration goal")}
          </h3>
          {snapshot && (
            <div className="coord-meta-row">
              <Status status={taskStatus} zh={zh} />
              <span>{statusName(taskStatus, zh)}</span>
              {activePlan ? (
                <>
                  <span>· {t(`已验收 ${verified}/${snapshot.items.length}`, `${verified}/${snapshot.items.length} verified`)}</span>
                  {!!reviewCount && <span>· {t(`${reviewCount} 项待验收`, `${reviewCount} to review`)}</span>}
                </>
              ) : (
                <>
                  <span>· {t(`草案 v${snapshot.draft.revision}`, `Draft v${snapshot.draft.revision}`)}</span>
                  {snapshot.draft.status === "cancelled" && <span>{t("已取消草案", "Draft cancelled")}</span>}
                  {snapshot.draft.status === "rejected" && <span>{t("已退回草案", "Draft rejected")}</span>}
                </>
              )}
              {snapshot.draft.base_sha && <span>· {t("基线", "Base")} {snapshot.draft.base_sha.slice(0, 7)}</span>}
              {!!snapshot.draft.dirty_repo && (
                <span className="coord-warn-pill">
                  <AlertTriangle size={12} /> {t("工作目录有未提交改动", "Dirty working tree")}
                </span>
              )}
            </div>
          )}
        </div>
        <div className="coord-head-actions">
          {snapshot && watchableSessions.length >= 2 && onWatchPair && (
            <button
              type="button"
              className="coord-btn"
              onClick={() => onWatchPair([watchableSessions[0], watchableSessions[1]])}
            >
              <Columns2 size={14} /> {t("并排查看", "View side by side")}
            </button>
          )}
          {snapshot && (
            <button
              type="button"
              className="coord-btn"
              disabled={loading}
              onClick={() => void refresh(snapshot.task.id, false)}
            >
              <RefreshCw size={14} /> {t("刷新", "Refresh")}
            </button>
          )}
          <button type="button" className="desk-icon" aria-label={t("关闭", "Close")} onClick={onClose}>
            <X />
          </button>
        </div>
      </header>

      {activePlan && (
        <nav className="coord-nav" aria-label={t("任务视图", "Task views")}>
          <button aria-pressed={section === "execution"} onClick={() => setSection("execution")}>
            {t("执行与验收", "Execution")}
          </button>
          <button aria-pressed={section === "draft"} onClick={() => setSection("draft")}>
            {t("分工与依赖", "Plan")} {editingActive || draft?.status === "draft" ? "·" : ""}
          </button>
          <button aria-pressed={section === "memory"} onClick={() => setSection("memory")}>
            {t("任务记忆", "Memory")}
          </button>
        </nav>
      )}
      {receipt.phase !== "idle" && <div className="coord-receipt" role="status">
        {receipt.phase === "recovered" ? <CheckCircle2 size={15} /> : <RefreshCw size={14} />}
        <span>{receipt.phase === "sending" ? t("正在提交分工…", "Sending plan…") :
          receipt.phase === "checking" ? t("正在核实原派工记录…", "Checking the original dispatch…") :
          receipt.phase === "unknown" ? t("还无法确认派工结果。已暂停重复提交。", "Dispatch unconfirmed. Another submission is blocked.") :
          receipt.phase === "missing" ? t("未查到派工记录。请核对当前草案后再确认。", "No receipt found. Review the draft before confirming again.") :
          t("已找回原派工记录，没有重复启动。", "Original dispatch found. No workers restarted.")}</span>
        {receipt.phase === "unknown" && <button className="coord-btn" onClick={() => void receipt.check()}>
          {t("核实结果", "Check outcome")}</button>}
      </div>}
      <div className="coord-body" ref={body}>
        {taskId && !snapshot && (
          <p role="status">{loading ? t("正在读取任务…", "Loading task…") : t("任务不可用", "Task unavailable")}</p>
        )}
        {visibleSection === "draft" && draftChanged && snapshot && (
          <div className="coord-alert-warn" role="alert">
            <AlertTriangle size={14} />
            <span>{t("草案已在别处更新。已保留本地编辑，请先复制需要的内容。", "Draft changed elsewhere. Copy any local edits you want to keep.")}</span>
            <button type="button" className="coord-btn" onClick={() => {
              setEditing(false);
              hydrateFromSnapshot(snapshot, true);
            }}>{t("放弃本地编辑并载入最新草案", "Discard edits and load latest draft")}</button>
          </div>
        )}
        {visibleSection === "draft" && simpleGoal && (
          <div className="coord-card">
            <p className="desk-user">{goal}</p>
            <div className="coord-card-head">
              <strong>{bot.name}</strong>
              <button className="desk-link" onClick={() => setShowGoal(true)}>
                {t("查看目标与起草设置", "Goal and draft settings")}<ChevronRight size={13} />
              </button>
            </div>
            <span className="coord-muted">
              {t("确认后才会启动执行器或创建工作树", "Workers and worktrees start only after confirmation")}
            </span>
          </div>
        )}
      <GoalEditor {...model} />

        {/* Pending Decisions (Questionnaire - Task 3.7) */}
        {snapshot && visibleSection !== "memory" && pendingDecisions.length > 0 && (
          <div className="coord-card">
            <div className="coord-card-head">
              <strong>{t("待处理决策", "Pending Decisions")}</strong>
              <span className="coord-badge">{pendingDecisions.length}</span>
            </div>
            {pendingDecisions.map((dec) => (
              <div key={dec.interaction_id} tabIndex={-1} data-interaction={dec.interaction_id}>
              <TaskQuestionnaire
                decision={dec}
                zh={zh}
              />
              </div>
            ))}
          </div>
        )}

        {/* Step 2: Editable Plan & Trace Table (Task 3.3) */}
      <DraftEditor {...model} />

        {/* Step 3: Live Execution Trace, Verification, Retry & Handoff Evidence (3.5, 3.8) */}
        {snapshot && activePlan && visibleSection === "memory" && (
          <ProjectMemoryPanel key={memoryRefresh} canvasId={canvasId} taskId={snapshot.task.id} zh={zh}
            onGenerate={verified && !busy ? () => void handleGenerateMemoryCandidates() : undefined} />
        )}
      <ExecutionPanel {...model} />
      </div>
      {snapshot && activePlan && visibleSection === "execution" &&
        <div ref={composer} className="coord-composer-host">
          <FeedbackComposer snapshot={snapshot} zh={zh} targetId={msgTargetAttempt} select={setMsgTargetAttempt}
            sent={event => {
              setLastMsgReceipt(event);
              void refresh(snapshot.task.id);
              requestAnimationFrame(() => {
                const pane = body.current;
                if (pane) pane.scrollTop = pane.scrollHeight;
              });
            }} />
        </div>}
    </section>
  );
}
