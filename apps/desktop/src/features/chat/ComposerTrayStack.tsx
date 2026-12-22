import { GripVertical, Paperclip, Check, CornerDownRight, Pencil, Send, Trash2, X } from "lucide-react";
import { useState } from "react";
import type { AgentInboxItem, BotTask, QueuedTurnItem } from "../../api/types";
import { isImeComposing } from "../../components/ui";
import { useEntityEntry, useEntityField } from "../../stores/keyed";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { reportError } from "../agents/dispatch";
import { ComposerDock } from "./ComposerDock";

function QueueItemRow({
  item, highlight, move, onDrag, target,
  running,
  canSteer,
  zh,
}: {
  item: QueuedTurnItem;
  highlight: boolean;
  move: (offset: number) => void;
  onDrag: React.HTMLAttributes<HTMLDivElement>;
  target: boolean;
  running: boolean;
  canSteer: boolean;
  zh: boolean;
}) {
  const client = useWorkspaceStore((s) => s.client);
  const [expanded, setExpanded] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(item.prompt);
  const [busy, setBusy] = useState(false);

  async function saveEdit() {
    const next = draft;
    if (!client || !next.trim() || busy) return;
    setBusy(true);
    try {
      await client.editQueuedTurn(item.session_id, item.id, { prompt: next, ...(item.attachments?.length ? { attachments: item.attachments } : {}) });
      await useAgentThreadsStore.getState().refreshQueue(item.session_id);
      setEditing(false);
    } catch (err) {
      reportError(err);
    } finally {
      setBusy(false);
    }
  }

  async function sendNow() {
    if (!client || busy) return;
    setBusy(true);
    try {
      await client.sendQueuedTurnNow(item.session_id, item.id, { steer: running && canSteer });
      await useAgentThreadsStore.getState().refreshQueue(item.session_id);
    } catch (err) {
      reportError(err);
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!client || busy) return;
    setBusy(true);
    try {
      await client.deleteQueuedTurn(item.session_id, item.id);
      await useAgentThreadsStore.getState().refreshQueue(item.session_id);
    } catch (err) {
      reportError(err);
    } finally {
      setBusy(false);
    }
  }

  const sendDisabled = busy || (running && !canSteer);
  const sendLabel = running && canSteer
    ? (zh ? "立即插话" : "Steer now")
    : (zh ? "立即发送" : "Send now");
  const sendTitle = sendDisabled && running
    ? (zh ? "当前运行不支持插话，完成后将自动发送" : "Active run cannot steer; will send when complete")
    : sendLabel;

  if (editing) {
    return (
      <div className="mc-queue-row is-editing" data-queue-item={item.id} data-steer-target={highlight}>
        <textarea
          rows={Math.min(6, Math.max(2, draft.split("\n").length))}
          className="mc-queue-input"
          aria-label={zh ? "编辑排队消息" : "Edit queued message"}
          value={draft}
          disabled={busy}
          autoFocus
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (isImeComposing(e)) return;
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void saveEdit();
            } else if (e.key === "Escape") {
              e.preventDefault();
              setDraft(item.prompt);
              setEditing(false);
            }
          }}
        />
        <button
          type="button"
          className="chat-secondary"
          disabled={busy || !draft.trim()}
          aria-label={zh ? "保存排队消息" : "Save queued message"}
          onClick={() => void saveEdit()}
        >
          <Check size={13} />
        </button>
        <button
          type="button"
          className="chat-secondary"
          disabled={busy}
          aria-label={zh ? "取消编辑" : "Cancel edit"}
          onClick={() => {
            setDraft(item.prompt);
            setEditing(false);
          }}
        >
          <X size={13} />
        </button>
      </div>
    );
  }

  const meta = [item.coding_agent, item.model, item.reasoning_effort].filter(Boolean).join(" · ");
  return (
    <div className="mc-queue-row" data-queue-item={item.id} data-steer-target={highlight}
      data-drop-target={target} data-expanded={expanded} {...onDrag}
      onKeyDown={e => {
        if (!e.altKey || !["ArrowUp", "ArrowDown"].includes(e.key)) return;
        e.preventDefault();
        move(e.key === "ArrowUp" ? -1 : 1);
      }}>
      <button type="button" className="mc-queue-grip" draggable aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown"
        aria-label={zh ? "调整排队顺序" : "Reorder message"} title="Alt + ↑ / ↓"><GripVertical size={14} /></button>
      <button type="button" className="mc-queue-text text-left" title={item.prompt}
        aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>{item.prompt}</button>
      {!!item.attachments?.length && <span className="flex items-center gap-1" data-queue-attachments>
        <Paperclip size={12} />{item.attachments.length}
      </span>}
      {meta && <small className="mc-queue-meta">{meta}</small>}
      <div className="mc-queue-actions">
        <button
          type="button"
          className="chat-secondary"
          disabled={busy}
          aria-label={zh ? "编辑排队消息" : "Edit queued message"}
          title={zh ? "编辑" : "Edit"}
          onClick={() => {
            setDraft(item.prompt);
            setEditing(true);
          }}
        >
          <Pencil size={12} />
        </button>
        <button
          type="button"
          className="chat-secondary"
          disabled={sendDisabled}
          aria-label={sendLabel}
          title={sendTitle}
          onClick={() => void sendNow()}
        >
          {running && canSteer ? <CornerDownRight size={12} /> : <Send size={12} />}
          <span>{sendLabel}</span>
        </button>
        <button
          type="button"
          className="chat-secondary"
          disabled={busy}
          aria-label={zh ? "删除排队消息" : "Remove queued message"}
          title={zh ? "删除" : "Remove"}
          onClick={() => void remove()}
        >
          <Trash2 size={12} />
        </button>
      </div>
    </div>
  );
}

