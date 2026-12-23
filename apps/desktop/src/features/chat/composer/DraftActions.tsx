import type { Editor } from "@tiptap/react";
import type { QueuedTurnItem } from "../../../api/types";
import { useAgentThreadsStore as threads } from "../../../stores/useAgentThreadsStore";
import { useWorkspaceStore as workspace } from "../../../stores/useWorkspaceStore";
import { useComposerMediaStore as media, ready, serializeOutgoingPrompt } from "./useComposerMediaStore";
import { editSlot, useDraftTools as tools } from "./draftTools";
import { composingDraft } from "./imeGuard";
import { plainDoc } from "./editorDocument";
import { promptText } from "./editorPills";
import { reportError } from "../../agents/dispatch";

export function beginEdit(item: QueuedTurnItem) {
  const sid = item.session_id;
  if (composingDraft(sid) || tools.getState().edits[sid]) return;
  const slot = editSlot(item);
  threads.getState().setDraft(slot, item.prompt);
  for (const a of item.attachments ?? []) media.getState().addAttachment(slot, {
    queued: true, id: a.id, name: a.name ?? a.id, size_bytes: a.size_bytes ?? 0, media_type: a.media_type ?? "",
    kind: a.kind ?? "file", created_at: item.created_at, url: "",
  });
  tools.setState(s => ({ edits: { ...s.edits, [sid]: item } }));
}

export function endEdit(item: QueuedTurnItem) {
  const slot = editSlot(item);
  if (tools.getState().edits[item.session_id] !== item || composingDraft(slot)) return;
  tools.setState(s => ({ edits: { ...s.edits, [item.session_id]: undefined } }));
  threads.getState().setDraft(slot, "");
  media.getState().clearSession(slot);
}

export async function saveEdit(item: QueuedTurnItem) {
  const sid = item.session_id;
  const slot = editSlot(item);
  const client = workspace.getState().client;
  const state = media.getState();
  const files = state.attachmentsBySession[slot];
  const text = threads.getState().draftsBySession[slot] ?? "";
  const prompt = serializeOutgoingPrompt(text, [], state.memoryRefsBySession[slot] ?? [], state.replyBySession[slot]);
  if (!client || !prompt.trim() || composingDraft(slot) || files?.some(a => !ready(a))) return;
  const attachments = files?.map(({ id, name, kind, media_type, size_bytes }) =>
    item.attachments?.find(file => file.id === id) ?? { id, name, kind, media_type, size_bytes }) ?? [];
  try {
    await client.editQueuedTurn(sid, item.id, {
      prompt, ...(attachments.length || item.attachments?.length ? { attachments } : {}),
    });
    if (client !== workspace.getState().client) return;
    if (threads.getState().draftsBySession[slot] === text && media.getState().attachmentsBySession[slot] === files)
      endEdit(item);
    await threads.getState().refreshQueue(sid);
  } catch (error) { reportError(error); }
}

export function recoverAnswer(sid: string, text: string) {
  if (!text.trim()) return;
  if (composingDraft(sid)) {
    const owner = workspace.getState().client;
    const settled = () => {
      if (owner !== workspace.getState().client) return;
      if (composingDraft(sid)) window.setTimeout(settled, 100);
      else recoverAnswer(sid, text);
    };
    window.setTimeout(settled, 100);
    return;
  }
  const before = threads.getState().draftsBySession[sid] ?? "";
  const after = before ? before + "\n\n" + text : text;
  threads.getState().setDraft(sid, after);
  tools.setState(s => ({ recovered: { ...s.recovered, [sid]: { before, after } } }));
}

export function DraftActions({ sid, zh, editor, busy }: {
  sid: string; zh: boolean; editor: () => Editor | null; busy: boolean;
}) {
  const stash = tools(s => s.stash[sid]);
  const recovered = tools(s => s.recovered[sid]);
  const text = threads(s => s.draftsBySession[sid] ?? "");
  const attachments = media(s => s.attachmentsBySession[sid]);
  const memoryRefs = media(s => s.memoryRefsBySession[sid]);
  const replyTarget = media(s => s.replyBySession[sid]);
  const hasDraft = text || attachments?.length || memoryRefs?.length || replyTarget;
  function swap() {
    const field = editor();
    if (!field || composingDraft(sid) || attachments?.some(a => !ready(a))) return;
    const current = hasDraft ? {
      text, attachments, memoryRefs, replyTarget, docJson: field.getJSON(), caret: field.state.selection.head,
    } : undefined;
    tools.setState(s => ({ stash: { ...s.stash, [sid]: current } }));
    media.setState(s => ({
      attachmentsBySession: { ...s.attachmentsBySession, [sid]: stash?.attachments ?? [] },
      memoryRefsBySession: { ...s.memoryRefsBySession, [sid]: stash?.memoryRefs ?? [] },
      replyBySession: { ...s.replyBySession, [sid]: stash?.replyTarget },
    }));
    field.chain().setContent(stash?.docJson ?? plainDoc(""), { emitUpdate: false })
      .setTextSelection(stash?.caret ?? 1).run();
    threads.getState().setDraft(sid, promptText(field.state.doc));
    field.view.focus();
  }
  if (!stash && !hasDraft) return null;
  return <div className="mc-draft-actions">
    {recovered && text.startsWith(recovered.after) && <>
      {zh ? "自定义回答已移入草稿" : "Answer moved to draft"}
      <button onClick={() => {
        if (composingDraft(sid)) return;
        threads.getState().setDraft(sid, recovered.before + text.slice(recovered.after.length));
        tools.setState(s => ({ recovered: { ...s.recovered, [sid]: undefined } }));
      }}>{zh ? "撤销" : "Undo"}</button>
    </>}
    <button disabled={busy} onClick={swap}>
      {stash ? zh ? "恢复暂存" : "Restore stash" : zh ? "暂存草稿" : "Stash draft"}
    </button>
  </div>;
}

export function QueuedBubbles({ sid, zh }: { sid: string; zh: boolean }) {
  const queue = threads(s => s.queueBySession[sid]);
  const editing = tools(s => s.edits[sid]);
  return queue?.map(item => <div key={item.id} className="desk-user mc-queued-bubble">
    <p>{item.prompt}</p>
    <div>{zh ? "排队中" : "Queued"} {item.attachments?.map(a => a.name).join(", ")}
      <button className="chat-secondary" disabled={!!editing} onClick={() => beginEdit(item)}>
        {zh ? "编辑" : "Edit"}
      </button>
    </div>
  </div>);
}
