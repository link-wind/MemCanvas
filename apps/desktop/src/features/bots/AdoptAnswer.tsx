import { BookmarkPlus, Check } from "lucide-react";
import { useState } from "react";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { reportError } from "../agents/dispatch";

export function AdoptAnswer({ run, content, zh }: { run: string; content: string; zh: boolean }) {
  const client = useWorkspaceStore(s => s.client);
  const pid = useWorkspaceStore(s => s.workspace?.project_id);
  const [saving, setSaving] = useState(false);
  const [version, setVersion] = useState<number>();
  if (!pid || !client || content.length > 1200) return null;
  if (version) {
    return (
      <small role="status" className="inline-flex items-center gap-1 text-success-ink">
        <Check size={12} />
        {zh ? "已记住" : "Remembered"} · v{version}
      </small>
    );
  }
  return (
    <button
      className="chat-secondary inline-flex items-center gap-1.5"
      disabled={saving}
      onClick={() => {
        setSaving(true);
        void client.adoptAnswer(pid, run, content).then(r => setVersion(r.version))
          .catch(reportError).finally(() => setSaving(false));
      }}
    >
      <BookmarkPlus size={13} />
      {zh ? "采纳为项目记忆" : "Save to project memory"}
    </button>
  );
}
