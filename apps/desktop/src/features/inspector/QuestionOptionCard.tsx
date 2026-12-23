import { useQuestionKeys, type QuestionSelection } from "./useQuestionKeys";
import { Check, CheckSquare, Circle, HelpCircle, Square } from "lucide-react";
import { useEffect, useState } from "react";

import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { reportError } from "../agents/dispatch";
import type { ComposerAttachmentRef, AgentQuestionItem, PendingQuestionItem } from "../../api/types";
import { Badge, Button, cn, Input, isImeComposing } from "../../components/ui";
import type { Locale } from "../../i18n/translations";

interface QuestionOptionCardProps {
  pending: PendingQuestionItem;
  canvasId?: string;
  sessionId?: string;
  locale: Locale;
  onSubmit: (
    answers: Array<{ question: string; selected: string[]; other_text?: string }>,
    skipped?: boolean,
    attachments?: ComposerAttachmentRef[]
  ) => Promise<void>;
}

function cleanOptionLabel(label: string): { text: string; isRecommended: boolean } {
  const recPattern = /^\s*(?:\(Recommended\)|（推荐）|\[推荐\])\s*/i;
  const trailingPattern = /\s*(?:\(Recommended\)|（推荐）|\[推荐\])\s*$/i;
  if (recPattern.test(label)) {
    return { text: label.replace(recPattern, "").trim(), isRecommended: true };
  }
  if (trailingPattern.test(label)) {
    return { text: label.replace(trailingPattern, "").trim(), isRecommended: true };
  }
  return { text: label, isRecommended: false };
}

