import { useEffect, useState } from "react";
import type { AgentSession } from "../../api/types";
import { Dialog, Input } from "../../components/ui";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { reportError } from "../agents/dispatch";

export function ReferencePicker({
  session,
  zh,
  close,
}: {
  session: AgentSession;
  zh: boolean;
  close: () => void;
}) {
  const { client, repoStatus } = useWorkspaceStore();
  const detail = useCanvasStore((s) => s.detail);
  const nodes =
    detail?.canvas.id === session.canvas_id ? detail.nodes.filter((n) => n.status === "active") : [];
  const [query, setQuery] = useState("");
  const [files, setFiles] = useState<string[]>([]);
  useEffect(() => {
    if (!repoStatus?.bound || !client) return;
    let live = true;
    void client
      .getRepoFiles(session.canvas_id)
      .then((r) => {
        if (live) setFiles(r.files.map((f) => f.path));
      })
      .catch(reportError);
    return () => {
      live = false;
    };
  }, [client, session.canvas_id, repoStatus?.bound]);
  const rows = [
    ...nodes.map((n) => ({ label: n.title, text: `@[${n.title}](${session.canvas_id}@HEAD:${n.id})` })),
    ...files.map((path) => ({ label: path, text: "@" + path })),
  ].filter((row) => row.label.toLowerCase().includes(query.trim().toLowerCase()));
  return (
    <Dialog
      open
      title={zh ? "引用文件或节点" : "Reference a file or node"}
      onClose={close}
      closeLabel={zh ? "关闭" : "Close"}
      size="sm"
    >
      <div className="space-y-3 p-5 text-sm">
        <Input
          autoFocus
          className="w-full"
          aria-label={zh ? "筛选" : "Filter"}
          placeholder={zh ? "搜索…" : "Search…"}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        {!rows.length && <p>{zh ? "没有匹配的记录" : "No matching items"}</p>}
        <div className="max-h-64 overflow-y-auto">
          {rows.map((row) => (
            <button
              key={row.text}
              type="button"
              className="block w-full truncate rounded-md p-2 text-left hover:bg-surface-muted"
              onClick={() => {
                const threads = useAgentThreadsStore.getState();
                if (threads.sessionsById[session.id]?.canvas_id === session.canvas_id)
                  threads.setDraft(session.id, (threads.draftsBySession[session.id] || "") + row.text + " ");
                close();
              }}
            >
              {row.label}
            </button>
          ))}
        </div>
      </div>
    </Dialog>
  );
}
