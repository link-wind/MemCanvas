import { suggestion } from "./suggestion";
import { useEffect, useRef, useState } from "react";
import { ArrowDownRight, ChevronDown } from "lucide-react";
import { ApiError } from "../../api/client";
import type {
  AccountAgent, CoordinatorBrief, FollowUpItem, ReviewPreview,
} from "../../api/types";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { statusName } from "../bots/Status";

const agents = { codex: "Codex", claude: "Claude Code" };

function reviewIssue(error: unknown, zh: boolean) {
  const t = (cn: string, en: string) => zh ? cn : en;
  if (error instanceof ApiError) {
    if (error.details?.reason === "Review already running") return t("已有相同复盘在进行，请稍候。", "This review is already running.");
    if (error.status === 409) return t("进度或工具已变化，请重新预览。", "Progress or agent changed. Preview again.");
    if (error.status === 413) return t("资料超出复盘上限，本地进展仍可查看。", "This brief is too large for a review.");
    if (error.status === 502) return t("返回的建议与分工不符，未记录本次复盘。", "Invalid review. No advice was recorded.");
    if (error.status === 503) return t("无法调用 Agent，请检查本机工具路径和登录状态。", "Check the agent path and sign-in.");
    if (error.status === 504) return t("复盘超时，已保留本地进展。", "Review timed out. Local progress is still available.");
  }
  return t("无法确认复盘结果，请刷新任务查看记录。", "Unable to confirm the result. Refresh the task to check its history.");
}

type Props = {
  taskId: string;
  brief: CoordinatorBrief;
  defaultAgent: AccountAgent;
  zh: boolean;
  onLocate: (key: string) => void;
  onRefresh: () => Promise<void>;
};

function ReviewControls({ taskId, brief, zh, defaultAgent, onRefresh }: Props) {
  const client = useWorkspaceStore(s => s.client);
  const t = (cn: string, en: string) => zh ? cn : en;
  const [agent, selectAgent] = useState(defaultAgent);
  const [preview, setPreview] = useState<ReviewPreview>();
  const [busy, setBusy] = useState<"preview" | "review">();
  const [error, setError] = useState("");
  const request = useRef(0);
  const language = zh ? "zh" : "en";
  const prior = brief.reviews.some(r => r.payload.coding_agent === agent && r.payload.language === language);
  const ready = preview?.version === brief.version && preview.task_id === taskId &&
    preview.language === language && preview.model_processing_scope.provider === agent;
  const disclosure = useRef<HTMLDetailsElement>(null);

  useEffect(() => {
    setPreview(undefined);
    setBusy(undefined);
    setError("");
    return () => { request.current++; };
  }, [client, taskId]);

  async function run(confirm: boolean) {
    if (!client || busy || prior || (confirm && !ready)) return;
    const seq = ++request.current;
    const current = () => seq === request.current && client === useWorkspaceStore.getState().client;
    setBusy(confirm ? "review" : "preview");
    setError("");
    const body = { coding_agent: agent, language, version: brief.version } as const;
    try {
      if (!confirm) {
        const data = await client.previewReview(taskId, body);
        if (current()) setPreview(data);
      } else if (preview) {
        await client.reviewTask(taskId, { ...body, context_digest: preview.context_digest });
        if (!current()) return;
        setPreview(undefined);
        await onRefresh();
        if (current() && disclosure.current) {
          const el = disclosure.current;
          if (el.contains(document.activeElement)) el.querySelector("summary")?.focus();
          el.open = false;
        }
      }
    } catch (e) {
      if (!current()) return;
      setError(reviewIssue(e, zh));
      setPreview(undefined);
      void onRefresh();
    } finally {
      if (current()) setBusy(undefined);
    }
  }

  return <details className="coord-review-controls" ref={disclosure}>
    <summary><ChevronDown size={13} aria-hidden />{t("Agent 复盘", "Agent review")}</summary>
    <div className="coord-row-actions">
      <select className="coord-select" aria-label={t("复盘工具", "Review agent")} value={agent} disabled={!!busy}
        onChange={e => { selectAgent(e.target.value as AccountAgent); setPreview(undefined); setError(""); }}>
        <option value="codex">Codex</option><option value="claude">Claude Code</option>
      </select>
      {prior ? <span>{t("当前进度已有复盘。", "This progress has been reviewed.")}</span> :
        !ready && <button className="coord-btn" type="button" disabled={!!busy} onClick={() => void run(false)}>
          {busy === "preview" ? t("正在准备…", "Preparing…") : t("预览复盘资料", "Preview review data")}
        </button>}
    </div>
    {preview && !ready && <p role="status">{t("任务已变化，请重新预览。", "Progress changed. Preview again.")}</p>}
    {ready && !prior && <>
      <div className="coord-send-data" tabIndex={0} aria-label={t("将发送的任务资料", "Task data to send")} role="group">
        <p>{preview.context_summary.goal}</p>
        {preview.context_summary.items.map(i => <div key={i.key}>
          <strong>{i.title || i.key}</strong> · #{i.attempt} · {statusName(i.status, zh)}
          {i.criteria.length > 0 && <p>{t("验收条件", "Criteria")} · {i.criteria.join(zh ? "、" : ", ")}</p>}
          {(i.failure || i.summary) && <p>{i.failure || i.summary}</p>}
          {i.retest && <p>{t("复测", "Retest")} · {i.retest}</p>}
        </div>)}
      </div>
      <details>
        <summary><ChevronDown size={13} aria-hidden />{t("完整发送资料与工具路径", "Full payload and agent path")}</summary>
        <code>{preview.model_processing_scope.endpoint}</code>
        <pre tabIndex={0}>{JSON.stringify(preview.context_summary, null, 2)}</pre>
      </details>
      <p className="coord-review-notice">{t("默认模型会收到目标、分工、依赖和交付摘录，可能使用外部服务与模型额度。复盘保存在任务记录里。",
        "The default model receives the goal, assignments, dependencies and excerpts. External services and quota may be used. Advice is saved in task history.")}</p>
      <button type="button" className="coord-btn coord-btn-primary" disabled={!!busy} onClick={() => void run(true)}>
        {busy === "review" ? t("正在复盘…", "Reviewing…") : t("确认用 " + agents[agent] + " 复盘", "Review with " + agents[agent])}
      </button>
    </>}
    {error && <p role="alert">{error}</p>}
  </details>;
}