export function QuestionOptionCard({ canvasId, sessionId, pending, locale, onSubmit }: QuestionOptionCardProps) {
  const questions: AgentQuestionItem[] =
    pending.questions.length > 0
      ? pending.questions
      : [
          {
            question: locale === "zh" ? "请选择下一步方向" : "Choose how to proceed",
            options: [{ label: locale === "zh" ? "按推荐方案继续" : "Use recommended default" }],
          },
        ];

  const [selections, setSelections] = useState<Record<number, QuestionSelection>>({});
  const client = useWorkspaceStore(s => s.client);
  const [attachments, setAttachments] = useState<ComposerAttachmentRef[]>([]);
  const [uploading, setUploading] = useState(false);
  async function attach(files: File[]) {
    if (!client || !canvasId || uploading) return;
    setUploading(true);
    try {
      for (const file of files) {
        const { id, name, size_bytes, kind, media_type } = await client.uploadComposerAttachment(canvasId, file);
        if (client !== useWorkspaceStore.getState().client) return;
        setAttachments(prev => [...prev, { id, name, size_bytes, kind, media_type }]);
      }
    } catch (error) {
      reportError(error);
    } finally {
      setUploading(false);
    }
  }
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    const initial: Record<number, QuestionSelection> = {};
    questions.forEach((q, idx) => {
      const firstRec = q.options.find(
        (o) => o.recommended || cleanOptionLabel(o.label).isRecommended
      );
      initial[idx] = {
        selected: firstRec ? [firstRec.label] : [],
        useOther: !q.options.length,
        otherText: "",
      };
    });
    setSelections(initial);
  }, [pending.question_id]);

  const toggleOption = (qIdx: number, label: string, multi: boolean) => {
    if (!multi) keys.advance(qIdx);
    setSelections((prev) => {
      const cur = prev[qIdx] ?? { selected: [], useOther: false, otherText: "" };
      if (multi) {
        const exists = cur.selected.includes(label);
        return {
          ...prev,
          [qIdx]: {
            ...cur,
            selected: exists ? cur.selected.filter((x) => x !== label) : [...cur.selected, label],
          },
        };
      }
      return {
        ...prev,
        [qIdx]: {
          ...cur,
          selected: [label],
          useOther: false,
        },
      };
    });
  };

  const keys = useQuestionKeys(sessionId, questions, selections, toggleOption);
  const toggleOther = (qIdx: number, multi: boolean) => {
    keys.preserve(qIdx);
    setSelections((prev) => {
      const cur = prev[qIdx] ?? { selected: [], useOther: false, otherText: "" };
      const nextUse = !cur.useOther;
      return {
        ...prev,
        [qIdx]: {
          ...cur,
          selected: multi ? cur.selected : nextUse ? [] : cur.selected,
          useOther: nextUse,
        },
      };
    });
  };

  const hasAnyAnswer = attachments.length > 0 || questions.some((_, idx) => {
    const sel = selections[idx];
    if (!sel) return false;
    return sel.selected.length > 0 || (sel.useOther && sel.otherText.trim().length > 0);
  });

  const handleSubmit = async () => {
    if (uploading || submitting || !hasAnyAnswer) return;
    setSubmitting(true);
    try {
      const payload = questions.map((q, idx) => {
        const sel = selections[idx] ?? { selected: [], useOther: false, otherText: "" };
        const other = sel.useOther ? sel.otherText.trim() : "";
        return {
          question: q.question,
          selected: sel.selected,
          ...(other ? { other_text: other } : {}),
        };
      });
      keys.submitted.current = true;
      if (attachments.length) await onSubmit(payload, false, attachments);
      else await onSubmit(payload, false);
    } finally {
      setSubmitting(false);
    }
  };

  const handleSkip = async () => {
    if (submitting) return;
    setSubmitting(true);
    try {
      keys.preserveAll();
      await onSubmit([], true);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      ref={keys.root} role="region"
      aria-label={locale === "zh" ? "Agent 选项确认" : "Agent question options"}
      className="shrink-0 border-t border-info-border bg-info-surface-soft"
    >
      {/* Fixed Header */}
      <div className="flex items-center justify-between gap-2 border-b border-info-divider px-4 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <HelpCircle size={15} className="shrink-0 text-accent-link" aria-hidden="true" />
          <span className="truncate text-[13.5px] font-semibold text-ink-primary">
            {locale === "zh" ? "需要你的选择" : "Input needed"}
          </span>
          {questions.length > 1 && (
            <Badge tone="evidence">{questions.length} 题</Badge>
          )}
        </div>
        <span className="shrink-0 text-xs text-ink-muted">
          {locale === "zh" ? "点选后继续" : "Pick to continue"}
        </span>
      </div>

      {/* Scrollable Option Cards (bounded height so footer is ALWAYS visible) */}
      <div className="max-h-[min(40dvh,280px)] space-y-4 overflow-y-auto px-4 py-3">
        {questions.map((q, qIdx) => {
          const sel = selections[qIdx] ?? { selected: [], useOther: false, otherText: "" };
          const multi = Boolean(q.multi_select);
          return (
            <div key={qIdx} className="space-y-2" tabIndex={-1} data-choice={qIdx}
              onFocus={() => keys.focus(qIdx)} data-active={keys.active === qIdx}>
              <div className="flex items-start justify-between gap-2">
                <p className="m-0 text-[13.5px] font-semibold leading-snug text-ink-primary">
                  {questions.length > 1 ? `${qIdx + 1}. ` : ""}
                  {q.question}
                </p>
                {multi && (
                  <span className="shrink-0 rounded-sm bg-surface px-1.5 py-0.5 text-xs text-ink-muted border border-border-subtle">
                    {locale === "zh" ? "可多选" : "Multi"}
                  </span>
                )}
              </div>

              <div className="space-y-1.5">
                {q.options.map((opt, oIdx) => {
                  const isChecked = sel.selected.includes(opt.label);
                  const { text, isRecommended } = cleanOptionLabel(opt.label);
                  const showRec = Boolean(opt.recommended) || isRecommended;
                  return (
                    <button
                      key={oIdx}
                      type="button"
                      aria-keyshortcuts={oIdx < 9 ? String(oIdx + 1) + " Alt+" + (oIdx + 1) : undefined}
                      aria-pressed={isChecked}
                      onClick={() => toggleOption(qIdx, opt.label, multi)}
                      className={cn(
                        "flex w-full items-start gap-2.5 rounded-md border px-3 py-2 text-left transition-colors cursor-pointer",
                        isChecked
                          ? "border-accent-link bg-surface shadow-xs"
                          : "border-border-subtle bg-surface/80 hover:border-border-strong hover:bg-surface"
                      )}
                    >
                      <span className="mt-0.5 shrink-0 text-accent-link" aria-hidden="true">
                        {multi ? (
                          isChecked ? (
                            <CheckSquare size={15} />
                          ) : (
                            <Square size={15} className="text-icon-muted" />
                          )
                        ) : isChecked ? (
                          <span className="flex h-4 w-4 items-center justify-center rounded-full bg-accent-link text-accent-primary-ink">
                            <Check size={11} strokeWidth={3} />
                          </span>
                        ) : (
                          <Circle size={15} className="text-icon-muted" />
                        )}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-center gap-1.5">
                          <span className="text-[13.5px] font-medium leading-snug text-ink-primary">
                            {text}
                          </span>
                          {showRec && (
                            <Badge tone="evidence" className="text-xs">
                              {locale === "zh" ? "推荐" : "Recommended"}
                            </Badge>
                          )}
                        </span>
                        {opt.description && (
                          <span className="mt-0.5 block text-xs leading-snug text-ink-muted">
                            {opt.description}
                          </span>
                        )}
                      </span>
                    </button>
                  );
                })}

                {/* Built-in Other / Custom option */}
                <div
                  className={cn(
                    "rounded-md border px-3 py-2 transition-colors",
                    sel.useOther
                      ? "border-accent-link bg-surface shadow-xs"
                      : "border-dashed border-border-default bg-surface/60 hover:border-border-strong"
                  )}
                >
                  <button
                    type="button"
                    aria-pressed={sel.useOther}
                    onClick={() => toggleOther(qIdx, multi)}
                    className="flex w-full items-center gap-2.5 text-left text-[13px] font-medium text-ink-secondary hover:text-ink-primary cursor-pointer"
                  >
                    <span className="shrink-0 text-accent-link" aria-hidden="true">
                      {sel.useOther ? (
                        <span className="flex h-4 w-4 items-center justify-center rounded-full bg-accent-link text-accent-primary-ink">
                          <Check size={11} strokeWidth={3} />
                        </span>
                      ) : (
                        <Circle size={15} className="text-icon-muted" />
                      )}
                    </span>
                    <span>{locale === "zh" ? "其他（自定义补充）" : "Other (custom input)"}</span>
                  </button>
                  {sel.useOther && (
                    <Input
                      autoFocus
                      fieldSize="sm"
                      value={sel.otherText}
                      onChange={(e) =>
                        setSelections((prev) => ({
                          ...prev,
                          [qIdx]: {
                            ...(prev[qIdx] ?? { selected: [], useOther: true, otherText: "" }),
                            useOther: true,
                            otherText: e.target.value,
                          },
                        }))
                      }
                      onKeyDown={(e) => {
                        if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && !isImeComposing(e)) {
                          e.preventDefault();
                          void handleSubmit();
                        }
                      }}
                      placeholder={locale === "zh" ? "输入你的偏好或要求..." : "Type your preference..."}
                      className="mt-2"
                    />
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {canvasId && <div className="flex flex-wrap items-center gap-2 px-4 pb-2 text-xs">
        <label className="cursor-pointer rounded-md px-1 py-1 text-accent-link focus-within:ring-1">
          <input type="file" multiple className="sr-only" disabled={uploading || submitting}
            onChange={e => { void attach(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
          {uploading ? (locale === "zh" ? "上传中…" : "Uploading…") :
            (locale === "zh" ? "+ 附带截图/文件" : "+ Attach image/file")}
        </label>
        {attachments.map(a => <button type="button" key={a.id} className="mc-ref-chip min-w-0 px-2 py-1"
          aria-label={(locale === "zh" ? "移除附件 " : "Remove attachment ") + a.name}
          onClick={() => setAttachments(prev => prev.filter(item => item.id !== a.id))}>
          <span className="truncate">{a.name}</span> ×
        </button>)}
      </div>}
      {/* Fixed Action Footer */}
      <div className="flex items-center justify-between gap-2 border-t border-info-divider bg-surface px-4 py-2.5">
        <Button
          variant="ghost"
          size="sm"
          disabled={submitting}
          onClick={() => void handleSkip()}
        >
          {locale === "zh" ? "跳过，由 Agent 决定" : "Skip"}
        </Button>
        <Button
          variant="primary"
          size="sm"
          disabled={uploading || submitting || !hasAnyAnswer}
          onClick={() => void handleSubmit()}
        >
          {locale === "zh" ? "提交选择" : "Submit"}
        </Button>
      </div>
    </div>
  );
}
