import { useState } from "react";
import { CheckCircle2, CircleHelp, XCircle } from "lucide-react";
import type { PendingDecisionItem } from "../../api/types";
import { decisionKey, useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { reportError } from "../agents/dispatch";

export function TaskQuestionnaire({
  decision,
  zh,
}: {
  decision: PendingDecisionItem;
  zh: boolean;
}) {
  const reply = useAgentThreadsStore(s => s.replies[decisionKey(decision)]);
  const t = (cn: string, en: string) => (zh ? cn : en);
  const [selected, setSelected] = useState<string>("");
  const [note, setNote] = useState("");
  const alreadyResolved = decision.status !== "pending" || reply === "resolved" || reply === "rejected" || reply === "closed";
  const busy = !!reply;

  async function submit(action: "resolve" | "reject") {
    if (alreadyResolved || busy || (action === "resolve" && !selected && !note.trim())) return;
    const resolution = action === "reject"
      ? { rejected: true, note: note.trim() || undefined }
      : { choice: selected || undefined, note: note.trim() || undefined };
    await useAgentThreadsStore.getState().decide(decision, {
      expected_version: decision.version, attempt_id: decision.attempt_id, resolution, resolved_by: "human", action,
    }).catch(reportError);
  }

  return (
    <div
      className="coord-questionnaire"
      data-decision={decision.interaction_id}
      data-decision-version={decision.version}
    >
      <div className="coord-q-head">
        <CircleHelp size={15} />
        <strong>{t("需要你的决策", "Decision required")}</strong>
        <span className="coord-badge">v{decision.version}</span>
        {decision.blocking_item_ids.length > 0 && (
          <span className="coord-muted">
            {t(`阻塞 ${decision.blocking_item_ids.length} 项`, `Blocking ${decision.blocking_item_ids.length}`)}
          </span>
        )}
      </div>
      <p className="coord-q-prompt">{decision.prompt}</p>
      {alreadyResolved ? (
        <div className="coord-q-resolved" role="status">
          {(decision.status === "rejected" || reply === "rejected") ? <XCircle size={14} /> : <CheckCircle2 size={14} />}
          <span>
            {reply === "closed" || decision.status === "expired" ? t("此请求已关闭", "Request closed") :
              (decision.status === "rejected" || reply === "rejected")
              ? t("已拒绝该请求", "Rejected")
              : t("已确认处理，不会重复提交", "Resolved (will not resubmit)")}
          </span>
        </div>
      ) : (
        <>
          {busy && <div role="status" className="coord-q-resolved">
            {reply === "unknown" ? <>
              {t("尚未确认答复是否送达", "Delivery unconfirmed")}
              <button className="desk-link" onClick={() => void useAgentThreadsStore.getState()
                .checkReply("decision:" + decision.interaction_id, decision)}>{t("核实结果", "Check outcome")}</button>
            </> : reply === "checking" ? t("正在核实答复…", "Checking reply…") : t("正在提交…", "Sending…")}
          </div>}
          {decision.options.length > 0 && (
            <div className="coord-q-options" role="radiogroup" aria-label={decision.prompt}>
              {decision.options.map((opt) => {
                const label = typeof opt === "string" ? opt : opt.label;
                const value = typeof opt === "string" ? opt : (opt.value ?? opt.label);
                const desc = typeof opt === "string" ? undefined : opt.description;
                return (
                  <button
                    key={value}
                    type="button"
                    role="radio"
                    aria-checked={selected === value}
                    className={"coord-q-option" + (selected === value ? " is-selected" : "")}
                    disabled={busy}
                    onClick={() => setSelected(value)}
                  >
                    <span>{label}</span>
                    {desc && <small>{desc}</small>}
                  </button>
                );
              })}
            </div>
          )}
          <div className="coord-q-actions">
            <input
              type="text"
              className="coord-input"
              aria-label={t("补充说明", "Additional note")}
              placeholder={t("可选：输入明确说明（普通聊天不会生效）", "Optional note (plain chat will not approve)")}
              value={note}
              disabled={busy}
              onChange={(e) => setNote(e.target.value)}
            />
            <button
              type="button"
              className="coord-btn coord-btn-primary"
              disabled={busy || (!selected && !note.trim())}
              onClick={() => void submit("resolve")}
            >
              {t("确认决策", "Submit decision")}
            </button>
            <button
              type="button"
              className="coord-btn"
              disabled={busy}
              onClick={() => void submit("reject")}
            >
              {t("拒绝", "Reject")}
            </button>
          </div>
        </>
      )}
    </div>
  );
}
