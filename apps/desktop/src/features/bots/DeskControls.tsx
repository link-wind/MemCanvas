import { MessageSquare } from "lucide-react";
import { type MouseEventHandler, type ReactNode } from "react";
import type { AgentSession, WorkbenchBot } from "../../api/types";
import { Hint } from "../../components/ui/ActionMenu";
import { useEntityEntry } from "../../stores/keyed";
import { useAttentionStore } from "../../stores/useAttentionStore";
import { Status } from "./Status";
import type { DeskNavigation } from "./useDeskNavigation";
const faces = import.meta.glob<string>("./*.svg", { eager: true, query: "?url", import: "default" });

export function Avatar({ bot }: { bot: WorkbenchBot }) {
  const others = ["sun", "fox", "bear", "cat", "whale"];
  const face = bot.coordinator ? "penguin" : others[parseInt(bot.id.slice(-4), 16) % others.length];
  return <img alt="" className="desk-avatar" src={faces["./" + face + ".svg"]} />;
}
export function Icon({
  label,
  onClick,
  children,
}: {
  label: string;
  onClick: MouseEventHandler<HTMLButtonElement>;
  children: ReactNode;
}) {
  return (
    <Hint label={label}>
      <button className="desk-icon" aria-label={label} onClick={onClick}>
        {children}
      </button>
    </Hint>
  );
}

export function SessionRow({ session: s, desk }: { session: AgentSession; desk: DeskNavigation }) {
  const { deskTool, activeRunBySession, zh, t } = desk;
  const { waiting, latest } = desk.model;
  const { activeTaskId, taskForSession } = desk.plan;
  const { active, openSession } = desk.tabs;
  const { monitor } = desk.watcher;
  const attempt = taskForSession(s.id)?.attempts.find((a) => a.session_id === s.id);
  const state =
    waiting.find((row) => row.item.session_id === s.id || row.attempt?.session_id === s.id)?.item.kind ??
    (activeRunBySession[s.id] ? "running" : (attempt?.status ?? latest.get(s.id)?.status));
  const unread = useEntityEntry(useAttentionStore, "unreadDoneBySession", s.id) ?? 0;
  const isCurrent = active === s.id && !activeTaskId && !monitor && !deskTool;
  return (
    <button
      className="desk-row"
      key={s.id}
      title={s.title + " · " + s.id}
      aria-current={isCurrent ? "page" : undefined}
      onClick={() => openSession(s.id)}
    >
      {state ? <Status status={state} zh={zh} /> : <MessageSquare />}
      <span>{s.title || s.id}</span>
      {unread > 0 && !isCurrent && (
        <i
          className="desk-unread-dot"
          data-unread-done="true"
          role="status"
          aria-label={t("有已完成更新", "Unread completion")}
        />
      )}
      <small>
        {attempt?.current === false
          ? t("历史", "History")
          : attempt && attempt.attempt > 1
            ? "#" + attempt.attempt
            : s.executor === "builtin"
              ? ""
              : s.executor}
      </small>
    </button>
  );
}
