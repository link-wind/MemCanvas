import { useEffect } from "react";
import { create } from "zustand";
import type { BotView } from "../api/types";
import type { DeskNavigation } from "../features/bots/useDeskNavigation";
import type { EventVisibility } from "../features/bots/workItems";

export interface ForegroundContext {
  activePage: string;
  deskTool: string | null;
  botId: string | null;
  sessionId: string | null;
  taskId: string | null;
  monitor: [string, string] | null;
}

export interface DeliverySignal {
  sessionId?: string | null;
  botId?: string | null;
  visibility?: EventVisibility;
  foreground?: boolean;
}

interface AttentionState {
  activeContext: ForegroundContext;
  sessionToBot: Record<string, string>;
  unreadDoneBySession: Record<string, number>;
  unreadDoneByBot: Record<string, number>;
  syncBotOwnership: (view: Pick<BotView, "bots" | "tasks">) => void;
  setForegroundContext: (ctx: ForegroundContext, foreground?: boolean) => void;
  ackVisible: (foreground?: boolean) => void;
  recordDelivery: (signal: DeliverySignal) => void;
  ackSession: (sessionId: string) => void;
  ackBot: (botId: string) => void;
  reset: () => void;
}

const EMPTY_CONTEXT: ForegroundContext = {
  activePage: "bots",
  deskTool: null,
  botId: null,
  sessionId: null,
  taskId: null,
  monitor: null,
};

let windowFocused = true;

export function isWindowForeground(): boolean {
  if (typeof document === "undefined") return false;
  return document.visibilityState === "visible" && windowFocused;
}

function isSessionVisibleInForeground(
  ctx: ForegroundContext,
  sessionId: string | null | undefined,
  botId: string | null | undefined,
  foreground: boolean,
): boolean {
  if (!foreground || ctx.activePage !== "bots" || ctx.deskTool) return false;
  if (ctx.monitor && sessionId && ctx.monitor.includes(sessionId)) return true;
  if (ctx.monitor || ctx.taskId) return false;
  if (sessionId && ctx.sessionId === sessionId) return true;
  if (!sessionId && botId && ctx.botId === botId) return true;
  return false;
}

function recomputeUnreadBots(
  unreadSessions: Record<string, number>,
  sessionToBot: Record<string, string>,
  existingBots: Record<string, number>,
): Record<string, number> {
  const next: Record<string, number> = {};
  for (const [sid, count] of Object.entries(unreadSessions)) {
    if (count <= 0) continue;
    const owner = sessionToBot[sid];
    if (owner) next[owner] = (next[owner] ?? 0) + count;
  }
  for (const [bid, count] of Object.entries(existingBots)) {
    if (count > 0 && !(bid in next)) {
      const hasMappedSession = Object.values(sessionToBot).includes(bid);
      if (!hasMappedSession) next[bid] = count;
    }
  }
  return next;
}

function clearVisibleSessions(
  state: Pick<AttentionState, "activeContext" | "sessionToBot" | "unreadDoneBySession" | "unreadDoneByBot">,
  foreground: boolean,
) {
  const ctx = state.activeContext;
  if (!foreground || ctx.activePage !== "bots" || ctx.deskTool) return null;
  const visibleSessions = new Set<string>();
  if (ctx.monitor) {
    visibleSessions.add(ctx.monitor[0]);
    visibleSessions.add(ctx.monitor[1]);
  } else if (!ctx.taskId && ctx.sessionId) {
    visibleSessions.add(ctx.sessionId);
  }
  if (!visibleSessions.size) return null;
  let changed = false;
  const nextSessions = { ...state.unreadDoneBySession };
  for (const sid of visibleSessions) {
    if (sid in nextSessions) {
      delete nextSessions[sid];
      changed = true;
    }
  }
  const nextBots = recomputeUnreadBots(nextSessions, state.sessionToBot, state.unreadDoneByBot);
  if (!ctx.monitor && !ctx.taskId && ctx.botId && ctx.botId in nextBots) {
    const hasRemainingChild = Object.entries(nextSessions).some(
      ([sid, n]) => n > 0 && state.sessionToBot[sid] === ctx.botId,
    );
    if (!hasRemainingChild) {
      delete nextBots[ctx.botId];
      changed = true;
    }
  }
  if (!changed) return null;
  return { unreadDoneBySession: nextSessions, unreadDoneByBot: nextBots };
}

