import { useLayoutEffect, useRef } from "react";
import { Tooltip } from "../../../components/ui";
import { ArrowUp, CornerDownRight, ListEnd, Square } from "lucide-react";
import { sendState, type Action, type SendInput } from "./sendState";

export function ComposerPrimaryButton({
  input,
  act,
  zh,
  notes,
}: {
  input: SendInput;
  act: (action: Action) => void;
  zh: boolean;
  notes: boolean;
}) {
  const { action, disabled } = sendState(input);
  const prev = useRef(action);
  const landed = useRef(0);
  useLayoutEffect(() => {
    if (action === "stop" && prev.current === "send") landed.current = Date.now();
    prev.current = action;
  }, [action]);
  const Icon = { send: ArrowUp, stop: Square, queue: ListEnd, steer: CornerDownRight }[action];
  const label = {
    send: notes ? (zh ? "发送全部批注" : "Send all notes") : zh ? "运行" : "Run",
    stop: zh ? "停止" : "Stop",
    queue: zh ? "加入队列" : "Queue",
    steer: zh ? "补充指令" : "Send follow-up",
  }[action];
  const hint = disabled
    ? !input.hasDraft
      ? zh
        ? "请先输入消息或添加附件"
        : "Add a message or attachment"
      : zh
        ? "当前会话暂不可发送"
        : "Sending unavailable in this session"
    : action === "steer" || (action === "queue" && input.canSteer)
      ? label + (zh ? " · ⌘/Ctrl↵ 实时插话" : " · ⌘/Ctrl↵ to steer")
      : label + (action === "stop" ? " · Esc" : " · ↵");
  return (
    <Tooltip content={hint}>
      <span className="mc-primary-wrap">
        <button
          type="button"
          className="chat-primary chat-send"
          data-action={action}
          aria-label={label}
          aria-description={hint}
          disabled={disabled}
          onMouseDown={(e) => e.preventDefault()}
          onClick={(e) => {
            if (e.detail > 1 || (action === "stop" && e.detail > 0 && Date.now() - landed.current < 500)) return;
            const next = sendState({ ...input, cmdOrCtrlHeld: input.cmdOrCtrlHeld || e.metaKey || e.ctrlKey });
            if (!next.disabled) {
              if (next.action !== "stop") landed.current = Date.now();
              act(next.action);
            }
          }}
        >
          <Icon size={action === "stop" ? 12 : 17} fill={action === "stop" ? "currentColor" : "none"} />
        </button>
      </span>
    </Tooltip>
  );
}
