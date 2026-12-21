import type { FollowUpAction, FollowUpItem } from "../../api/types";
import { statusName } from "../bots/Status";

export function suggestion(item: FollowUpItem, zh: boolean) {
  const t = (cn: string, en: string) => (zh ? cn : en);
  const checks = [
    item.unexpected_changes && t("意外文件改动", "unexpected changes"),
    item.failed_commands && t("失败的命令", "failed commands"),
    item.risks && t("未解决的风险", "open risks"),
    item.omissions && t("缺失的证据", "missing evidence"),
  ]
    .filter(Boolean)
    .join(zh ? "、" : ", ");
  const actions: Record<FollowUpAction, string> = {
    check_launch: t(
      "启动结果未知。请先确认原进程是否还在运行。",
      "Check whether the original process is still running.",
    ),
    decision: t("需要你做决定。", "Needs your decision."),
    question: t("在等你回答问题。", "Waiting for your answer."),
    approval: t("在等你审批。", "Waiting for your approval."),
    check_plan: t("分工或代码基线有变化，请核对依赖。", "Review the plan, dependencies and code baseline."),
    retry: t(
      "第 " + item.attempt + " 次执行" + statusName(item.status, true) + "。核对原因后，可只重试这一项。",
      "Attempt #" +
        item.attempt +
        " · " +
        statusName(item.status, false) +
        ". Check the cause before retrying this assignment.",
    ),
    inspect: checks
      ? t("请先核对" + checks + "。", "Check " + checks + ".")
      : t("请先检查执行记录。", "Check the execution history."),
    merge: t("已交付。请先审查差异并合入，再验收。", "Review and merge the changes before verification."),
    verify: t("已交付，等你核对证据并验收。", "Ready for you to check the evidence and verify."),
    watch: t("正在执行。", "In progress."),
    wait: t("正在等待前置条件。", "Waiting for prerequisites."),
    queued: t("正在排队等候派工。", "Queued for dispatch."),
    verified: t("已通过验收。", "Verified."),
    stopped: t("已停止派工。", "Dispatch stopped."),
  };
  return actions[item.action];
}
