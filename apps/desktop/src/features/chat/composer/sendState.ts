export interface SendInput {
  running: boolean;
  hasDraft: boolean;
  canSteer: boolean;
  cmdOrCtrlHeld: boolean;
  disabled: boolean;
  steerDisabled: boolean;
}

export type Action = "send" | "stop" | "queue" | "steer";

export function sendState(input: SendInput): { action: Action; disabled: boolean } {
  if (!input.running) return { action: "send", disabled: input.disabled || !input.hasDraft };
  if (!input.hasDraft) return { action: "stop", disabled: false };
  if (input.canSteer && input.cmdOrCtrlHeld) return { action: "steer", disabled: input.steerDisabled };
  return { action: "queue", disabled: input.disabled };
}
