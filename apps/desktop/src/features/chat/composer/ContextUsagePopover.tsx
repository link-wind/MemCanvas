import { ComposerPopover } from "./ComposerPopover";
import { useEffect, useRef } from "react";
import type { CodingAgentId } from "../../../api/types";
import { useEntityEntry, useEntityField } from "../../../stores/keyed";
import { useAgentThreadsStore as store } from "../../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../../stores/useWorkspaceStore";
import { rememberedModel, resolveModel } from "../../modelCatalog";
import { useAgentCatalogEntry } from "./useCatalogCache";
import type { Picker } from "./usePickerFocusReturn";

const CRITICAL_PERCENT = 90;

function trimZero(value: string) {
  return value.endsWith(".0") ? value.slice(0, -2) : value;
}

/** Match Orca token readout: `16.2k`, `272k`, `1M` (capital M avoids reading as minutes). */
export function formatContextTokens(tokens: number): string {
  const safe = Math.max(0, tokens);
  if (Math.round(safe / 100) >= 10_000) return `${trimZero((safe / 1_000_000).toFixed(1))}M`;
  if (safe >= 1_000) return `${trimZero((safe / 1_000).toFixed(1))}k`;
  return String(Math.round(safe));
}

function stripModelSuffix(id: string) {
  return id.trim().replace(/(?:\[1m\]|@[^/\s]+)$/i, "");
}

export function ContextUsagePopover({
  sessionId,
  executor,
  model,
  zh,
  picker,
}: {
  sessionId: string;
  executor: CodingAgentId;
  model: string;
  zh: boolean;
  picker: Picker;
}) {
  const lastId = useEntityEntry(store, "lastRunBySession", sessionId);
  const last = useEntityEntry(store, "runsById", lastId);
  const active = useEntityEntry(store, "activeRunBySession", sessionId);
  const live = useEntityField(store, "runsById", active, "context");
  const catalogEntry = useAgentCatalogEntry(executor);
  const remembered = useWorkspaceStore((s) => s.lastUsedModels[executor]);
  const summary =
    last?.result?.coding_summary ?? last?.result?.cost?.coding_summary ?? last?.record?.cost?.coding_summary;
  const budget = summary?.packet_budget;
  const activeModelId =
    resolveModel(catalogEntry, model || rememberedModel(catalogEntry, remembered))?.id ??
    (model || rememberedModel(catalogEntry, remembered));
  const normalizeModel = (id?: string | null) => {
    const clean = id?.trim();
    if (!clean) return "";
    const stripped = stripModelSuffix(clean);
    return (
      resolveModel(catalogEntry, clean)?.id ??
      resolveModel(catalogEntry, stripped)?.id ??
      stripped.toLowerCase()
    );
  };
  const sameAgent = !summary?.coding_agent || summary.coding_agent === executor;
  const runModel =
    summary?.resolved_model ||
    (typeof last?.record?.config?.model === "string" ? last.record.config.model : "");
  const sameModel = !activeModelId || !runModel || normalizeModel(runModel) === normalizeModel(activeModelId);
  const matched = sameAgent && sameModel;
  const usage = live ?? (matched ? (last?.context ?? budget) : undefined);
  const known =
    typeof usage?.context_window === "number" &&
    usage.context_window > 0 &&
    typeof usage?.context_tokens === "number" &&
    Number.isFinite(usage.context_tokens) &&
    usage.context_tokens > 0;
  const used = known ? usage.context_tokens! : 0;
  const total = known ? usage.context_window! : 0;
  const percent = known ? Math.round(((100 * used) / total) * 10) / 10 : 0;
  const filled = Math.min(100, Math.max(0, percent));
  const usedText = formatContextTokens(used);
  const totalText = formatContextTokens(total);
  const title = zh ? "上下文用量" : "Context usage";
  const readout = `${usedText} / ${totalText} (${percent}%)`;
  const label = known ? `${title} · ${readout}` : zh ? "暂无上下文用量数据" : "Context usage unavailable";
  const timer = useRef<number>(undefined);
  const pinned = useRef(false);
  const visible = picker.panel === "usage";
  const cancel = () => window.clearTimeout(timer.current);
  useEffect(() => {
    if (!visible) pinned.current = false;
    return cancel;
  }, [visible, picker.panel]);
  const toggle = () => {
    cancel();
    if (visible && pinned.current) picker.close();
    else {
      pinned.current = true;
      picker.open("usage");
    }
  };
  const hover = {
    onMouseEnter() {
      cancel();
      if (!picker.panel) timer.current = window.setTimeout(() => picker.open("usage"), 150);
    },
    onMouseLeave() {
      cancel();
      if (visible && !pinned.current) timer.current = window.setTimeout(() => picker.open(undefined), 100);
    },
    onMouseDown(e: React.MouseEvent) {
      e.preventDefault();
    },
  };
  const ring = (
    <svg role="img" aria-label={label} className="chat-ring" viewBox="0 0 20 20">
      <circle cx="10" cy="10" r="7" opacity=".25" />
      <circle
        cx="10"
        cy="10"
        r="7"
        pathLength="100"
        transform="rotate(-90 10 10)"
        strokeDasharray={filled + " 100"}
      />
    </svg>
  );
  if (!known) return null;
  const packet = matched && budget && budget.rendered_tokens > 0 ? budget : undefined;
  return (
    <>
      <span
        className="mc-usage"
        data-priority="0"
        data-high={percent >= CRITICAL_PERCENT || undefined}
        {...hover}
        role="button"
        tabIndex={0}
        aria-expanded={visible}
        aria-label={title}
        onClick={toggle}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            toggle();
          }
        }}
      >
        {ring}
      </span>
      {visible && (
        <ComposerPopover picker={picker} className="mc-budget">
          <div {...hover}>
            <div className="mc-budget-head">
              <strong>{zh ? "上下文" : "Context"}</strong>
              <span>{readout}</span>
            </div>
            <progress max={100} value={filled} aria-label={label} />
            {packet && (
              <div className="mc-budget-packet">
                <p>
                  {zh
                    ? `本轮注入的项目记忆包（${formatContextTokens(packet.rendered_tokens)}）`
                    : `Injected memory packet (${formatContextTokens(packet.rendered_tokens)})`}
                </p>
                <dl>
                  {[
                    [zh ? "记忆" : "Memory", packet.memory_tokens],
                    [zh ? "代码引用" : "Code references", packet.code_ref_tokens],
                    [zh ? "约束提醒" : "Caveats", packet.caveat_tokens],
                    [zh ? "系统开销" : "System overhead", packet.overhead_tokens],
                  ].map(([name, tokens]) => (
                    <div key={name}>
                      <dt>{name}</dt>
                      <dd>{formatContextTokens(Number(tokens))}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            )}
          </div>
        </ComposerPopover>
      )}
    </>
  );
}
