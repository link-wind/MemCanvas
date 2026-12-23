import { ChevronRight, Undo2 } from "lucide-react";
import { useEffect, useState } from "react";
import type { MemCanvasApiClient } from "../../api/client";
import type { TidyPreview } from "../../api/types";
import { scope } from "../../runtime/runRegistry";
import { reportError } from "../agents/dispatch";
import { memoryChanged } from "./memoryMutations";

type Props = { canvasId: string; revision: number; zh: boolean; client: MemCanvasApiClient };

export function MemoryTidyDrawer({ canvasId, revision, zh, client }: Props) {
  const [preview, setPreview] = useState<TidyPreview>();
  const [undoId, setUndoId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const t = (cn: string, en: string) => zh ? cn : en;

  useEffect(() => {
    let live = true;
    client.latestMemoryTidy(canvasId).then(run => {
      if (live) setUndoId(run?.status === "applied" ? run.run_id : null);
    }).catch(error => { if (live) reportError(error); });
    return () => { live = false; };
  }, [canvasId, client, revision, refresh]);

  async function perform(action: "preview" | "apply" | "undo") {
    if (busy) return;
    const { current } = scope();
    setBusy(true);
    try {
      if (action === "preview") {
        const next = await client.previewMemoryTidy(canvasId);
        if (current()) setPreview(next);
        return;
      }
      if (action === "apply" && preview) {
        const result = await client.applyMemoryTidy(canvasId, {
          expected_rev: preview.snapshot_rev, ops: preview.ops,
        });
        if (current() && result.can_undo) setUndoId(result.run_id);
      } else if (action === "undo" && undoId) {
        await client.undoMemoryTidy(canvasId, undoId);
        if (current()) setUndoId(null);
      }
      if (current()) {
        setPreview(undefined);
        memoryChanged(canvasId);
      }
    } catch (error) {
      if (current()) {
        setPreview(undefined);
        setRefresh(n => n + 1);
        reportError(error);
      }
    } finally {
      if (current()) setBusy(false);
    }
  }

  const protectedCount = preview?.skipped.filter(s => s.reason === "protected_owner_or_secret").length;
  const capped = preview?.skipped.filter(s => s.reason === "loss_cap_25pct").length;
  const labels = { merge: t("合并", "Merge"), retire: t("归档失效记忆", "Retire stale"), demote: t("归类", "Group") };
  return <>
    <button className="chat-line" aria-expanded={!!preview} disabled={busy}
      onClick={() => preview ? setPreview(undefined) : void perform("preview")}>
      {t("整理记忆", "Tidy memory")}<ChevronRight size={13} aria-hidden />
    </button>
    {undoId && <button className="chat-line" disabled={busy} onClick={() => void perform("undo")}>
      <Undo2 size={13} aria-hidden />{t("撤销上次整理", "Undo last tidy")}
    </button>}
    {preview && <section className="memory-inset order-last w-full" aria-label={t("整理预览", "Tidy preview")}>
      <article>
        <h3>{t("整理预览", "Tidy preview")} · {preview.total_active} {t("条记忆", "memories")}</h3>
        <p>{t("本次最多归档", "Archive limit")} {preview.max_loss} {t("条", "items")} · 25% {t("上限，至少允许 1 条", "cap, minimum one when nonempty")}</p>
        {!!protectedCount && <p>{t("跳过受保护的记忆", "Skipped protected memories")} · {protectedCount}</p>}
        {!!capped && <p>{t("超过 25% 上限，已跳过", "Skipped due to 25% cap")} · {capped}</p>}
        {!preview.ops.length && <p>{t("暂无需要整理的记忆", "Nothing to tidy")}</p>}
      </article>
      {preview.ops.map((op, i) => <article key={i}>
        <span className="memory-category">{labels[op.op]}</span>{op.topic}
        {(op.refs ?? [op.ref]).map((ref, j) => <p key={ref}>
          {op.keep_ref === ref && <strong>{t("保留", "Keep")} · </strong>}
          {op.titles?.[j] ?? ref}
        </p>)}
      </article>)}
      {!!preview.ops.length && <article className="flex justify-end">
        <button className="desk-primary" disabled={busy} onClick={() => void perform("apply")}>
          {t("应用整理", "Apply tidy")}
        </button>
      </article>}
    </section>}
  </>;
}
