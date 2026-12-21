import type { KeyboardEvent as ReactKeyboardEvent } from "react";

/**
 * Returns true while a CJK/IME composition session is active, including the
 * macOS WKWebView `keyCode === 229` quirk where `isComposing` can lag.
 */
export function isImeComposing(
  event: Pick<KeyboardEvent, "isComposing" | "keyCode"> | ReactKeyboardEvent
): boolean {
  const native = "nativeEvent" in event ? event.nativeEvent : event;
  return Boolean(native.isComposing || native.keyCode === 229);
}

/**
 * Returns true if the event target is inside an editable form field.
 */
export function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  const tag = target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
}

/**
 * Returns true when settings, a dialog or a menu owns keyboard input.
 */
export function hasOpenModalOrMenu(): boolean {
  if (typeof document === "undefined") return false;
  return Boolean(
    document.querySelector(".prefs-layout, dialog[open], .mc-popover-menu, [role='menu'][data-open], [role='listbox'][data-open]")
  );
}
