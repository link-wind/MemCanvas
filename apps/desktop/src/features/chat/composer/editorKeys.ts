import { useEffect } from "react";
import type { Editor } from "@tiptap/react";
import { plainContent } from "./editorDocument";

export const isField = (node: Element) => !!node.closest(
  'input,textarea,select,[contenteditable]:not([contenteditable=false]),[role=textbox],[role=combobox],[role=menu],[role=listbox]',
);

export function activePane(node: HTMLElement, event: KeyboardEvent) {
  if (event.defaultPrevented || event.isComposing || event.keyCode === 229 ||
      node.closest("[hidden],[inert],[aria-hidden=true]") ||
      document.querySelector('dialog[open],[role=dialog]:not([aria-hidden=true])')) return false;
  const pane = node.closest(".mc-chat-pane,.desk-pane");
  const target = event.target;
  if (target instanceof Element && target !== document.body && target !== document.documentElement)
    return pane ? pane.contains(target) : node.contains(target);
  return !pane || Array.from(document.querySelectorAll(".mc-chat-pane")).find(
    el => !el.closest("[hidden],[inert],[aria-hidden=true]") && el.querySelector(".mc-prompt")) === pane;
}

export function printable(event: KeyboardEvent) {
  return !event.metaKey && !event.ctrlKey && !event.altKey && event.key.length === 1 &&
    (!(event.target instanceof Element) || (!isField(event.target) &&
      !(event.key === " " && event.target.closest("button,a,[role=button]"))));
}

export function mountedView(editor: Editor | null) {
  if (!editor || editor.isDestroyed) return null;
  try {
    return editor.view.dom ? editor.view : null;
  } catch {
    return null;
  }
}

export function useEditorKeys(editor: Editor | null) {
  useEffect(() => {
    if (!editor || editor.isDestroyed) return;
    let cleanup: (() => void) | undefined;
    function attach() {
      if (cleanup) return;
      const view = mountedView(editor);
      if (!editor || !view) return;
      const element = view.dom;
      function type(e: KeyboardEvent) {
        const live = mountedView(editor);
        if (!editor || !live || !printable(e) || !activePane(element, e)) return;
        e.preventDefault();
        live.focus();
        editor.commands.insertContent(plainContent(e.key));
      }
      let timer: number | undefined;
      function reset() {
        clearTimeout(timer);
        delete element.dataset.idleCaret;
        if (document.activeElement === element)
          timer = window.setTimeout(() => { element.dataset.idleCaret = "true"; }, 15000);
      }
      const activity = ["focus", "blur", "input", "keydown", "pointerdown", "compositionstart"];
      activity.forEach(name => element.addEventListener(name, reset));
      editor.on("selectionUpdate", reset);
      reset();
      window.addEventListener("keydown", type);
      cleanup = () => {
        clearTimeout(timer);
        activity.forEach(name => element.removeEventListener(name, reset));
        editor.off("selectionUpdate", reset);
        window.removeEventListener("keydown", type);
      };
    }
    attach();
    if (!cleanup) editor.on("mount", attach);
    return () => {
      editor.off("mount", attach);
      cleanup?.();
    };
  }, [editor]);
}

export function suspiciousPaste(text: string) {
  return /(?:sk-(?:ant-)?|ghp_|github_pat_|AIza|AKIA|xox[bp]-)[a-zA-Z0-9_-]{8,}/.test(text);
}
