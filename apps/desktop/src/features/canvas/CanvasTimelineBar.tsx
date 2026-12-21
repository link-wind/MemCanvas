import { isCanvasVisible } from "../../stores/useWorkspaceStore";
import {
  ChevronLeft,
  ChevronRight,
  Flag,
  History,
  Plus,
  X,
} from "lucide-react";
import { motion } from "motion/react";
import { useEffect, useState } from "react";

import type { CanvasSnapshotDetail, CanvasSnapshotSummary } from "../../api/types";
import {
  cn,
  FAST_TRANSITION,
  hasOpenModalOrMenu,
  isEditableTarget,
  isImeComposing,
  SegmentedControl,
  SPRING_SNAPPY,
} from "../../components/ui";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";

interface CanvasTimelineBarProps {
  locale: Locale;
  canvasTitle?: string;
  snapshots: CanvasSnapshotSummary[];
  replaySnapshot: CanvasSnapshotDetail | null;
  loadingReplay: boolean;
  cleanArchitectureMode: boolean;
  canFilterArchitecture?: boolean;
  hasNodes: boolean;
  capsuleView?: {
    unfolded: number;
    total: number;
    foldAll: () => void;
    unfoldAll: () => void;
  };
  onSelectVersion: (version: number | null) => void;
  onCreateMilestone: (commitMsg: string) => Promise<boolean>;
  onToggleCleanMode: () => void;
}

