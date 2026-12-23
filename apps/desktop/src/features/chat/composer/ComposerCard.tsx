import { plainContent } from "./editorDocument";
import { DraftActions, saveEdit, endEdit } from "./DraftActions";
import { useDraftTools, editSlot } from "./draftTools";
import type { QueuedTurnItem } from "../../../api/types";
import { PromptEditor } from "./PromptEditor";
import type { ComposerAttachmentItem } from "./useComposerMediaStore";
import { PaneDrop } from "./PaneDrop";
import { ReplyStrip } from "./ReplyStrip";
import { SelectionAddToChatPopover } from "../SelectionAddToChatPopover";
import { useRef, useState, type ReactNode } from "react";
import { isImeComposing } from "../../../components/ui";
import { useAgentThreadsStore as store } from "../../../stores/useAgentThreadsStore";
import type { DiffNote } from "../diffNotes";
import { ComposerAutocompleteMenu, useAutocomplete } from "./ComposerAutocompleteMenu";
import { ComposerEnvBar } from "./ComposerEnvBar";
import { ComposerPillBar } from "./ComposerPillBar";
import { ComposerPrimaryButton } from "./ComposerPrimaryButton";
import { ComposerToolbar, type ToolbarOptions } from "./ComposerToolbar";
import { sendState, type Action } from "./sendState";
import { useComposerUploads } from "./useComposerUploads";
import { resolveModel } from "../../modelCatalog";
import { useAgentCatalogEntry } from "./useCatalogCache";
import { usePickerFocusReturn } from "./usePickerFocusReturn";
import { usePromptHistory } from "./usePromptHistory";
import "../chat-tokens.css";
import "./composer.css";

type Props = {
  options: ToolbarOptions;
  canvasId: string;
  compact: boolean;
  prompt: string;
  notes: DiffNote[];
  hasDraft: boolean;
  held: boolean;
  canSteer: boolean;
  disabled: boolean;
  steerDisabled: boolean;
  notice?: ReactNode;
  onStartPlanWithRefs?: (ids: string[], goal: string) => void;
  onSend: () => void;
  onStop: () => void;
  onSteer: () => void;
  onQueue: () => void;
};

export function ComposerCard(props: Props) {
  const sid = props.options.sessionId;
  const editing = useDraftTools(s => s.edits[sid]);
  const draftId = editing ? editSlot(editing) : sid;
  const editText = store(s => editing ? s.draftsBySession[draftId] : undefined);
  return <ComposerBody key={draftId} {...props} editing={editing} draftId={draftId}
    prompt={editing ? editText ?? "" : props.prompt} />;
}

