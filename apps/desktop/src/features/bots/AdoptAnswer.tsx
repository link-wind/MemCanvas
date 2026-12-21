import { useState } from "react";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { reportError } from "../agents/dispatch";

export function AdoptAnswer({ run, content, zh }: { run: string; content: string; zh: boolean }) {
  const client = useWorkspaceStore(s => s.client);
  const pid = useWorkspaceStore(s => s.workspace?.project_id);
  const [saving, setSaving] = useState(false);
  const [version, setVersion] = useState<number>();
  if (!pid || !client || content.length > 1200) return null;
  if (version) return <small role="status">{zh ? "已记住" : "Remembered"} · v{version}</small>;
  return <button className="chat-secondary" disabled={saving} onClick={() => {
    setSaving(true);
    void client.adoptAnswer(pid, run, content).then(r => setVersion(r.version))
      .catch(reportError).finally(() => setSaving(false));
  }}>{zh ? "采纳为项目记忆" : "Save to project memory"}</button>;
}
