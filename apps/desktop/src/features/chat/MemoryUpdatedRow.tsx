import { Brain, ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";
import type { AutoMemoryUpdate } from "../../api/types";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { reportError } from "../agents/dispatch";
import { categoryName, forgetMemory } from "../memory/memoryMutations";
import { useChatDisclosure } from "./useChatDisclosure";

type Props = { canvasId: string; runId: string; zh: boolean; updates?: AutoMemoryUpdate[] };

export function MemoryUpdatedRow(props: Props) {
  if (!props.updates?.length) return null;
  return <Receipt key={props.runId} {...props} updates={props.updates} />;
}

function Receipt({ canvasId, runId, zh, updates }: Props & { updates: AutoMemoryUpdate[] }) {
  const [open, setOpen] = useChatDisclosure("auto-memory", canvasId, runId);
  const [changes, setChanges] = useState<Record<string, boolean>>({});
  const flags = updates.map(row => Number(row.forgotten)).join("");
  useEffect(() => setChanges({}), [flags]);
  const forgotten = (row: AutoMemoryUpdate) => changes[row.node_id] ?? row.forgotten;
  const active = updates.filter(row => !forgotten(row));
  const adding = active.some(row => row.action === "added");
  const summary = !active.length
    ? zh ? "已忘记本轮自动记忆" : "This turn’s memories were forgotten"
    : zh ? `已自动${adding ? "记住" : "更新"} ${active.length} 条项目记忆`
      : `Automatically ${adding ? "saved" : "updated"} ${active.length} project memories`;

  return (
    <div className="chat-memory">
      <button type="button" className="chat-line" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Brain size={14} aria-hidden /><span>{summary}</span><ChevronRight size={13} aria-hidden />
      </button>
      {open && (
        <div className="chat-detail space-y-2">
          {updates.map(row => (
            <div key={row.node_id} className="flex items-start gap-2">
              <div className="min-w-0 flex-1">
                <span className="memory-category">{categoryName(row.category, zh)}</span>{" "}
                <small>{row.action === "added" ? zh ? "新增" : "Added" : zh ? "更新" : "Updated"}</small>{" "}
                <span className={forgotten(row) ? "line-through" : "text-ink-primary"}>
                  {row.title}
                  {row.title !== row.content && <span className="block">{row.content}</span>}
                </span>
              </div>
              {!forgotten(row) && (
                <button type="button" className="chat-secondary" onClick={() =>
                  void forgetMemory(canvasId, row.node_id, runId, zh, value =>
                    setChanges(prev => ({ ...prev, [row.node_id]: value })),
                  ).catch(reportError)}>
                  {zh ? "忘记" : "Forget"}
                </button>
              )}
            </div>
          ))}
          <button type="button" className="chat-secondary underline underline-offset-2"
            onClick={() => useWorkspaceStore.getState().openProjectMemoryList(active[0]?.node_id)}>
            {zh ? "查看项目记忆" : "View project memory"}
          </button>
        </div>
      )}
    </div>
  );
}
