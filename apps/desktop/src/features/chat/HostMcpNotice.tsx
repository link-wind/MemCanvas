import { useEffect, useState } from "react";
import { runtimeSync } from "../../runtime/runtimeSync";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

export function HostMcpNotice({ id, runId, zh }: { id: string; runId?: string | null; zh: boolean }) {
  const client = useWorkspaceStore(s => s.client);
  const [names, setNames] = useState<string[]>([]);
  useEffect(() => {
    if (!client?.getSessionMcpStatus) return;
    let version = 0;
    const read = () => {
      const current = ++version;
      void client.getSessionMcpStatus(id).then(status => {
        if (version === current && status.session_id === id) setNames(Object.keys(status.changed_since_launch));
      }).catch(() => { /* An unavailable sidecar must not block composing. */ });
    };
    const unsubscribe = runtimeSync.onMcp(id, read);
    read();
    return () => { ++version; unsubscribe(); };
  }, [client, id, runId]);
  return names.length ? (
    <p role="status" className="px-2 py-1 text-xs text-ink-secondary break-all">
      {zh ? `宿主机 MCP「${names.join("、")}」已变更，将在下一轮生效`
        : `Host MCP changes to ${names.join(", ")} take effect next turn.`}
    </p>
  ) : null;
}
