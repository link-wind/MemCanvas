import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useContext, useEffect, useRef, useState } from "react";
import { DockCollapsed } from "../chat/useDockGuard";
import { activePane, isField } from "../chat/composer/editorKeys";
import { recoverAnswer } from "../chat/composer/DraftActions";
import type { AgentQuestionItem } from "../../api/types";

export interface QuestionSelection {
  selected: string[];
  useOther: boolean;
  otherText: string;
}

export function useQuestionKeys(sid: string | undefined, questions: AgentQuestionItem[],
  selections: Record<number, QuestionSelection>, pick: (i: number, label: string, multi: boolean) => void) {
  const owner = useRef(useWorkspaceStore.getState().client);
  const root = useRef<HTMLDivElement>(null);
  const collapsed = useContext(DockCollapsed);
  const [active, setActive] = useState(0);
  const timer = useRef<number | undefined>(undefined);
  const latest = useRef(selections);
  latest.current = selections;
  const submitted = useRef(false);
  const moved = useRef(new Map<number, string>());

  function preserve(i: number) {
    const sel = latest.current[i];
    if (!sid || !sel?.useOther || !sel.otherText.trim() || moved.current.get(i) === sel.otherText) return;
    moved.current.set(i, sel.otherText);
    recoverAnswer(sid, sel.otherText);
  }
  function preserveAll() {
    if (owner.current === useWorkspaceStore.getState().client && !submitted.current) questions.forEach((_, i) => preserve(i));
  }
  useEffect(() => {
    if (collapsed) preserveAll();
  }, [collapsed]);
  useEffect(() => () => {
    clearTimeout(timer.current);
    preserveAll();
  }, [sid]);

  function focus(i: number) {
    clearTimeout(timer.current);
    setActive(i);
  }
  function advance(i: number) {
    if (collapsed === null) return;
    focus(i);
    preserve(i);
    timer.current = window.setTimeout(() => {
      for (let j = 1; j < questions.length; j++) {
        const next = (i + j) % questions.length;
        const selection = latest.current[next];
        if (selection?.selected.length || (selection?.useOther && selection.otherText.trim())) continue;
        const row = root.current?.querySelector<HTMLElement>('[data-choice="' + next + '"]');
        row?.focus({ preventScroll: true });
        row?.scrollIntoView?.({ block: "nearest" });
        break;
      }
    }, 200);
  }
  useDigitChoice(root, collapsed === false, questions[active], label =>
    pick(active, label, !!questions[active].multi_select));
  return { root, active, advance, focus, preserve, preserveAll, submitted };
}

export function useDigitChoice(root: React.RefObject<HTMLElement | null>, enabled: boolean,
  question: AgentQuestionItem | undefined, pick: (label: string) => void) {
  useEffect(() => {
    if (!enabled) return;
    const key = (e: KeyboardEvent) => {
      if (!root.current || !activePane(root.current, e) || e.ctrlKey || e.metaKey || e.shiftKey || e.repeat) return;
      if (!e.altKey && e.target instanceof Element && isField(e.target)) return;
      const number = e.altKey && /^Digit[1-9]$/.test(e.code) ? e.code.slice(-1) : e.key;

      const option = /^[1-9]$/.test(number) && question?.options[Number(number) - 1];
      if (option) {
        e.preventDefault();
        pick(option.label);
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  });
}
