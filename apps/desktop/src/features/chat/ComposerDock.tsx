import { useSessions } from "../../stores/threadSelectors";
import { ChevronRight } from "lucide-react";
import type { AgentInboxItem, BotTask } from "../../api/types";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";

export function ComposerDock({
  tasks,
  inbox,
  peek,
  zh,
}: {
  tasks: BotTask[];
  inbox: [string, AgentInboxItem][];
  peek: (sessionId: string) => void;
  zh: boolean;
}) {
  const active = useAgentThreadsStore((s) => s.activeRunBySession);
  const sessions = useSessions([...tasks.flatMap(t => t.session_ids), ...inbox.map(([, item]) => item.session_id)]);
  const workers = [
    ...new Set(
      tasks.flatMap((task) =>
        task.session_ids.filter(
          (id) =>
            active[id] ||
            task.attempts.some((a) => a.current !== false && a.session_id === id && a.status === "running"),
        ),
      ),
    ),
  ];
  if (!workers.length && !inbox.length) return null;
  // deskModel supplies the same ordered, deduplicated queue as the timeline.
  // Keep a single jump target here. The decision itself lives in the timeline.
  const first = inbox[0];
  function jump(key: string) {
    const item = Array.from(document.querySelectorAll<HTMLElement>("[data-question]")).find(
      (el) => el.dataset.question === key && !el.closest("[hidden]"),
    );
    item?.focus({ preventScroll: true });
    item?.scrollIntoView({ block: "center" });
  }
  function describe(item: AgentInboxItem) {
    const owner = tasks
      .flatMap((t) => t.attempts)
      .find((a) => (item.attempt_id ? a.attempt_id === item.attempt_id : a.run_id === item.run_id));
    const name = owner?.title || sessions[item.session_id ?? owner?.session_id ?? ""]?.title;
    const prompt =
      item.kind === "decision"
        ? item.prompt
        : item.kind === "question"
          ? item.questions[0]?.question
          : item.name;
    return [zh ? `${inbox.length} 待处理` : `${inbox.length} pending`, name, prompt]
      .filter(Boolean)
      .join(" · ");
  }
  const label = first && describe(first[1]);
  return (
    <div className="chat-column chat-dock">
      {!!workers.length && (
        <button className="chat-line" onClick={() => peek(workers[0])}>
          <i className="chat-dot" />
          <span>
            {zh ? `${workers.length} 个工作者` : `${workers.length} worker${workers.length === 1 ? "" : "s"}`}
            {!first && (zh ? " · 运行中" : " · Running")}
          </span>
          <ChevronRight size={13} />
        </button>
      )}
      {first && (
        <button className="chat-line chat-attention" title={label} onClick={() => jump(first[0])}>
          <span>{label}</span>
          <ChevronRight size={13} />
        </button>
      )}
    </div>
  );
}
