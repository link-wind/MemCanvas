import { Check, CheckCheck, Maximize2, Pencil, RotateCcw, ShieldAlert, X } from "lucide-react";
import { Button, cn, Dialog, Input, isImeComposing } from "../../components/ui";
import { useApprovalReview } from "./useApprovalReview";
import { ApprovalBody } from "./ApprovalBody";

export function ApprovalReviewCard(props: Parameters<typeof useApprovalReview>[0]) {
  const model = useApprovalReview(props);
  const {
    locale, showJson, setShowJson, expandedReview, setExpandedReview, rejectOpen, setRejectOpen,
    rejectReason, setRejectReason, submitting, editedCount, resetAllEdits, handleReviseWithEdits,
    codex, handleAction, headerInfo,
  } = model;
  return (
    <div
      role="region"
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
      {rejectOpen && (
        <div className="flex items-center gap-1.5 border-t border-warning-border/50 bg-surface px-4 py-2">
          <Input
            autoFocus
            fieldSize="sm"
            value={rejectReason}
            onChange={(e) => setRejectReason(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !isImeComposing(e) && !submitting) {
                e.preventDefault();
                void handleAction(false);
              }
            }}
            placeholder={locale === "zh" ? "可选：告诉 Agent 怎么调整..." : "Optional feedback for Agent..."}
            className="flex-1"
          />
          <Button
            variant="danger"
            size="sm"
            disabled={submitting}
            onClick={() => void handleAction(false)}
          >
            {locale === "zh" ? "确认拒绝" : "Reject"}
          </Button>
          <button
            type="button"
            onClick={() => setRejectOpen(false)}
            aria-label="Cancel reject"
            className="rounded-sm p-1 text-ink-muted hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
          >
            <X size={14} aria-hidden="true" />
          </button>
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
              {!codex && <Button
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
        <Button
          variant="ghost"
          size="sm"
          disabled={submitting}
          onClick={() => (codex || rejectOpen ? void handleAction(false) : setRejectOpen(true))}
        >
          {locale === "zh" ? "拒绝" : "Reject"}
        </Button>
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
                if (codex) void handleAction(false);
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