export function CanvasTimelineBar({
  locale,
  snapshots,
  replaySnapshot,
  loadingReplay,
  cleanArchitectureMode,
  canFilterArchitecture = false,
  hasNodes,
  capsuleView,
  onSelectVersion,
  onCreateMilestone,
  onToggleCleanMode,
}: CanvasTimelineBarProps) {
  const [creating, setCreating] = useState(false);
  const [commitMsg, setCommitMsg] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const t = TRANSLATIONS[locale];
  const projecting = Boolean(capsuleView?.unfolded);
  const isReplay = replaySnapshot !== null;
  const currentIdx = isReplay
    ? snapshots.findIndex((s) => s.version === replaySnapshot.version)
    : snapshots.length;

  const canStepPrev = snapshots.length > 0 && currentIdx > 0;
  const canStepNext = isReplay && currentIdx >= 0 && currentIdx < snapshots.length;

  const stepPrev = () => {
    if (!canStepPrev) return;
    const prev = snapshots[currentIdx - 1];
    if (prev) onSelectVersion(prev.version);
  };

  const stepNext = () => {
    if (!canStepNext) return;
    if (currentIdx + 1 >= snapshots.length) {
      onSelectVersion(null);
    } else {
      const next = snapshots[currentIdx + 1];
      if (next) onSelectVersion(next.version);
    }
  };

  useEffect(() => {
    if (!isReplay) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (!isCanvasVisible()) return;
      if (
        e.defaultPrevented ||
        isImeComposing(e) ||
        isEditableTarget(e.target) ||
        hasOpenModalOrMenu() ||
        document.querySelector("[data-mc-overlay='true']")
      ) {
        return;
      }
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        if (canStepPrev) {
          const prev = snapshots[currentIdx - 1];
          if (prev) onSelectVersion(prev.version);
        }
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        if (canStepNext) {
          if (currentIdx + 1 >= snapshots.length) {
            onSelectVersion(null);
          } else {
            const next = snapshots[currentIdx + 1];
            if (next) onSelectVersion(next.version);
          }
        }
      } else if (e.key === "Escape") {
        e.preventDefault();
        onSelectVersion(null);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isReplay, canStepPrev, canStepNext, currentIdx, snapshots, onSelectVersion]);

  const handleSubmitMilestone = async (e: React.FormEvent) => {
    e.preventDefault();
    const label =
      commitMsg.trim() ||
      `M${snapshots.length} ${locale === "zh" ? "里程碑快照" : "Milestone"}`;
    setSubmitting(true);
    const ok = await onCreateMilestone(label);
    setSubmitting(false);
    if (ok) {
      setCommitMsg("");
      setCreating(false);
    }
  };

  const addedCount = replaySnapshot?.diff.added_node_ids.length ?? 0;
  const modifiedCount = replaySnapshot?.diff.modified_node_ids.length ?? 0;
  const removedCount = replaySnapshot?.diff.removed_node_ids.length ?? 0;
  const showTimelinePill = snapshots.length > 0 || hasNodes || isReplay;

  return (
    <div className="pointer-events-none absolute inset-x-3 top-3 z-20 flex flex-col gap-2">
      <div className="flex flex-wrap items-start justify-between gap-2">
        {/* Top-left floating version & milestone pill */}
        {showTimelinePill && (
          <div className="pointer-events-auto flex max-w-full flex-wrap items-center gap-1.5 rounded-full border border-border-default bg-surface px-2.5 py-1 shadow-xs">
            <span className="inline-flex items-center gap-1 pl-0.5 text-xs font-medium text-ink-muted">
              <History size={13} aria-hidden="true" />
              <span className="hidden @[520px]/canvas:inline">{locale === "zh" ? "版本" : "Version"}</span>
            </span>

            {snapshots.length > 0 && (
              <div className="inline-flex items-center gap-1">
                <button
                  type="button"
                  disabled={!canStepPrev || loadingReplay}
                  onClick={stepPrev}
                  title={locale === "zh" ? "上一版本 (←)" : "Previous version (←)"}
                  className="inline-flex h-6 w-6 items-center justify-center rounded-full border border-border-subtle bg-surface-subtle text-ink-muted transition-colors hover:border-border-default hover:text-ink-primary disabled:opacity-35 cursor-pointer"
                >
                  <ChevronLeft size={13} aria-hidden="true" />
                </button>

                <div className="flex max-w-[260px] items-center gap-1 overflow-x-auto">
                  {snapshots.map((snap) => {
                    const active = isReplay && replaySnapshot.version === snap.version;
                    return (
                      <button
                        key={snap.version}
                        type="button"
                        disabled={loadingReplay}
                        onClick={() => onSelectVersion(snap.version)}
                        title={`v${snap.version} · ${snap.commit_msg}`}
                        className={cn(
                          "mc-tabular inline-flex min-h-6 shrink-0 items-center justify-center rounded-full border px-2 font-mono text-xs font-medium transition-colors cursor-pointer",
                          active
                            ? "border-warning-border bg-warning-bg text-warning-ink font-semibold"
                            : "border-border-subtle bg-surface-subtle text-ink-secondary hover:border-border-default hover:bg-surface hover:text-ink-primary"
                        )}
                      >
                        v{snap.version}
                      </button>
                    );
                  })}

                  <button
                    type="button"
                    disabled={loadingReplay}
                    onClick={() => onSelectVersion(null)}
                    className={cn(
                      "inline-flex min-h-6 shrink-0 items-center justify-center rounded-full border px-2 font-mono text-xs font-semibold transition-colors cursor-pointer",
                      !isReplay
                        ? "border-accent-primary bg-accent-primary text-accent-primary-ink"
                        : "border-border-subtle bg-surface-subtle text-ink-secondary hover:border-border-default hover:bg-surface hover:text-ink-primary"
                    )}
                  >
                    HEAD
                  </button>
                </div>

                <button
                  type="button"
                  disabled={!canStepNext || loadingReplay}
                  onClick={stepNext}
                  title={locale === "zh" ? "下一版本 (→)" : "Next version (→)"}
                  className="inline-flex h-6 w-6 items-center justify-center rounded-full border border-border-subtle bg-surface-subtle text-ink-muted transition-colors hover:border-border-default hover:text-ink-primary disabled:opacity-35 cursor-pointer"
                >
                  <ChevronRight size={13} aria-hidden="true" />
                </button>
              </div>
            )}

            {isReplay && replaySnapshot && (
              <span className="max-w-[180px] truncate px-1 text-xs font-semibold text-ink-primary">
                {replaySnapshot.commit_msg}
              </span>
            )}

            {!isReplay && !projecting && hasNodes && !creating && (
              <button
                type="button"
                onClick={() => setCreating(true)}
                title={
                  locale === "zh"
                    ? "冻结当前架构为一个里程碑快照（无需打包胶囊）"
                    : "Commit an immutable milestone checkpoint"
                }
                className="inline-flex min-h-6 items-center gap-1 rounded-full border border-border-subtle bg-surface-subtle px-2.5 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:bg-surface hover:text-ink-primary cursor-pointer"
              >
                <Plus size={12} aria-hidden="true" />
                <span>{locale === "zh" ? "定格里程碑" : "Milestone"}</span>
              </button>
            )}

            {!isReplay && !projecting && creating && (
              <form
                onSubmit={(e) => void handleSubmitMilestone(e)}
                className="flex items-center gap-1"
              >
                <input
                  type="text"
                  value={commitMsg}
                  onChange={(e) => setCommitMsg(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && isImeComposing(e)) {
                      e.preventDefault();
                    }
                  }}
                  autoFocus
                  placeholder={
                    locale === "zh"
                      ? `M${snapshots.length} 里程碑名称...`
                      : `M${snapshots.length} label...`
                  }
                  className="h-6 w-40 rounded-full border border-border-default bg-surface px-2.5 text-xs text-ink-primary focus:border-accent-link focus:outline-none"
                />
                <button
                  type="submit"
                  disabled={submitting}
                  className="inline-flex h-6 items-center gap-1 rounded-full bg-accent-primary px-2.5 text-xs font-medium text-accent-primary-ink hover:bg-accent-primary-hover disabled:opacity-50 cursor-pointer"
                >
                  <Flag size={11} aria-hidden="true" />
                  <span>{locale === "zh" ? "保存" : "Save"}</span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setCreating(false);
                    setCommitMsg("");
                  }}
                  aria-label={locale === "zh" ? "取消" : "Cancel"}
                  className="inline-flex h-6 w-6 items-center justify-center rounded-full text-ink-muted hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
                >
                  <X size={12} aria-hidden="true" />
                </button>
              </form>
            )}
          </div>
        )}

        {capsuleView && (
          <div className="pointer-events-auto ml-auto rounded-md border border-border-default bg-surface p-0.5 shadow-xs">
            <SegmentedControl
              ariaLabel={t.capsuleView}
              mode="radio"
              size="xs"
              value={capsuleView.unfolded === capsuleView.total ? "panorama" : projecting ? "partial" : "layered"}
              onChange={(value) => value === "panorama" ? capsuleView.unfoldAll() : capsuleView.foldAll()}
              options={[
                { value: "layered", label: t.layered },
                { value: "panorama", label: t.panorama },
              ]}
            />
          </div>
        )}
        {/* Top-right floating view scope filter (shown ONLY when auxiliary evidence/reference nodes exist) */}
        {(canFilterArchitecture || cleanArchitectureMode) && (
          <div className={cn("pointer-events-auto rounded-md border border-border-default bg-surface p-0.5 shadow-xs", !capsuleView && "ml-auto")}>
            <SegmentedControl
              ariaLabel={locale === "zh" ? "视图范围" : "View scope"}
              mode="radio"
              size="xs"
              value={cleanArchitectureMode ? "core" : "all"}
              onChange={(next) => {
                if ((next === "core") !== cleanArchitectureMode) {
                  onToggleCleanMode();
                }
              }}
              options={[
                { value: "all", label: locale === "zh" ? "全部" : "All" },
                { value: "core", label: locale === "zh" ? "仅架构" : "Core" },
              ]}
            />
          </div>
        )}
      </div>

      {projecting && capsuleView && (
        <div role="status" className="pointer-events-auto flex w-fit max-w-full items-center gap-3 self-end rounded-full border border-capsule-border bg-capsule-card px-3 py-1.5 text-xs text-capsule-ink shadow-xs">
          <span>{t.panoramaHint}</span>
          <button type="button" className="shrink-0 cursor-pointer font-semibold hover:underline" onClick={capsuleView.foldAll}>
            {t.foldAll}
          </button>
        </div>
      )}

      {/* Contextual Replay Diff Floating Strip (shown ONLY when replaying a historical snapshot) */}
      {isReplay && (
        <motion.div
          initial={{ opacity: 0, y: -6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ ...SPRING_SNAPPY, opacity: FAST_TRANSITION }}
          className="pointer-events-auto flex w-fit max-w-full flex-wrap items-center gap-3 rounded-md border border-warning-border bg-warning-bg px-3 py-1.5 text-xs text-warning-ink shadow-sm"
        >
          <div className="flex flex-wrap items-center gap-3">
            <span className="inline-flex items-center gap-1.5 text-ink-secondary">
              <span className="inline-block h-2.5 w-4 rounded-[2px] border border-border-strong bg-surface" />
              <span>{locale === "zh" ? "已有" : "Existing"}</span>
            </span>
            <span className="inline-flex items-center gap-1.5 font-medium text-diff-added-ink">
              <span className="inline-block h-2.5 w-4 rounded-[2px] border-2 border-diff-added-border bg-diff-added-bg" />
              <span>{locale === "zh" ? `+ 新增 ${addedCount}` : `+${addedCount} added`}</span>
            </span>
            <span className="inline-flex items-center gap-1.5 font-medium text-diff-modified-ink">
              <span className="inline-block h-2.5 w-4 rounded-[2px] border-2 border-dashed border-diff-modified-border bg-diff-modified-bg" />
              <span>{locale === "zh" ? `~ 改动 ${modifiedCount}` : `~${modifiedCount} changed`}</span>
            </span>
            {removedCount > 0 && (
              <span className="inline-flex items-center gap-1 font-medium text-diff-removed-ink">
                <span>{locale === "zh" ? `− 归档 ${removedCount}` : `−${removedCount} archived`}</span>
              </span>
            )}
            <span className="hidden text-ink-muted sm:inline">
              {locale === "zh" ? "只读回放 · ← → 翻步 · Esc 退出" : "Read-only · ← → step · Esc exit"}
            </span>
          </div>
          <button
            type="button"
            onClick={() => onSelectVersion(null)}
            className="inline-flex items-center rounded-sm bg-accent-primary px-2.5 py-0.5 text-xs font-medium text-accent-primary-ink hover:bg-accent-primary-hover cursor-pointer"
          >
            {locale === "zh" ? "返回 HEAD" : "Back to HEAD"}
          </button>
        </motion.div>
      )}
    </div>
  );
}