function ComposerBody({
  editing, draftId,
  options,
  canvasId,
  compact,
  prompt,
  notes,
  hasDraft,
  held,
  canSteer,
  disabled,
  steerDisabled,
  notice,
  onStartPlanWithRefs,
  onSend,
  onStop,
  onSteer,
  onQueue,
}: Props & { editing?: QueuedTurnItem; draftId: string }) {
  const { sessionId, zh, running } = options;
  const picker = usePickerFocusReturn();
  const entry = useAgentCatalogEntry(options.executor);
  const hasEfforts = options.supportsModel && !!resolveModel(entry, options.model)?.efforts.length;
  const fileInput = useRef<HTMLInputElement>(null);
  const [preview, setPreview] = useState<ComposerAttachmentItem | null>(null);
  const [saving, setSaving] = useState(false);
  const [secret, hold] = useState("");
  async function commitEdit() {
    if (!editing || saving || secret || uploads.uploading) return;
    setSaving(true);
    try { await saveEdit(editing); } finally { setSaving(false); }
  }
  const composing = useRef(false);

  const change = (value: string) => store.getState().setDraft(draftId, value);
  const uploads = useComposerUploads(draftId, canvasId, zh);
  const history = usePromptHistory(draftId);

  const armReset = () => {
    if (editing) return;
    store.getState().configure(sessionId, { resetContext: true });
    if (prompt.trim() === "/clear") change("");
    history.resetCursor();
  };

  const menu = useAutocomplete(
    picker,
    sessionId,
    canvasId,
    zh,
    composing,
    () => fileInput.current?.click(),
    armReset,
  );

  const input = {
    running,
    hasDraft,
    canSteer,
    disabled: disabled || !!secret || uploads.uploading,
    steerDisabled: steerDisabled || !!secret || uploads.uploading,
    cmdOrCtrlHeld: held,
  };
  const act = (action: Action) => {
    if (composing.current) return;
    if (picker.panel) picker.close();
    history.resetCursor();
    if (action !== "stop" && prompt.trim() === "/clear") return armReset();
    ({ send: onSend, stop: onStop, queue: onQueue, steer: onSteer })[action]();
  };

  const placeholder = running
    ? canSteer
      ? zh
        ? "输入后续消息，Enter 加入队列 · ⌘/Ctrl↵ 实时插话"
        : "Follow-up: Enter to queue · ⌘/Ctrl↵ to steer"
      : zh
        ? "输入后续消息，Enter 加入队列"
        : "Enter a follow-up to queue"
    : zh
      ? "发消息，@ 引用文件或节点，/ 命令"
      : "Message, @ reference or / commands";

  return (
      <div className={"chat-column desk-compose" + (compact ? "" : " pb-5")}>
        <input
          ref={fileInput}
          type="file"
          multiple
          className="sr-only"
          aria-label={zh ? "上传附件" : "Upload attachments"}
          onChange={(e) => {
            const picked = e.target.files;
            if (picked?.length) void uploads.uploadFiles(picked);
            e.target.value = "";
          }}
        />
        <div
          className="chat-box"
          ref={picker.card}
          onKeyDown={(e) => {
            if (e.key !== "Escape" || e.defaultPrevented || composing.current || isImeComposing(e)) {
              return;
            }
            if (secret && !picker.panel) { e.preventDefault(); hold(""); return; }
            if (editing && !picker.panel) { e.preventDefault(); if (!saving) endEdit(editing); return; }
            if (!picker.panel && !running) return;
            e.preventDefault();
            e.stopPropagation();
            if (picker.panel) picker.close();
            else if (!e.repeat) onStop();
          }}
        >
          <ComposerAutocompleteMenu menu={menu} />
          <PaneDrop card={picker.card} upload={uploads.uploadFiles} zh={zh} />
          <SelectionAddToChatPopover card={picker.card} sessionId={draftId} zh={zh} />
          {editing ? <div className="mc-draft-actions mc-edit-banner">
            <strong>{zh ? "正在编辑排队消息" : "Editing queued message"}</strong>
            <button disabled={saving} onClick={() => endEdit(editing)}>{zh ? "取消" : "Cancel"}</button>
            <button disabled={!!secret || saving || uploads.uploading || !prompt.trim()} onClick={() => void commitEdit()}>
              {zh ? "保存修改" : "Save changes"}
            </button>
          </div> : <DraftActions sid={sessionId} zh={zh} editor={() => picker.field.current} busy={uploads.uploading || !!secret} />}
          {secret && <div className="mc-draft-actions mc-secret" role="alert">
            {zh ? "检测到疑似密钥/Token，请确认是否继续发送" : "Possible API key or token. Confirm before sending."}
            <button onClick={() => { hold(""); picker.field.current?.view.focus(); }}>{zh ? "清除粘贴内容" : "Discard paste"}</button>
            <button onClick={() => {
              const editor = picker.field.current;
              if (!editor || composing.current) return;
              editor.commands.insertContent(plainContent(secret));
              hold("");
              editor.view.focus();
            }}>{zh ? "忽略并保留" : "Keep paste"}</button>
          </div>}
          <ReplyStrip sessionId={draftId} zh={zh} />
          <ComposerPillBar
            sessionId={draftId} editing={!!editing}
            canvasId={canvasId}
            prompt={prompt}
            notes={editing ? [] : notes}
            zh={zh}
            uploads={uploads}
            preview={preview} setPreview={setPreview}
            onStartPlanWithRefs={editing ? undefined : onStartPlanWithRefs}
          />
          <PromptEditor
            field={picker.field} composing={composing} prompt={prompt} zh={zh}
            canvasId={canvasId} sessionId={draftId} owner={sessionId} onSecret={hold} preview={setPreview}
            controls={menu.visible && !menu.manual ? menu.id : undefined}
            active={!menu.manual ? menu.active : undefined}
            placeholder={placeholder}
            onInput={editor => {
              history.resetCursor();
              menu.update(editor);
            }}
            onPaste={uploads.handlePaste}
            onKeyDown={(e, editor) => {
              if (menu.navigate(e)) return;
              const mod = e.metaKey || e.ctrlKey;
              if (mod && e.shiftKey) {
                const lower = e.key.toLowerCase();
                if (lower === "m") {
                  e.preventDefault();
                  picker.open("model");
                  return;
                }
                if (lower === "e" && hasEfforts) {
                  e.preventDefault();
                  picker.open("effort");
                  return;
                }
                if (lower === "a") {
                  e.preventDefault();
                  picker.open("permission");
                  return;
                }
                if (lower === "v") {
                  uploads.markRawPaste();
                  return;
                }
              }
              if (e.key === "Tab" && e.shiftKey && !mod && !e.altKey) {
                if (options.permissions.length > 1) {
                  e.preventDefault();
                  const idx = options.permissions.indexOf(options.permission);
                  const next = options.permissions[(idx + 1) % options.permissions.length];
                  options.onPermission(next);
                }
                return;
              }
              if ((e.key === "ArrowUp" || e.key === "ArrowDown") && !e.shiftKey && !mod && !e.altKey) {
                const { from, to } = editor.state.selection;
                const recalled = history.handleArrow(e.key, prompt, from - 1, to - 1);
                if (recalled !== null) {
                  e.preventDefault();
                  change(recalled);
                }
                return;
              }
              if (e.key !== "Enter" || e.shiftKey) return;
              e.preventDefault();
              if (editing) { if (!e.repeat) void commitEdit(); return; }
              if (running && mod && prompt.trimStart().startsWith("/")) return;
              const next = sendState({ ...input, cmdOrCtrlHeld: mod });
              if (!e.repeat && !next.disabled && next.action !== "stop") act(next.action);
            }}
          />
          <ComposerToolbar options={options} picker={picker}>
            {!editing && <ComposerPrimaryButton input={input} act={act} zh={zh} notes={!!notes.length} />}
          </ComposerToolbar>
          {notice}
        </div>
        <ComposerEnvBar
          picker={picker}
          canvasId={canvasId}
          sessionId={sessionId}
          location={options.location}
          zh={zh}
          running={running}
        />
      </div>
  );
}
