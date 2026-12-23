import { DockCollapsed } from "../chat/useDockGuard";
import { useDigitChoice } from "../inspector/useQuestionKeys";
import { useContext, useRef, useState } from "react";
import type { AgentInboxItem } from "../../api/types";
import { inboxKey, useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { ApprovalReviewCard } from "../inspector/ApprovalReviewCard";
import { TaskQuestionnaire } from "../coordination/TaskQuestionnaire";
import { QuestionOptionCard } from "../inspector/QuestionOptionCard";
import { reportError } from "./dispatch";

export function InboxPrompt({ item, inline = false }: { item: AgentInboxItem; inline?: boolean }) {
  const [expanded, setExpanded] = useState(false);
  const locale = useWorkspaceStore((s) => s.locale);
  const nodes = useCanvasStore((s) => s.detail?.nodes) ?? [];
  const { approve, answer, checkReply } = useAgentThreadsStore.getState();
  const key = inboxKey(item);
  const reply = useAgentThreadsStore((s) => s.replies[key]);
  const quick = useRef<HTMLDivElement>(null);
  useDigitChoice(quick, useContext(DockCollapsed) === false && inline && !expanded,
    item.kind === "question" ? item.questions[0] : undefined, label => {
      if (item.kind !== "question") return;
      void answer(item.run_id, {
        question_id: item.question_id,
        answers: [{ question: item.questions[0].question, selected: [label] }],
      }).catch(reportError);
    });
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
          <div ref={quick} className="desk-choices">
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
            <button onClick={() => setExpanded(true)}>{locale === "zh" ? "其他回答 / 附带截图或文件" : "Other answer / Attach image or file"}</button>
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
          key={item.question_id} sessionId={item.session_id}
          canvasId={item.canvas_id}
          pending={item}
          locale={locale}
          onSubmit={(answers, skipped, attachments) =>
            answer(item.run_id, { question_id: item.question_id, answers, skipped, attachments }).catch(reportError)
          }
        />
      )}
    </div>
  );
}
