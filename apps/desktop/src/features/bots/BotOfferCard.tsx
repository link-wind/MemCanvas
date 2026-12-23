import { createContext, useContext, useState, useSyncExternalStore } from "react";
import type { BotOffer, BotRequest, BotView } from "../../api/types";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { reportError } from "../agents/dispatch";
import { useBotTemplates } from "./BotPersonaFields";
import { readPreference, savePreference } from "./useBotHome";

type Request = (params: Omit<BotRequest, "workspace_dir">) => Promise<BotView | undefined>;
export const BotOfferActions = createContext<{ request: Request; writable: boolean } | null>(null);

// The terminal summary is the authority. Never interpret a pasted example or a partial stream.
export function stripBotOffer(text: string, offer?: BotOffer) {
  if (!offer) return text;
  return text.replace(/^ {0,3}```memcanvas-bot-offer[ \t]*\r?\n([\s\S]*?)^ {0,3}```[ \t]*\r?$/m,
    (block, body) => {
      try {
        return JSON.parse(body).name?.trim() === offer.name ? "" : block;
      } catch { return block; }
    }).trim();
}

const listeners = new Set<() => void>();
function subscribe(refresh: () => void) {
  listeners.add(refresh);
  window.addEventListener("storage", refresh);
  return () => {
    listeners.delete(refresh);
    window.removeEventListener("storage", refresh);
  };
}

// The standalone Agents page has no mounted desk request in its component tree.
async function createFromSession(canvasId: string, offer: BotOffer) {
  const { client, workspace } = useWorkspaceStore.getState();
  if (!workspace || !client) return;
  const workspace_dir = workspace.workspace_dir;
  const { workspace_id } = await client.botHome(canvasId, { workspace_dir });
  if (client !== useWorkspaceStore.getState().client) return;
  const view = await client.botHome(canvasId, { ...offer, action: "create", workspace_id, workspace_dir });
  const bot = view.bots.find(b => b.id === view.bot_id);
  if (bot && client === useWorkspaceStore.getState().client && canvasId === useCanvasStore.getState().activeCanvasId) {
    useWorkspaceStore.getState().setActivePage("bots");
    useWorkspaceStore.setState({ pendingDeskSession: { id: bot.home_session_id, canvasId, botId: bot.id } });
  }
  return view;
}

export function BotOfferCard({ offer, canvasId, runId, zh }: {
  offer: BotOffer; canvasId: string; runId: string; zh: boolean;
}) {
  const actions = useContext(BotOfferActions);
  const key = `mc:bot-offer:${canvasId}:${runId}`;
  const [closed, setClosed] = useState("");
  const [busy, setBusy] = useState(false);
  const stored = useSyncExternalStore(subscribe, () => readPreference(key));
  const preset = useBotTemplates().find(row => row.template_key === offer.template_key);
  if (closed === key || stored) return null;
  const t = (cn: string, en: string) => zh ? cn : en;
  const role = offer.role ?? preset?.role;
  const soul = offer.soul_markdown ?? preset?.soul_markdown;
  const boundaries = offer.safety_boundaries ?? preset?.safety_boundaries ?? [];
  function close(state: "accepted" | "dismissed") {
    savePreference(key, state);
    setClosed(key);
    listeners.forEach(refresh => refresh());
  }
  async function accept() {
    if (busy || readPreference(key)) return;
    setBusy(true);
    try {
      const view = await (actions ? actions.request({ ...offer, action: "create" }) : createFromSession(canvasId, offer));
      if (view) close("accepted");
    } catch (err) {
      reportError(err);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section aria-label={t("建 Bot 提议", "Bot proposal")}
      className="chat-card my-3 min-w-0 space-y-2 text-sm [overflow-wrap:anywhere]">
      <div className="flex flex-wrap items-center gap-2">
        <strong>{offer.name}</strong>
        <span className="rounded-full bg-surface-muted px-2 py-0.5 text-xs text-ink-secondary">
          {preset ? t(preset.label_zh, preset.label_en) : offer.template_key ?? t("自定义", "Custom")}
        </span>
      </div>
      {role && <p>{role}</p>}
      {soul && <details className="text-xs text-ink-secondary" open={soul.length < 180}>
        <summary className="cursor-pointer">SOUL</summary>
        <p className="whitespace-pre-wrap">{soul.replace(/^#{1,6}\s+/gm, "")}</p>
      </details>}
      {!!boundaries.length && <ul className="list-disc pl-5 text-xs text-ink-secondary">
        {boundaries.map((line, i) => <li key={i}>{line}</li>)}
      </ul>}
      <p className="text-xs text-ink-secondary">{[
        offer.default_agent || t("默认执行器", "Default agent"), offer.default_model || t("默认模型", "Default model"),
        offer.default_effort, ...(offer.default_skills ?? []).map(name => "$" + name),
        preset?.recommended_permission === "read-only" ? t("建议只读", "Read-only recommended") : t("建议操作前询问", "Ask first"),
      ].filter(Boolean).join(" · ")}</p>
      <div className="flex flex-wrap gap-2">
        <button type="button" className="chat-primary" disabled={busy || actions?.writable === false}
          onClick={() => void accept()}>{t("创建并切换", "Create and switch")}</button>
        <button type="button" className="chat-secondary" disabled={busy}
          onClick={() => close("dismissed")}>{t("忽略", "Dismiss")}</button>
      </div>
    </section>
  );
}
