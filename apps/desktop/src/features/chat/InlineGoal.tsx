import { useRef, useState } from "react";
import type { WorkbenchBot } from "../../api/types";
import { scope } from "../../runtime/runRegistry";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { reportError } from "../agents/dispatch";
import { CalmCard } from "./CalmCard";

export function InlineGoal({
  bot,
  initialGoal,
  nodes,
  zh,
  onCreated,
  edit,
  cancel,
}: {
  bot: WorkbenchBot;
  initialGoal: string;
  nodes?: string[];
  zh: boolean;
  onCreated: (id: string, goal: string) => void;
  edit: (goal: string) => void;
  cancel: () => void;
}) {
  const [goal, setGoal] = useState(initialGoal);
  const [busy, setBusy] = useState(false);
  const titles = useCanvasStore((s) => s.detail?.nodes);
  const mounted = useRef<HTMLDivElement>(null);
  async function create() {
    const { client, current } = scope();
    if (!client || !goal.trim() || busy) return;
    setBusy(true);
    try {
      const result = await client.createTask(bot.canvas_id, {
        goal: goal.trim(),
        bot_id: bot.id,
        source_session_id: bot.home_session_id,
        references: nodes?.map((ref) => ({ kind: "node", ref })),
      });
      if (current() && mounted.current) onCreated(result.task.id, goal.trim());
    } catch (error) {
      if (current()) reportError(error);
    } finally {
      setBusy(false);
    }
  }
  return (
    <CalmCard
      primary={{
        label: zh ? "创建目标草案" : "Create goal draft",
        disabled: !goal.trim() || busy,
        onClick: create,
      }}
      secondary={[
        { label: zh ? "调整细节" : "Edit details", disabled: busy, onClick: () => edit(goal) },
        { label: zh ? "取消" : "Cancel", disabled: busy, onClick: cancel },
      ]}
    >
      <div ref={mounted} className="chat-plan">
        <textarea
          autoFocus
          aria-label={zh ? "目标描述" : "Goal"}
          disabled={busy}
          value={goal}
          placeholder={zh ? "描述要分工完成的目标" : "Describe the goal"}
          onChange={(e) => setGoal(e.target.value)}
        />
        {nodes?.map((id) => (
          <small key={id}>{titles?.find((n) => n.id === id)?.title ?? id}</small>
        ))}
        <small>{zh ? "确认分工后才会启动工作者" : "Workers start only after confirmation"}</small>
      </div>
    </CalmCard>
  );
}
