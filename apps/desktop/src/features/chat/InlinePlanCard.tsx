import { runtimeSync } from "../../runtime/runtimeSync";
import { useEffect, useState } from "react";
import type { BotTask, TaskDraftContextPreview, TaskSnapshot } from "../../api/types";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { scope } from "../../runtime/runRegistry";
import { reportError } from "../agents/dispatch";
import { describeItem, writePaths } from "../coordination/PlanReview";
import { formatErrorCode } from "../coordination/planValidation";
import { useDispatchReceipt } from "../coordination/useDispatchReceipt";
import { suggestion } from "../coordination/suggestion";
import { CalmCard } from "./CalmCard";

type Context = { task: BotTask; canvasId: string; zh: boolean };

function useSnapshot(task: BotTask, canvasId: string, enabled: boolean, version?: number) {
  const client = useWorkspaceStore((s) => s.client);
  const [data, setData] = useState<TaskSnapshot>();
  const [failed, setFailed] = useState(false);
  const [retry, reset] = useState(0);
  useEffect(() => {
    if (!enabled || !client) return;
    let cancelled = false;
    setFailed(false);
    void runtimeSync.readTask(client, canvasId, task.source_id, () => !cancelled)
      .then((snapshot) => {
        if (cancelled || !snapshot) return;
        if (
          snapshot.task.canvas_id !== canvasId ||
          snapshot.task.id !== task.source_id ||
          snapshot.task.bot_id !== task.bot_id
        )
          throw Error("Invalid task context");
        if (runtimeSync.acceptSnapshot(canvasId, "task:" + task.source_id, snapshot.state_rev)) setData(snapshot);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    const release = runtimeSync.onTask(task.source_id, () => reset(n => n + 1));
    return () => {
      release();
      cancelled = true;
    };
  }, [client, task.source_id, task.bot_id, canvasId, enabled, version, retry]);
  return { data, failed, reload: () => reset((n) => n + 1) };
}

// Mounted only when the progress line is expanded.
export function BriefDetails({ task, canvasId, zh, version }: Context & { version?: number }) {
  const { data, failed, reload } = useSnapshot(task, canvasId, true, version);
  if (failed)
    return (
      <button className="desk-link" onClick={reload}>
        {zh ? "重试" : "Retry"}
      </button>
    );
  if (!data) return <span role="status">{zh ? "读取进展…" : "Loading progress…"}</span>;
  return data.briefing?.data.items.map((i) => (
    <p key={i.key}>
      {i.title || i.key} · {suggestion(i, zh)} {i.failure || i.summary} {i.retest}
    </p>
  ));
}

function DraftFromGoal({ task, canvasId, zh, edit }: Context & { edit: () => void }) {
  const agent = useWorkspaceStore((s) => s.preferredCodingAgent);
  const [preview, setPreview] = useState<TaskDraftContextPreview>();
  const [busy, setBusy] = useState(false);
  const coding_agent = agent === "claude" ? "claude" : "codex";
  const ready =
    preview?.draft_revision === task.active_draft_revision &&
    preview?.model_processing_scope.provider === coding_agent;
  async function run() {
    const { client, current } = scope();
    if (!client || busy) return;
    setBusy(true);
    try {
      if (preview && ready) {
        await client.generateTaskDraft(task.source_id, {
          coding_agent,
          model: "",
          context_digest: preview.context_digest,
        });
        if (current()) runtimeSync.homeChanged(canvasId);
      } else {
        const data = await client.previewTaskDraftContext(task.source_id, { coding_agent, model: "" });
        if (current() && data.task_id === task.source_id) setPreview(data);
      }
    } catch (err) {
      setPreview(undefined);
      if (current()) reportError(err);
    } finally {
      setBusy(false);
    }
  }
  return (
    <CalmCard
      primary={{
        label: busy
          ? zh
            ? "正在准备…"
            : "Preparing…"
          : ready
            ? zh
              ? "只读起草分工"
              : "Draft read-only plan"
            : zh
              ? "核对授权与模型范围"
              : "Preview planning context",
        onClick: run,
        disabled: busy,
      }}
      secondary={[{ label: zh ? "调整细节" : "Edit details", onClick: edit, disabled: busy }]}
    >
      <strong>{task.title}</strong>
      {preview && ready && (
        <div className="chat-plan">
          <p>
            {coding_agent} · {preview.model_processing_scope.endpoint}
          </p>
          <p>
            {zh
              ? preview.context_summary.project_memory
                ? "将发送目标、所选引用和命中的项目记忆，可能使用外部服务与模型额度。"
                : "将发送目标和所选引用，可能使用外部服务与模型额度。"
              : preview.context_summary.project_memory
                ? "The goal, selected references and matching project memory may use external services and model quota."
                : "The goal and selected references may use external services and model quota."}
          </p>
          <details>
            <summary>{zh ? "查看授权内容" : "Inspect context"}</summary>
            <pre>{JSON.stringify(preview.authorization_scope, null, 2)}</pre>
          </details>
        </div>
      )}
    </CalmCard>
  );
}

export function InlinePlanCard({
  task,
  canvasId,
  workspaceId,
  zh,
  edit,
}: Context & {
  workspaceId: string;
  edit: () => void;
}) {
  const draftOpen = task.draft_status === "draft";
  const { data, failed, reload } = useSnapshot(task, canvasId, draftOpen, task.active_draft_revision);
  const snapshot =
    draftOpen && data?.draft.revision === task.active_draft_revision && data?.draft.status === "draft"
      ? data
      : undefined;
  // Keep the receipt listener alive across the draft -> running WebSocket transition.
  const receipt = useDispatchReceipt(workspaceId, canvasId, task.source_id, snapshot, () => {
    reload();
    runtimeSync.homeChanged(canvasId);
  });
  const t = (cn: string, en: string) => (zh ? cn : en);
  const status = {
    sending: t("正在提交分工…", "Sending plan…"),
    checking: t("正在核实原派工记录…", "Checking the original dispatch…"),
    unknown: t(
      "还无法确认派工结果。已暂停重复提交。",
      "Dispatch unconfirmed. Another submission is blocked.",
    ),
    missing: t("未查到派工记录，请重新核对草案。", "No receipt found. Check the draft."),
    recovered: t("已找回原派工记录", "Recovered original dispatch"),
    idle: "",
    confirmed: "",
  }[receipt.phase];
  const draft = snapshot?.draft;
  const legacy = draft?.items.some((i) => i.executor === "builtin");
  return (
    <>
      {status && (
        <div role="status" className="chat-receipt">
          {status}
          {receipt.phase === "unknown" && (
            <button className="chat-secondary" onClick={receipt.check}>
              {t("核实结果", "Check outcome")}
            </button>
          )}
        </div>
      )}
      {draftOpen &&
        (failed ? (
          <button className="desk-link" onClick={reload}>
            {t("重试读取草案", "Retry draft")}
          </button>
        ) : !draft ? (
          <p role="status">{t("读取草案…", "Loading draft…")}</p>
        ) : !draft.items.length && draft.errors.every((e) => e.code === "empty_plan") ? (
          <DraftFromGoal task={task} canvasId={canvasId} zh={zh} edit={edit} />
        ) : (
          <CalmCard
            primary={{
              label: t("确认并开始", "Confirm and start"),
              onClick: receipt.confirm,
              disabled: receipt.locked || !!draft.errors.length || !draft.items.length || legacy,
            }}
            secondary={[{ label: t("调整细节", "Edit details"), onClick: edit, disabled: receipt.locked }]}
          >
            <div className="chat-plan">
              <strong>{draft.title || draft.goal}</strong>
              {draft.title && draft.title !== draft.goal && <p>{draft.goal}</p>}
              {draft.items.map((item, i) => (
                <div key={i}>
                  {describeItem(item)} · {item.executor} ·{" "}
                  <small>
                    {item.permission_mode === "read-only"
                      ? t("只读", "Read only")
                      : [
                          item.permission_mode,
                          item.execution_location,
                          writePaths(item.allowed_scope).join(", ") ||
                            t("未限定写范围", "Unrestricted write scope"),
                        ].join(" · ")}
                  </small>
                </div>
              ))}
              {draft.warnings.map((w, i) => (
                <p role="status" key={i}>
                  {w === "dirty_repo" ? t("工作目录有未提交改动", "Dirty working tree") : w}
                </p>
              ))}
              {legacy && (
                <p role="alert">
                  {t("请在调整细节中为旧分工选择本机 Agent", "Choose local agents in Edit details")}
                </p>
              )}
              {draft.errors.map((e, i) => (
                <p key={i} role="alert">
                  {formatErrorCode(e, zh)}
                </p>
              ))}
            </div>
          </CalmCard>
        ))}
    </>
  );
}
