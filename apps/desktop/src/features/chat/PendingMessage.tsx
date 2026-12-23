import { UserBubble } from "./Message";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useModalStore } from "../../stores/useModalStore";
import { reportError } from "../agents/dispatch";

export function PendingMessage({ sid, zh }: { sid: string; zh: boolean }) {
  const delivery = useAgentThreadsStore(s => s.deliveryBySession[sid]);
  if (!delivery) return null;
  const { body, status, error, retry, edit } = delivery;
  const login = /signed[ _-]?out|not (?:logged|signed) in|unauthorized|401|未登录|请登录/i.test(error ?? "");
  const config = /unavailable|not found|not installed|not available|未安装|不可用/i.test(error ?? "");
  return <article data-delivery={status}>
    <UserBubble text={body.prompt} attachments={body.attachments} zh={zh} />
    <div className="mc-delivery" role="status">
      {status === "sending" ? zh ? "发送中…" : "Sending…" : <>
        <span title={error}>{login ? zh ? "需要登录" : "Sign in required" : zh ? "发送失败" : "Not sent"}</span>
        <button onClick={() => void retry().catch(reportError)}>{zh ? "重试" : "Retry"}</button>
        <button onClick={edit}>{zh ? "编辑" : "Edit"}</button>
        {(login || config) && <button onClick={() => useModalStore.getState().openSettingsModal("coding", body.coding_agent ?? undefined)}>
          {login ? zh ? "去登录" : "Sign in" : zh ? "配置本机 Agent" : "Configure local agent"}
        </button>}
      </>}
    </div>
  </article>;
}