export const useAttentionStore = create<AttentionState>((set, get) => ({
  activeContext: EMPTY_CONTEXT,
  sessionToBot: {},
  unreadDoneBySession: {},
  unreadDoneByBot: {},

  syncBotOwnership(view) {
    const next: Record<string, string> = {};
    for (const bot of view.bots) {
      if (bot.home_session_id) next[bot.home_session_id] = bot.id;
    }
    for (const task of view.tasks) {
      for (const sid of task.session_ids) next[sid] = task.bot_id;
    }
    set((state) => {
      const same =
        Object.keys(next).length === Object.keys(state.sessionToBot).length &&
        Object.entries(next).every(([k, v]) => state.sessionToBot[k] === v);
      if (same) return state;
      return {
        sessionToBot: next,
        unreadDoneByBot: recomputeUnreadBots(
          state.unreadDoneBySession,
          next,
          state.unreadDoneByBot,
        ),
      };
    });
  },

  setForegroundContext(ctx, foreground) {
    const fg = foreground ?? isWindowForeground();
    set((state) => {
      const cleared = clearVisibleSessions({ ...state, activeContext: ctx }, fg);
      return cleared ? { activeContext: ctx, ...cleared } : { activeContext: ctx };
    });
  },

  ackVisible(foreground) {
    const fg = foreground ?? isWindowForeground();
    const state = get();
    const cleared = clearVisibleSessions(state, fg);
    if (cleared) set(cleared);
  },

  recordDelivery({ sessionId, botId, visibility, foreground }) {
    if (visibility === "coordinator_only") return;
    const state = get();
    const ownerBot = botId ?? (sessionId ? state.sessionToBot[sessionId] : null) ?? null;
    const fg = foreground ?? isWindowForeground();
    if (isSessionVisibleInForeground(state.activeContext, sessionId, ownerBot, fg)) {
      return;
    }
    if (!sessionId && !ownerBot) return;
    set((prev) => {
      const nextSessions = { ...prev.unreadDoneBySession };
      if (sessionId) nextSessions[sessionId] = (nextSessions[sessionId] ?? 0) + 1;
      const nextBots = { ...prev.unreadDoneByBot };
      if (ownerBot) nextBots[ownerBot] = (nextBots[ownerBot] ?? 0) + 1;
      return { unreadDoneBySession: nextSessions, unreadDoneByBot: nextBots };
    });
  },

  ackSession(sessionId) {
    set((state) => {
      if (!(sessionId in state.unreadDoneBySession)) return state;
      const nextSessions = { ...state.unreadDoneBySession };
      delete nextSessions[sessionId];
      return {
        unreadDoneBySession: nextSessions,
        unreadDoneByBot: recomputeUnreadBots(
          nextSessions,
          state.sessionToBot,
          state.unreadDoneByBot,
        ),
      };
    });
  },

  ackBot(botId) {
    set((state) => {
      let changed = botId in state.unreadDoneByBot;
      const nextSessions = { ...state.unreadDoneBySession };
      for (const sid of Object.keys(nextSessions)) {
        if (state.sessionToBot[sid] === botId) {
          delete nextSessions[sid];
          changed = true;
        }
      }
      if (!changed) return state;
      const nextBots = { ...state.unreadDoneByBot };
      delete nextBots[botId];
      return { unreadDoneBySession: nextSessions, unreadDoneByBot: nextBots };
    });
  },

  reset() {
    set({
      activeContext: EMPTY_CONTEXT,
      sessionToBot: {},
      unreadDoneBySession: {},
      unreadDoneByBot: {},
    });
  },
}));

export function useAttentionSync(desk: DeskNavigation) {
  const { view, activePage, deskTool, bot } = desk;
  const activeSession = desk.tabs.active;
  const activeTaskId = desk.plan.activeTaskId;
  const monitor = desk.watcher.monitor ?? null;
  const monitorLeft = monitor?.[0] ?? null;
  const monitorRight = monitor?.[1] ?? null;

  useEffect(() => {
    useAttentionStore.getState().syncBotOwnership(view);
  }, [view]);

  useEffect(() => {
    useAttentionStore.getState().setForegroundContext({
      activePage,
      deskTool: deskTool ?? null,
      botId: bot.id,
      sessionId: activeSession,
      taskId: activeTaskId,
      monitor: monitorLeft && monitorRight ? [monitorLeft, monitorRight] : null,
    });
  }, [activePage, deskTool, bot.id, activeSession, activeTaskId, monitorLeft, monitorRight]);

  useEffect(() => {
    const onFocus = () => {
      windowFocused = true;
      useAttentionStore.getState().ackVisible();
    };
    const onBlur = () => {
      windowFocused = false;
    };
    const onVisibility = () => {
      if (document.visibilityState === "visible") useAttentionStore.getState().ackVisible();
    };
    window.addEventListener("focus", onFocus);
    window.addEventListener("blur", onBlur);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("focus", onFocus);
      window.removeEventListener("blur", onBlur);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);
}
