import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { isImeComposing } from "../../../components/ui";
import { useAgentThreadsStore as store } from "../../../stores/useAgentThreadsStore";
import type { DiffNote } from "../diffNotes";
import { ComposerAutocompleteMenu, useAutocomplete } from "./ComposerAutocompleteMenu";
import { ComposerPrimaryButton } from "./ComposerPrimaryButton";
import { ComposerToolbar, type ToolbarOptions } from "./ComposerToolbar";
import { sendState, type Action } from "./sendState";
import { usePickerFocusReturn } from "./usePickerFocusReturn";
import "../chat-tokens.css";
import "./composer.css";

type Props = {
  options: ToolbarOptions;
  canvasId: string;
  compact: boolean;
  prompt: string;
  notes: DiffNote[];
  canSteer: boolean;
  disabled: boolean;
  steerDisabled: boolean;
  notice?: ReactNode;
  onSend: () => void;
  onStop: () => void;
  onSteer: () => void;
  onQueue: () => void;
};

export function ComposerCard({ options, canvasId, compact, prompt, notes, canSteer, disabled,
  steerDisabled, notice, onSend, onStop, onSteer, onQueue }: Props) {
  const { sessionId, zh, running } = options;
  const picker = usePickerFocusReturn();
  const composing = useRef(false);
  const [held, setHeld] = useState(false);
  const change = (value: string) => store.getState().setDraft(sessionId, value);
  const menu = useAutocomplete(picker, canvasId, zh, prompt, change);
  const input = { running, hasDraft: !!prompt.trim() || !!notes.length, canSteer, disabled,
    steerDisabled, cmdOrCtrlHeld: held };
  const act = (action: Action) => {
    if (composing.current) return;
    if (picker.panel) picker.close();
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

  return <div className={"chat-column desk-compose" + (compact ? "" : " pb-5")}>
    <div className="chat-box" ref={picker.card} onKeyDown={e => {
      if (e.key !== "Escape" || e.defaultPrevented || composing.current || isImeComposing(e)) return;
      if (!picker.panel && !running) return;
      e.preventDefault();
      e.stopPropagation();
      if (picker.panel) picker.close();
      else if (!e.repeat) onStop();
    }}>
      <ComposerAutocompleteMenu menu={menu} />
      {!!notes.length && <div className="chat-notes">
        {notes.map(n => <button type="button" key={n.id} title={n.comment} className="chat-secondary"
          onClick={() => store.getState().editNotes(sessionId, prev => prev.filter(v => v.id !== n.id))}>
          {n.path}:{n.line} ×
        </button>)}
      </div>}
      <textarea ref={picker.field} aria-label={zh ? "任务描述" : "Message"} rows={compact ? 2 : 3}
        aria-controls={menu.visible && !menu.manual ? menu.id : undefined}
        aria-activedescendant={!menu.manual ? menu.active : undefined}
        placeholder={running ? (zh ? "输入后续消息，Enter 加入队列" : "Enter a follow-up to queue")
          : (zh ? "发消息，@ 引用文件或节点，/ 打开命令" : "Message, @ reference or / commands")}
        value={prompt} onChange={e => { change(e.target.value); menu.update(e.target); }}
        onCompositionStart={() => { composing.current = true; }}
        onCompositionEnd={() => { composing.current = false; }}
        onKeyDown={e => {
          if (composing.current || isImeComposing(e) || menu.navigate(e)) return;
          if (e.key !== "Enter" || e.shiftKey) return;
          e.preventDefault();
          const next = sendState({ ...input, cmdOrCtrlHeld: e.metaKey || e.ctrlKey });
          if (!e.repeat && !next.disabled && next.action !== "stop") act(next.action);
        }} />
      <ComposerToolbar options={options} picker={picker}>
        <ComposerPrimaryButton input={input} act={act} zh={zh} notes={!!notes.length} />
      </ComposerToolbar>
      {running && canSteer && sendState(input).action !== "steer" && (
        <div className="mc-status">
          <button className="chat-secondary" disabled={steerDisabled} title="⌘ / Ctrl + Enter"
            onMouseDown={e => e.preventDefault()} onClick={() => act("steer")}>
            {zh ? "补充指令" : "Send follow-up"} <kbd aria-hidden>⌘ / Ctrl ↵</kbd>
          </button>
        </div>
      )}
      {notice}
    </div>
  </div>;
}
