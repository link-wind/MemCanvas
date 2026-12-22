import { runtimeSync } from "../../runtime/runtimeSync";
import { ChevronRight } from "lucide-react";
import { useState } from "react";
import type { MemoryHit, MemoryReceipt } from "../../api/types";
import { scope } from "../../runtime/runRegistry";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { reportError } from "../agents/dispatch";
import { useChatDisclosure } from "./useChatDisclosure";

type Props = {
  zh: boolean;
  readOnly?: boolean;
  onJump?: (nodeId: string, canvasId: string) => void;
} & (
  | { rowId: string; hits?: MemoryHit[]; candidate?: never }
  | { candidate: MemoryReceipt; rowId?: never; hits?: never }
);

export function MemoryReceiptRow(props: Props) {
  const { zh, hits, candidate, onJump = useWorkspaceStore.getState().focusCanvasNode } = props;
  const [open, setOpen] = useChatDisclosure(
    "memory",
    candidate?.canvas_id ?? hits?.[0]?.canvas_id,
    candidate?.id ?? props.rowId,
  );
  const [busy, setBusy] = useState(false);
  const [receipt, setReceipt] = useState<MemoryReceipt>();
  const item = receipt && receipt.id === candidate?.id ? receipt : candidate;

  async function review(c: MemoryReceipt, decision: "accept" | "reject") {
    const { client, current } = scope();
    if (!client || busy) return;
    setBusy(true);
    try {
      const result = await client.reviewMemoryCandidate(c.canvas_id, c.id, {
        decision,
        expected_rev: c.current_working_rev,
        expected_target_hash: c.target_hash,
      });
      if (!current()) return;
      setReceipt({ ...c, ...result.candidate, current_working_rev: result.working_rev });
      setOpen(false);
      if (decision === "accept" && useCanvasStore.getState().activeCanvasId === c.canvas_id)
        await useCanvasStore.getState().refreshActiveCanvas();
    } catch (error) {
      if (current()) reportError(error);
    } finally {
      if (current()) {
        setBusy(false);
        runtimeSync.homeChanged(c.canvas_id);
      }
    }
  }

  if (item?.status === "accepted" && item.accepted_node_id)
    return (
      <button
        className="chat-line"
        type="button"
        title={item.title}
        onClick={() => onJump(item.accepted_node_id!, item.canvas_id)}
      >
        <span>
          ◈ {zh ? "已记住" : "Remembered"} · v{item.snapshot_version} · {item.title}
        </span>
      </button>
    );
  if (item ? item.status !== "pending" : !hits?.length) return null;
  const summary = item
    ? (zh ? "建议记住：" : "Remember this: ") + item.content
    : zh
      ? `参考了 ${hits!.length} 条项目记忆`
      : `Referenced ${hits!.length} project memories`;
  return (
    <div className="chat-memory">
      <div className="chat-memory-line">
        <button
          type="button"
          className="chat-line"
          title={summary}
          aria-expanded={item ? open : undefined}
          onClick={() => item ? setOpen(!open) :
            useWorkspaceStore.getState().openProjectMemoryList(hits?.[0].node_id)}
        >
          <span>◈ {summary}</span>
          {hits?.some(hit => hit.drifted) && <small className="chat-drift">{zh ? "代码漂移" : "Code drift"}</small>}
          {item && <ChevronRight size={13} />}
        </button>
        {!!hits?.length && (
          <button type="button" className="chat-line" aria-expanded={open}
            aria-label={zh ? "引用详情" : "Reference details"} onClick={() => setOpen(!open)}>
            <ChevronRight size={13} />
          </button>
        )}
        {item && !props.readOnly && (
          <>
            <button
              type="button"
              className="chat-secondary"
              disabled={busy}
              onClick={() => void review(item, "accept")}
            >
              {zh ? "采纳" : "Adopt"}
            </button>
            <button
              type="button"
              className="chat-secondary"
              disabled={busy}
              onClick={() => void review(item, "reject")}
            >
              {zh ? "忽略" : "Ignore"}
            </button>
          </>
        )}
      </div>
      {open && (
        <div className="chat-detail">
          {hits?.map((hit) => {
            const version = hit.version === "HEAD" ? "HEAD" : "v" + hit.version;
            return (
              <div key={hit.node_id}>
                <button
                  type="button"
                  className="chat-secondary"
                  onClick={() => onJump(hit.node_id, hit.canvas_id)}
                >
                  {hit.title}
                </button>{" "}
                · {version}
                {hit.source_refs.length > 0 && <div>{hit.source_refs.join(" · ")}</div>}
                {hit.drifted && (
                  <div className="chat-drift">
                    {zh ? "代码漂移" : "Code drift"} · {version} · {hit.drifted_files.join(", ")}
                  </div>
                )}
              </div>
            );
          })}
          {item && (
            <>
              <div>{item.content}</div>
              <div>
                {[...(item.source_refs ?? []), item.test_summary, item.source_commit_sha]
                  .filter(Boolean)
                  .join(" · ")}
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
