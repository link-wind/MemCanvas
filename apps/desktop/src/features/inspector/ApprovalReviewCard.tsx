import { useContext, useEffect, useRef } from "react";
import { DockCollapsed } from "../chat/useDockGuard";
import { activePane, printable } from "../chat/composer/editorKeys";
import { Check, CheckCheck, Maximize2, Pencil, RotateCcw, ShieldAlert, X } from "lucide-react";
import { Button, cn, Dialog, Input, isImeComposing } from "../../components/ui";
import { useApprovalReview } from "./useApprovalReview";
import { ApprovalBody } from "./ApprovalBody";

export function ApprovalReviewCard(props: Parameters<typeof useApprovalReview>[0]) {
  const model = useApprovalReview(props);
  const {
    locale, showJson, setShowJson, expandedReview, setExpandedReview, rejectOpen, setRejectOpen,
    rejectReason, setRejectReason, submitting, editedCount, resetAllEdits, handleReviseWithEdits,
    driverApproval, localNote, noteLabel, handleAction, headerInfo,
  } = model;
  const root = useRef<HTMLDivElement>(null);
  const docked = useContext(DockCollapsed) === false;
  useEffect(() => {
    if (!docked || submitting || expandedReview) return;
    const type = (event: KeyboardEvent) => {
      if (!root.current || !activePane(root.current, event) || !printable(event)) return;
      event.preventDefault();
      setRejectOpen(true);
      setRejectReason(value => (value + event.key).slice(0, 2000));
      root.current.querySelector<HTMLInputElement>(".mc-feedback input")?.focus();
    };
    window.addEventListener("keydown", type, true);
    return () => window.removeEventListener("keydown", type, true);
  }, [docked, submitting, expandedReview, setRejectOpen, setRejectReason]);
  return (
    <div
      ref={root} role="region"
      aria-label={locale === "zh" ? "写入审批确认" : "Write approval review"}
      className="shrink-0 border-t border-warning-border bg-warning-bg-soft"
    >
      {/* Fixed Header */}
      <div className="flex items-center justify-between gap-2 border-b border-warning-border/60 px-4 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <ShieldAlert size={15} className="shrink-0 text-warning-ink" aria-hidden="true" />
          <div className="min-w-0">
            <div className="truncate text-[13.5px] font-semibold text-ink-primary">
              {headerInfo.title}
            </div>
            {headerInfo.subtitle && (
              <div className="truncate text-xs text-ink-muted">{headerInfo.subtitle}</div>
            )}
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {editedCount > 0 && (
            <button
              type="button"
              onClick={resetAllEdits}
              title={locale === "zh" ? "重置人工微调" : "Reset edits"}
              className="inline-flex items-center gap-1 rounded-sm border border-accent-link/40 bg-surface-active px-1.5 py-0.5 text-[11px] font-medium text-accent-link hover:brightness-95 cursor-pointer"
            >
              <RotateCcw size={11} aria-hidden="true" />
              <span>{locale === "zh" ? `已微调 ${editedCount}` : `${editedCount} edited`}</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => setExpandedReview(true)}
            title={locale === "zh" ? "在宽窗口中展开审阅" : "Expand review dialog"}
            aria-label={locale === "zh" ? "展开审阅" : "Expand review"}
            className="inline-flex items-center gap-1 rounded-sm border border-transparent px-1.5 py-0.5 text-xs text-ink-muted transition-colors hover:border-border-subtle hover:bg-surface hover:text-ink-primary cursor-pointer"
          >
            <Maximize2 size={12} aria-hidden="true" />
            <span>{locale === "zh" ? "展开" : "Expand"}</span>
          </button>
          <button
            type="button"
            onClick={() => setShowJson((v) => !v)}
            className={cn(
              "shrink-0 rounded-sm border px-2 py-0.5 font-mono text-xs transition-colors cursor-pointer",
              showJson
                ? "border-border-strong bg-surface text-ink-primary"
                : "border-transparent text-ink-muted hover:border-border-subtle hover:bg-surface hover:text-ink-primary"
            )}
          >
            JSON
          </button>
        </div>
      </div>

      {/* Bounded Scrollable Preview Area */}
      <div className="max-h-[min(36dvh,230px)] overflow-y-auto px-4 py-2.5">{<ApprovalBody {...model} />}</div>

      {/* Optional inline reject reason box */}
      {(rejectOpen || docked) && (
        <div className="mc-feedback flex flex-wrap items-center gap-1.5 border-t border-warning-border/50 bg-surface px-4 py-2">
          <span className="w-full text-xs text-ink-muted">{noteLabel}</span>
          <Input
            autoFocus={!docked}
            onFocus={() => setRejectOpen(true)}
            fieldSize="sm"
            value={rejectReason}
            onChange={(e) => setRejectReason(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !isImeComposing(e) && !submitting) {
                e.preventDefault();
                void handleAction(false);
              }
            }}
            maxLength={2000}
            aria-label={noteLabel}
            placeholder={locale === "zh" ? "说明原因或建议…" : localNote ? "Optional local note…" : "Optional feedback…"}
            className="min-w-0 flex-1"
          />
          {rejectOpen && <><Button
            variant="danger"
            size="sm"
            disabled={submitting}
            onClick={() => void handleAction(false)}
          >
            {locale === "zh" ? "确认拒绝" : "Reject"}
          </Button>
          <button
            type="button"
            onClick={() => { setRejectReason(""); setRejectOpen(false); }}
            aria-label={locale === "zh" ? "取消拒绝" : "Cancel reject"}
            className="rounded-sm p-1 text-ink-muted hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
          >
            <X size={14} aria-hidden="true" />
          </button></>}
        </div>
      )}

      {/* Fixed Action Bar — ALWAYS visible */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-warning-border/60 bg-surface px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-1.5">
          {editedCount > 0 ? (
            <>
              <Button
                variant="primary"
                size="sm"
                disabled={submitting}
                onClick={() => void handleReviseWithEdits()}
                title={
                  locale === "zh"
                    ? "将您的修改说明发回给 Agent 重新生成该写入提案"
                    : "Send your edits to the Agent to re-propose this mutation"
                }
              >
                <Pencil size={12} aria-hidden="true" />
                {locale === "zh" ? "按修改让 Agent 重提" : "Revise with Edits"}
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={submitting}
                onClick={() => void handleAction(true, false)}
              >
                <Check size={13} aria-hidden="true" />
                {locale === "zh" ? "按原案批准" : "Approve Original"}
              </Button>
            </>
          ) : (
            <>
              <Button
                variant="primary"
                size="sm"
                disabled={submitting}
                onClick={() => void handleAction(true, false)}
              >
                <Check size={13} aria-hidden="true" />
                {locale === "zh" ? "批准" : "Approve"}
              </Button>
              {!driverApproval && <Button
                variant="secondary"
                size="sm"
                disabled={submitting}
                onClick={() => void handleAction(true, true)}
                title={locale === "zh" ? "仅对本次运行剩余写入生效" : "Auto-approve remaining writes in this run"}
              >
                <CheckCheck size={13} aria-hidden="true" />
                {locale === "zh" ? "本轮全部批准" : "Approve all"}
              </Button>}
            </>
          )}
        </div>
        {!rejectOpen && <div className="flex items-center gap-1">
          {localNote && <Button variant="ghost" size="sm" disabled={submitting} onClick={() => setRejectOpen(true)}>
            {locale === "zh" ? "添加本地备注" : "Add local note"}
          </Button>}
          <Button variant="ghost" size="sm" disabled={submitting}
            onClick={() => localNote ? void handleAction(false) : setRejectOpen(true)}>
            {locale === "zh" ? "拒绝" : "Reject"}
          </Button>
        </div>}
      </div>

      <Dialog
        open={expandedReview}
        onClose={() => setExpandedReview(false)}
        title={headerInfo.title}
        description={headerInfo.subtitle}
        size="lg"
        footer={
          <>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setShowJson((v) => !v)}
            >
              {showJson
                ? locale === "zh"
                  ? "结构化视图"
                  : "Structured View"
                : "JSON"}
            </Button>
            <Button
              variant="danger"
              size="sm"
              disabled={submitting}
              onClick={() => {
                setExpandedReview(false);
                if (localNote) void handleAction(false);
                else setRejectOpen(true);
              }}
            >
              {locale === "zh" ? "拒绝" : "Reject"}
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={submitting}
              onClick={() => {
                setExpandedReview(false);
                void handleAction(true, false);
              }}
            >
              <Check size={13} aria-hidden="true" />
              {locale === "zh" ? "批准" : "Approve"}
            </Button>
          </>
        }
      >
        <div className="p-5">{<ApprovalBody {...model} />}</div>
      </Dialog>
    </div>
  );
}
