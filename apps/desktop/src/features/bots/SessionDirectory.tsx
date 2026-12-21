import { Home, Plus, Settings2 } from "lucide-react";
import type { ReactNode } from "react";
import type { AgentSession, WorkbenchBot } from "../../api/types";

export function SessionDirectory({ bots, workers, independent, related, match, zh, renderSession, openHome,
  active, add, manage }: {
  bots: WorkbenchBot[]; workers: AgentSession[]; independent: AgentSession[];
  related: (bot: WorkbenchBot) => Set<string>; match: (text: string) => boolean;
  zh: boolean; renderSession: (s: AgentSession) => ReactNode; openHome: (bot: WorkbenchBot) => void;
  active: string | null; add: () => void; manage: () => void;
}) {
  const groups = bots.flatMap(bot => {
    const ids = related(bot);
    const showBot = match(bot.name + " " + bot.role);
    const rows = workers.filter(s => ids.has(s.id) && (showBot || match(s.title)));
    return showBot || rows.length ? [{ bot, rows }] : [];
  });
  const standalone = independent.filter(s => match(s.title));
  const home = zh ? "主对话" : "Home chat";
  return <nav className="desk-directory" aria-label={zh ? "项目会话" : "Project chats"}>
    <div className="desk-heading">
      {zh ? "项目会话" : "Project chats"}
      <button className="desk-icon ml-auto" onClick={add} aria-label={zh ? "新建独立会话" : "New independent session"}><Plus/></button>
    </div>
    {groups.map(({bot, rows}) =>
      <div key={bot.id}>
        <button className="desk-row" aria-current={active === bot.home_session_id ? "page" : undefined}
          onClick={() => openHome(bot)} title={bot.name}>
          <Home/><span>{bot.name}</span><small>{bot.archived ? (zh ? "已归档" : "Archived") : home}</small>
        </button>
        <div className="desk-children">{rows.map(renderSession)}</div>
      </div>
    )}
    {standalone.length > 0 && <>
      <div className="desk-heading">{zh ? "独立会话" : "Independent"}</div>
      {standalone.map(renderSession)}
    </>}
    {!groups.length && !standalone.length && <p className="desk-note">{zh ? "没有匹配的会话" : "No matching chats"}</p>}
    <button className="desk-link desk-manage" onClick={manage}>
      <Settings2/>{zh ? "管理会话" : "Manage sessions"}
    </button>
  </nav>;
}
