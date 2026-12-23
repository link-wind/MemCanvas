import { Dialog } from "@base-ui/react/dialog";
import { Files, GitBranch, MessagesSquare, RotateCcw, X } from "lucide-react";
import { useEffect, useState } from "react";
import type { RewindPreview } from "../../api/schema.generated";
import { rewindTurn } from "../../stores/threadDelivery";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

interface Props {
  sid: string;
  runId: string;
  prompt: string;
  zh: boolean;
  close: () => void;
}

const option = "flex w-full items-center gap-3 rounded-xl border border-border-default p-3 text-start text-sm font-medium enabled:hover:bg-surface-subtle enabled:hover:border-accent-link disabled:cursor-not-allowed disabled:text-ink-muted";

export function RewindDialog({ sid, runId, prompt, zh, close }: Props) {
  const client = useWorkspaceStore(s => s.client);
  const [preview, setPreview] = useState<RewindPreview>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let current = true;
    client?.previewRewind(sid, runId).then(
      info => { if (current) setPreview(info); },
      cause => { if (current) setError(String(cause)); },
    );
    return () => { current = false; };
  }, [sid, runId, client]);

  async function confirm(files: boolean) {
    if (busy) return;
    setBusy(true);
    try {
      await rewindTurn(sid, runId, files, zh);
      close();
    } catch (cause) {
      setBusy(false);
      setError(String(cause));
    }
  }

  const count = preview?.turn_count;
  const isolated = preview?.worktree_isolated;
  const badge = isolated
    ? zh ? "隔离工作树检查点" : "Isolated worktree checkpoint"
    : zh ? "仓库检查点" : "Repository checkpoint";
  const missing = preview?.reason === "Missing turn checkpoint.";
  return (
    <Dialog.Root open onOpenChange={open => { if (!open && !busy) close(); }}>
      <Dialog.Portal>
        <Dialog.Backdrop className="fixed inset-0 z-[100] bg-ink-primary/25 backdrop-blur-[2px]" />
        <Dialog.Popup className="fixed left-1/2 top-1/2 z-[101] max-h-[90dvh] w-[min(440px,calc(100vw-24px))] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-2xl border border-border-subtle bg-surface p-5 text-ink-primary shadow-xl outline-none">
          <div className="flex items-center gap-2">
            <RotateCcw size={17} />
            <Dialog.Title className="grow text-base font-semibold">{zh ? "回退到此消息" : "Rewind to this message"}</Dialog.Title>
            <Dialog.Close disabled={busy} aria-label={zh ? "取消" : "Cancel"} className="rounded-md p-1 text-ink-muted hover:bg-surface-subtle">
              <X size={16} />
            </Dialog.Close>
          </div>
          <Dialog.Description className="mt-2 text-sm text-ink-muted" aria-live="polite">
            {count ? zh ? `将回退 ${count} 轮对话，原消息和可用附件将放回输入框。`
              : `Rewind ${count} turn${count === 1 ? "" : "s"} and restore the prompt and available attachments.`
              : error ? null : zh ? "正在检查回退范围…" : "Checking the affected turns…"}
          </Dialog.Description>
          <p className="my-4 line-clamp-3 rounded-lg bg-surface-subtle px-3 py-2 text-sm [overflow-wrap:anywhere]">
            {prompt.length > 140 ? prompt.slice(0, 140) + "…" : prompt}
          </p>
          {preview?.restorable && <span className="mb-2 inline-flex items-center gap-1 rounded-full bg-module-bg px-2 py-1 text-xs text-module-ink">
            <GitBranch size={12} />{badge}
          </span>}
          <button type="button" className={option} disabled={busy || !preview?.restorable}
            onClick={() => void confirm(true)}>
            <Files size={17} />{zh ? "同时还原文件改动" : "Restore files and chat"}
          </button>
          <p className="mx-1 mb-4 mt-2 text-xs leading-relaxed text-ink-muted [overflow-wrap:anywhere]">
            {preview?.restorable
              ? zh ? "将覆盖此后所有文件改动，包括手动编辑。还原前会自动备份。"
                : "Replaces later changes, including manual edits. A backup is saved first."
              : preview && (missing || !preview.reason
                ? zh ? "没有可用的 Git 检查点，只能回退对话。" : "No Git checkpoint is available for this turn."
                : preview.reason)}
          </p>
          <button type="button" className={option} disabled={busy} onClick={() => void confirm(false)}>
            <MessagesSquare size={17} />{zh ? "仅回退对话保留文件" : "Rewind chat only, keep files"}
          </button>
          {error && <p role="alert" className="mt-3 text-xs [overflow-wrap:anywhere]">{error}</p>}
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