export function ComposerTrayStack({
  sessionId,
  held,
  zh,
  tasks,
  inbox,
  peek,
}: {
  sessionId?: string;
  held?: boolean;
  zh: boolean;
  tasks?: BotTask[];
  inbox?: [string, AgentInboxItem][];
  peek?: (sessionId: string) => void;
}) {
  const queue = useEntityEntry(useAgentThreadsStore, "queueBySession", sessionId);
  const runId = useEntityEntry(useAgentThreadsStore, "activeRunBySession", sessionId);
  const canSteer = !!useEntityField(useAgentThreadsStore, "runsById", runId, "codexTurn")?.can_steer;
  const [optimistic, setOptimistic] = useState<QueuedTurnItem[]>();
  const [drag, setDrag] = useState<string>();
  const [target, setTarget] = useState<string>();
  const rows = optimistic && optimistic[0]?.session_id === sessionId ? optimistic : queue;
  const resetDrag = () => { setDrag(undefined); setTarget(undefined); };

  async function reorder(from: number, to: number) {
    const client = useWorkspaceStore.getState().client;
    if (!client || !sessionId || !queue || optimistic || from === to || !queue[from] || !queue[to]) return;
    const next = [...queue];
    next.splice(to, 0, ...next.splice(from, 1));
    setOptimistic(next);
    try {
      const ordered = await client.reorderQueuedTurns(sessionId, { item_ids: next.map(row => row.id) });
      useAgentThreadsStore.setState(s => s.queueBySession[sessionId] !== queue ? s : {
        queueBySession: { ...s.queueBySession, [sessionId]: ordered },
      });
    } catch (err) {
      reportError(err);
    } finally {
      setOptimistic(undefined);
      if (client === useWorkspaceStore.getState().client)
        void useAgentThreadsStore.getState().refreshQueue(sessionId).catch(reportError);
    }
  }
  const hasQueue = !!queue?.length;
  const paused = hasQueue && queue.some((item) => item.state === "paused");

  return (
    <>
      {tasks && inbox && peek && <ComposerDock tasks={tasks} inbox={inbox} peek={peek} zh={zh} />}
      {hasQueue && (
        <section
          className="chat-column mc-tray-stack"
          aria-label={zh ? "排队消息" : "Queued follow-ups"}
        >
          <div className="mc-queue-card">
            <div className="mc-queue-head" role="status">
              <i className={"chat-dot" + (paused ? " is-paused" : "")} />
              <strong>
                {paused ? (zh ? "队列已暂停" : "Queue paused") : (zh ? "排队中" : "Queued")} · {queue.length}
              </strong>
              {paused && (
                <small>
                  {zh ? "点击立即发送可恢复后续队列" : "Send any item now to resume"}
                </small>
              )}
            </div>
            <div className="mc-queue-list">
              {rows?.map((item, index) => (
                <QueueItemRow
                  key={item.id}
                  item={item}
                  highlight={!!held && !!runId && canSteer && index === 0}
                  move={offset => void reorder(index, index + offset)}
                  target={target === item.id}
                  onDrag={{
                    onDragStart: e => {
                      e.dataTransfer.setData("application/x-memcanvas-turn", item.id);
                      e.dataTransfer.effectAllowed = "move";
                      setDrag(item.id);
                    },
                    onDragOver: e => {
                      if (!drag) return;
                      e.preventDefault();
                      setTarget(item.id);
                    },
                    onDragEnd: resetDrag,
                    onDrop: e => {
                      if (!drag) return;
                      e.preventDefault();
                      resetDrag();
                      void reorder(queue.findIndex(row => row.id === drag), index);
                    },
                  }}
                  running={!!runId}
                  canSteer={canSteer}
                  zh={zh}
                />
              ))}
            </div>
          </div>
        </section>
      )}
    </>
  );
}
