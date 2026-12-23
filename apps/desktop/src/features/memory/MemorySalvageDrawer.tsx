import { ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";
import type { MemCanvasApiClient } from "../../api/client";
import type { SalvageCandidate } from "../../api/types";
import { scope } from "../../runtime/runRegistry";
import { reportError } from "../agents/dispatch";
import { memoryChanged } from "./memoryMutations";

type Props = { canvasId: string; revision: number; zh: boolean; client: MemCanvasApiClient };

export function MemorySalvageDrawer({ canvasId, revision, zh, client }: Props) {
  const [rows, setRows] = useState<SalvageCandidate[]>([]);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const t = (cn: string, en: string) => zh ? cn : en;

  useEffect(() => {
    let live = true;
    client.listMemorySalvage(canvasId).then(result => {
      if (!live) return;
      setRows(result.candidates);
      if (!result.candidates.length) setOpen(false);
    }).catch(error => { if (live) reportError(error); });
    return () => { live = false; };
  }, [canvasId, client, revision, refresh]);

  async function resolve(hash: string, restore: boolean) {
    if (busy) return;
    const { current } = scope();
    setBusy(true);
    try {
      if (restore) await client.restoreMemorySalvage(canvasId, hash);
      else await client.dismissMemorySalvage(canvasId, hash);
      if (current()) {
        setRows(all => all.filter(row => row.candidate_hash !== hash));
        if (restore) memoryChanged(canvasId);
      }
    } catch (error) {
      if (current()) reportError(error);
    } finally {
      if (current()) {
        setRefresh(n => n + 1);
        setBusy(false);
      }
    }
  }

  if (!rows.length) return null;
  const label = t("决策打捞", "Recover decisions");
  return <>
    <button className="chat-line" aria-expanded={open} onClick={() => setOpen(!open)}>
      {label} · {rows.length}<ChevronRight size={13} aria-hidden />
    </button>
    {open && <section className="memory-inset order-last w-full" aria-label={label}>
      {rows.map(row => <article key={row.candidate_hash}>
        <time>{row.day}</time> · {row.source === "memory" ? t("归档记忆", "Archived memory") : t("历史对话", "Conversation")}
        <p className="text-sm">{row.content}</p>
        {row.superseded_note && <p>
          <span className="memory-drift">{t("可能已被后续结论替代", "Possibly superseded")}</span>{" "}{row.superseded_note}
        </p>}
        <div className="memory-tools">
          <div className="memory-actions">
            <button disabled={busy} onClick={() => void resolve(row.candidate_hash, false)}>{t("忽略", "Dismiss")}</button>
            <button className="desk-link" disabled={busy} onClick={() => void resolve(row.candidate_hash, true)}>
              {t("原样恢复", "Restore verbatim")}
            </button>
          </div>
        </div>
      </article>)}
    </section>}
  </>;
}
