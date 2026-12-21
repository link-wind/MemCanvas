import { CheckCircle2, CircleDashed, CircleHelp, CirclePause, CircleX, LoaderCircle } from "lucide-react";
export function statusName(status: string, zh: boolean) {
  const names: Record<string, string> = {
    draft: "草案中",
    needs_revision: "待修订",
    ready: "计划中",
    pending: "排队中",
    claiming: "认领中",
    running: "进行中",
    failed: "失败",
    cancelled: "已取消",
    paused: "已暂停",
    interrupted: "已中断",
    uncertain: "待复核",
    verified: "已验收",
    completed: "已完成",
    question: "待回复",
    approval: "待审批",
    decision: "待决策",
    awaiting_verification: "待验收",
  };
  return zh ? (names[status] ?? status) : status === "awaiting_verification" ? "Awaiting review" : status;
}

export function Status({ status, zh }: { status: string; zh: boolean }) {
  const Icon =
    status === "completed" || status === "verified"
      ? CheckCircle2
      : status === "running" || status === "claiming"
        ? LoaderCircle
        : ["question", "approval", "decision", "awaiting_verification", "uncertain"].includes(status)
          ? CircleHelp
          : status === "paused"
            ? CirclePause
            : ["ready", "draft", "needs_revision", "pending"].includes(status)
              ? CircleDashed
              : CircleX;
  return <Icon role="img" aria-label={statusName(status, zh)} className={"desk-state " + status} />;
}
