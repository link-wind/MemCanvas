import { Paperclip } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { isImeComposing } from "../../../components/ui";
import { useAgentThreadsStore as store } from "../../../stores/useAgentThreadsStore";
import type { DiffNote } from "../diffNotes";
import { ComposerAutocompleteMenu, useAutocomplete } from "./ComposerAutocompleteMenu";
import { ComposerEnvBar } from "./ComposerEnvBar";
import { ComposerPillBar } from "./ComposerPillBar";
import { ComposerPrimaryButton } from "./ComposerPrimaryButton";
import { ComposerToolbar, type ToolbarOptions } from "./ComposerToolbar";
import { sendState, type Action } from "./sendState";
import { useComposerMediaStore } from "./useComposerMediaStore";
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

export function ComposerCard({
  options,
  canvasId,
  compact,
  prompt,
  notes,
  hasDraft,
  canSteer,
  disabled,
  steerDisabled,
  notice,
  onStartPlanWithRefs,
  onSend,
  onStop,
  onSteer,
  onQueue,
}: Props) {
  const { sessionId, zh, running } = options;
  const picker = usePickerFocusReturn();
  const entry = useAgentCatalogEntry(options.executor);
  const hasEfforts = options.supportsModel && !!resolveModel(entry, options.model)?.efforts.length;
  const { panel, close } = picker;
  useEffect(() => {
    if (panel === "effort" && !hasEfforts) close();
  }, [panel, hasEfforts, close]);
  const fileInput = useRef<HTMLInputElement>(null);
  const composing = useRef(false);
  const [held, setHeld] = useState(false);

  const change = (value: string) => store.getState().setDraft(sessionId, value);
  const uploads = useComposerUploads(sessionId, canvasId, zh);
  const history = usePromptHistory(sessionId);

  const clearDraft = () => {
    change("");
    useComposerMediaStore.getState().clearSession(sessionId);
    store.getState().editNotes(sessionId, (prev) => prev.filter((n) => !n.attached));
    history.resetCursor();
  };

  const menu = useAutocomplete(
    picker,
    sessionId,
    canvasId,
    zh,
    prompt,
    change,
    () => fileInput.current?.click(),
    clearDraft,
  );

  const input = {
    running,
    hasDraft,
    canSteer,
    disabled,
    steerDisabled,
    cmdOrCtrlHeld: held,
  };
  const act = (action: Action) => {
    if (composing.current) return;
    if (picker.panel) picker.close();
    history.resetCursor();
    ({ send: onSend, stop: onStop, queue: onQueue, steer: onSteer })[action]();
  };

  useEffect(() => {
    if (!running || !canSteer) return;
    const preview = (e: KeyboardEvent) => setHeld(e.metaKey || e.ctrlKey);
    const reset = () => setHeld(false);
    window.addEventListener("keydown", preview);
    window.addEventListener("keyup", preview);
    window.addEventListener("blur", reset);
    return () => {
      window.removeEventListener("keydown", preview);
      window.removeEventListener("keyup", preview);
      window.removeEventListener("blur", reset);
      reset();
    };
  }, [running, canSteer]);

  useLayoutEffect(() => {
    const field = picker.field.current;
    if (!field) return;
    field.style.height = "auto";
    field.style.height = field.scrollHeight + "px";
  }, [prompt, picker.field]);

  const placeholder = running
    ? canSteer
      ? zh
        ? "输入后续消息，Enter 加入队列 · ⌘/Ctrl↵ 实时插话"
        : "Follow-up: Enter to queue · ⌘/Ctrl↵ to steer"
      : zh
        ? "输入后续消息，Enter 加入队列"
        : "Enter a follow-up to queue"
    : zh
      ? "发消息，@ 引用文件或节点，/ 打开命令"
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
        className={"chat-box" + (uploads.dragging ? " is-dragging" : "")}
        ref={picker.card}
        onDragEnter={uploads.handleDragEnter}
        onDragOver={uploads.handleDragOver}
        onDragLeave={uploads.handleDragLeave}
        onDrop={uploads.handleDrop}
        onKeyDown={(e) => {
          if (e.key !== "Escape" || e.defaultPrevented || composing.current || isImeComposing(e)) {
            return;
          }
          if (!picker.panel && !running) return;
          e.preventDefault();
          e.stopPropagation();
          if (picker.panel) picker.close();
          else if (!e.repeat) onStop();
        }}
      >
        <ComposerAutocompleteMenu menu={menu} />
        {uploads.dragging && (
          <div className="mc-drop-overlay" aria-hidden="true">
            <Paperclip size={16} />
            <span>{zh ? "松开以添加图片或文件附件" : "Drop images or files to attach"}</span>
          </div>
        )}
        <ComposerPillBar
          sessionId={sessionId}
          canvasId={canvasId}
          prompt={prompt}
          notes={notes}
          zh={zh}
          uploading={uploads.uploading}
          onStartPlanWithRefs={onStartPlanWithRefs}
        />
        <textarea
          ref={picker.field}
          aria-label={zh ? "任务描述" : "Message"}
          rows={compact ? 2 : 3}
          aria-controls={menu.visible && !menu.manual ? menu.id : undefined}
          aria-activedescendant={!menu.manual ? menu.active : undefined}
          placeholder={placeholder}
          value={prompt}
          onChange={(e) => {
            history.resetCursor();
            change(e.target.value);
            menu.update(e.target);
          }}
          onPaste={uploads.handlePaste}
          onCompositionStart={() => {
            composing.current = true;
          }}
          onCompositionEnd={() => {
            composing.current = false;
          }}
          onKeyDown={(e) => {
            if (composing.current || isImeComposing(e) || menu.navigate(e)) return;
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
              const field = e.currentTarget;
              const recalled = history.handleArrow(
                e.key,
                field.value,
                field.selectionStart,
                field.selectionEnd,
              );
              if (recalled !== null) {
                e.preventDefault();
                change(recalled);
                requestAnimationFrame(() => {
                  picker.field.current?.setSelectionRange(recalled.length, recalled.length);
                });
              }
              return;
            }
            if (e.key !== "Enter" || e.shiftKey) return;
            e.preventDefault();
            if (running && mod && prompt.trimStart().startsWith("/")) return;
            const next = sendState({ ...input, cmdOrCtrlHeld: mod });
            if (!e.repeat && !next.disabled && next.action !== "stop") act(next.action);
          }}
        />
        <ComposerToolbar options={options} picker={picker}>
          <ComposerPrimaryButton input={input} act={act} zh={zh} notes={!!notes.length} />
        </ComposerToolbar>
        {notice}
      </div>
      <ComposerEnvBar
        sessionId={sessionId}
        location={options.location}
        zh={zh}
        running={running}
      />
    </div>
  );
}
