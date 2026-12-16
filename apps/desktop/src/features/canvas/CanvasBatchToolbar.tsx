import { Check, FolderArchive, Layers, Trash2, X } from "lucide-react";
import { motion } from "motion/react";
import { useState } from "react";

import type { NodeProgress, NodeZone } from "../../api/types";
import {
  Button,
  FAST_TRANSITION,
  IconButton,
  isImeComposing,
  SelectMenu,
  SPRING_SNAPPY,
} from "../../components/ui";
import { TRANSLATIONS, type Locale } from "../../i18n/translations";

interface CanvasBatchToolbarProps {
  locale: Locale;
  selectedCount: number;
  canCompact: boolean;
  onCompact: (title: string) => Promise<void>;
  onBatchSetZone: (zone: NodeZone | null) => Promise<void>;
  onBatchSetProgress: (progress: NodeProgress) => Promise<void>;
  onBatchArchive: () => Promise<void>;
  onClearSelection: () => void;
}

export function CanvasBatchToolbar({
  locale,
  selectedCount,
  canCompact,
  onCompact,
  onBatchSetZone,
  onBatchSetProgress,
  onBatchArchive,
  onClearSelection,
}: CanvasBatchToolbarProps) {
  const t = TRANSLATIONS[locale];
  const zh = locale === "zh";
  const [compacting, setCompacting] = useState(false);
  const [compactTitle, setCompactTitle] = useState("");
  const [busy, setBusy] = useState(false);

  const handleCompactSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    try {
      await onCompact(compactTitle.trim() || (zh ? "新建子系统胶囊" : "New Subsystem Capsule"));
      setCompactTitle("");
      setCompacting(false);
    } finally {
      setBusy(false);
    }
  };

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ ...SPRING_SNAPPY, opacity: FAST_TRANSITION }}
      role="toolbar"
      aria-label={zh ? "批量节点操作栏" : "Batch node actions"}
      className="absolute bottom-5 left-1/2 z-30 flex max-w-[calc(100%-32px)] -translate-x-1/2 flex-wrap items-center gap-1.5 rounded-full border border-accent-link/35 bg-surface px-2.5 py-1.5 shadow-md"
    >
      <span className="mc-tabular rounded-full bg-surface-active px-2.5 py-1 text-xs font-semibold text-accent-link">
        {zh ? `已选 ${selectedCount} 项` : `${selectedCount} selected`}
      </span>

      {compacting ? (
        <form onSubmit={(e) => void handleCompactSubmit(e)} className="flex items-center gap-1">
          <input
            type="text"
            autoFocus
            value={compactTitle}
            onChange={(e) => setCompactTitle(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && isImeComposing(e)) e.preventDefault();
              if (e.key === "Escape") {
                e.stopPropagation();
                setCompacting(false);
              }
            }}
            placeholder={zh ? "子画布胶囊名称…" : "Sub-canvas capsule title…"}
            className="h-7 w-44 rounded-full border border-border-default bg-surface-subtle px-3 text-xs text-ink-primary focus:border-accent-link focus:bg-surface focus:outline-none"
          />
          <Button type="submit" variant="primary" size="xs" pill disabled={busy}>
            <Check size={12} aria-hidden="true" />
            {zh ? "折叠" : "Pack"}
          </Button>
          <IconButton
            size="xs"
            pill
            aria-label={t.cancel}
            onClick={() => {
              setCompacting(false);
              setCompactTitle("");
            }}
          >
            <X size={12} aria-hidden="true" />
          </IconButton>
        </form>
      ) : (
        <>
          {canCompact && (
            <Button
              variant="primary"
              size="xs"
              pill
              disabled={busy}
              onClick={() => setCompacting(true)}
            >
              <FolderArchive size={13} aria-hidden="true" />
              <span>{zh ? "折叠为子画布胶囊" : "Pack into Sub-canvas"}</span>
            </Button>
          )}

          <SelectMenu
            ariaLabel={zh ? "批量设置分区" : "Set zone for selected"}
            triggerLabel={zh ? "设分区" : "Zone"}
            leadingIcon={<Layers size={12} aria-hidden="true" />}
            placement="top"
            size="xs"
            variant="subtle"
            showCheckmark={false}
            options={[
              { value: "entry", label: zh ? "入口 · Entry" : "Entry" },
              { value: "core", label: zh ? "核心 · Core" : "Core" },
              { value: "external", label: zh ? "外部 · External" : "External" },
              { value: "crosscutting", label: zh ? "横切 · Crosscut" : "Crosscutting" },
              { value: "clear", label: zh ? "清除分区" : "Clear zone", dividerBefore: true },
            ]}
            onSelect={(val) => {
              setBusy(true);
              void onBatchSetZone(val === "clear" ? null : (val as NodeZone)).finally(() =>
                setBusy(false)
              );
            }}
          />

          <SelectMenu
            ariaLabel={zh ? "批量设置进度" : "Set progress for selected"}
            triggerLabel={zh ? "设进度" : "Progress"}
            placement="top"
            size="xs"
            variant="subtle"
            showCheckmark={false}
            options={(["planned", "building", "verified", "blocked"] as NodeProgress[]).map((p) => ({
              value: p,
              label: t.nodeProgress[p],
            }))}
            onSelect={(val) => {
              setBusy(true);
              void onBatchSetProgress(val as NodeProgress).finally(() => setBusy(false));
            }}
          />

          <IconButton
            size="xs"
            pill
            tone="danger"
            disabled={busy}
            aria-label={zh ? "归档所选节点" : "Archive selected nodes"}
            title={zh ? "归档所选节点" : "Archive selected nodes"}
            onClick={() => {
              setBusy(true);
              void onBatchArchive().finally(() => setBusy(false));
            }}
          >
            <Trash2 size={13} aria-hidden="true" />
          </IconButton>

          <IconButton
            size="xs"
            pill
            aria-label={zh ? "取消多选" : "Clear selection"}
            title="Esc"
            onClick={onClearSelection}
          >
            <X size={13} aria-hidden="true" />
          </IconButton>
        </>
      )}
    </motion.div>
  );
}
