import { useStreamingTextStore } from "../../stores/useStreamingTextStore";
import { useEffect, useState } from "react";
import type { AgentRunDetail, ManagedCheckout } from "../../api/types";
import { Button } from "../../components/ui";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

// A saved tab identifies a session, but only the selected checkout can identify
// which run belongs beside its diff. Reuse the live stream owned by the desk.
export function CheckoutSession({ checkout, zh, open }: {
  checkout: ManagedCheckout; zh: boolean; open: () => void;
}) {
  const client = useWorkspaceStore(s => s.client);
  const id = checkout.run_id || checkout.initial_run_id;
  const live = useAgentThreadsStore(s => id ? s.runsById[id] : undefined);
  const [detail, setDetail] = useState<AgentRunDetail | null>();
  const [revision, retry] = useState(0);
  useEffect(() => {
    if (!client || !id || live) return;
    let disposed = false;
    setDetail(undefined);
    void client.getAgentRun(id).then(data => {
      if (!disposed) setDetail(data);
    }).catch(() => { if (!disposed) setDetail(null); });
    return () => { disposed = true; };
  }, [client, id, !!live, revision]);
  const matches = live
    ? live.canvasId === checkout.canvas_id && live.sessionId === checkout.session_id
    : detail?.run.id === id && detail?.run.canvas_id === checkout.canvas_id && detail?.run.session_id === checkout.session_id;
  const status = live ? live.status : detail?.run.status;
  const output = useStreamingTextStore(s => live?.status === "running" ? s.textByRun[live.id] : undefined);
  const text = live
    ? live.result?.final_answer || live.record?.final_answer || output || live.streamingText
    : detail?.run.final_answer || detail?.streaming_text;
  const labels: Record<string, string> = {
    running: "执行中", completed: "执行完成", failed: "执行失败", cancelled: "已取消", interrupted: "已中断",
  };
  return <section className="flex min-h-0 flex-1 flex-col gap-2 overflow-auto p-3 text-xs [overflow-wrap:anywhere]"
    aria-label={zh ? "关联执行输出" : "Linked run output"}>
    <strong>{checkout.session_title || (zh ? "执行会话" : "Session")}</strong>
    <span className="text-ink-muted">{checkout.branch_name}</span>
    {matches && status ? <>
      <span role="status">{zh ? labels[status] ?? status : status}
        {live?.disconnected && (zh ? " · 已断开" : " · Disconnected")}</span>
      <p className="whitespace-pre-wrap text-sm">{text || live?.error || (zh ? "暂无输出" : "No output yet")}</p>
    </> : client && id && !live && detail === undefined ? <p role="status">{zh ? "正在读取执行记录…" : "Loading run…"}</p> :
      <p role="status">{zh ? "无法核对该工作树的执行记录" : "Run unavailable for this worktree"}</p>}
    {id && !live && detail === null && <Button size="xs" onClick={() => retry(n => n + 1)}>{zh ? "重试" : "Retry"}</Button>}
    <Button size="xs" className="self-start" onClick={open}>
      {zh ? "打开完整会话" : "Open full chat"}
    </Button>
  </section>;
}