export function CoordinatorFollowUp(props: Props) {
  const { brief, zh, onLocate } = props;
  const t = (cn: string, en: string) => zh ? cn : en;
  const { items, status, stopping } = brief.data;
  const first = items[0];
  if (!first) return null;
  const names = new Map(items.map(i => [i.key, i.title || i.key]));
  const list = (ids: string[]) => ids.slice(0, 3).map(id => zh ? "「" + names.get(id) + "」" : names.get(id)).join(zh ? "、" : ", ") +
    (ids.length > 3 ? t(" 等 " + ids.length + " 项", " and " + (ids.length - 3) + " more") : "");
  const closed = status === "cancelled" || stopping || status === "completed";
  const waiting = items.find(i => i.waiting_for.includes(first.key));
  const verified = items.filter(i => i.status === "verified").length;
  const waitingText = (i: FollowUpItem) => t("等待" + list(i.waiting_for) + "通过验收。", "Waiting on verification of " + list(i.waiting_for) + ".");
  const jump = (key: string) => <button type="button" className="coord-jump" onClick={() => onLocate(key)}
    aria-label={t("定位", "Locate ") + names.get(key)}>
    {names.get(key)}<ArrowDownRight size={13} aria-hidden />
  </button>;

  return <section className="coord-follow" aria-label={t("协调跟进", "Coordinator updates")}>
    <div role="status" aria-atomic="true">
      {closed ? <p>{status === "completed" ? t(items.length + " 项分工均已验收。", "All " + items.length + " assignments verified.") :
        status === "cancelled" ? t("任务已取消。", "Task cancelled.") : t("正在停止执行。", "Stopping workers.")}</p> :
        <>
          <p>{status === "paused" && t("新派工已暂停。", "Dispatch paused. ")}
            {jump(first.key)} {suggestion(first, zh)}</p>
          {waiting && <p className="coord-impact">{zh ? "「" + names.get(waiting.key) + "」仍在" : names.get(waiting.key) + " · "}{waitingText(waiting)}
            {first.affected.length > 1 && t("共影响 " + first.affected.length + " 项后续分工。", " Affects " + first.affected.length + " assignments.")}</p>}
        </>}
    </div>
    {brief.reviews.map(({event_id, payload, content}) => <div key={event_id} className="coord-advice">
      <strong>{agents[payload.coding_agent]} · {t("复盘建议", "Review advice")}</strong>
      <p>{content}</p>
      {payload.observations.map(obs => <p key={obs.key}>{jump(obs.key)} {obs.note}</p>)}
    </div>)}
    <div className="coord-follow-tools">
      <details>
        <summary><ChevronDown size={13} aria-hidden />{t("分工进展", "Progress")} · {t("已验收 ", "Verified ")}{verified}/{items.length}</summary>
        {items.map(i => <div key={i.key} className="coord-follow-row">
          {jump(i.key)} <span>#{i.attempt} · {statusName(i.status, zh)}</span>
          <p>{i.waiting_for.length ? waitingText(i) : i.failure || i.summary || suggestion(i, zh)}</p>
          {i.retest && <p>{t("复测", "Retest")} · {i.retest}</p>}
        </div>)}
      </details>
      <ReviewControls {...props} />
    </div>
  </section>;
}
