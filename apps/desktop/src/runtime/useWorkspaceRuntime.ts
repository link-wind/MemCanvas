import { runtimeSync } from "./runtimeSync";
import { useEffect } from "react";
import { useCanvasStore } from "../stores/useCanvasStore";
import { useAgentThreadsStore } from "../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../stores/useWorkspaceStore";
import { useRepoStore } from "../stores/useRepoStore";

export function useWorkspaceRuntime() {
  const client = useWorkspaceStore((s) => s.client);
  const workspaceDir = useWorkspaceStore((s) => s.workspace?.workspace_dir);
  const connectionState = useWorkspaceStore((s) => s.connectionState);
  const setWsConnected = useWorkspaceStore((s) => s.setWsConnected);
  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const handleServerEvent = useCanvasStore((s) => s.handleServerEvent);
  const refreshActiveCanvas = useCanvasStore((s) => s.refreshActiveCanvas);

  useEffect(() => {
    if (!client || connectionState !== "ready") return;
    let live = true;
    const valid = () =>
      live &&
      useWorkspaceStore.getState().client === client &&
      useWorkspaceStore.getState().workspace?.workspace_dir === workspaceDir;
    const disconnect = runtimeSync.connect(client, valid, event => {
      const threads = useAgentThreadsStore.getState();
      const kind = event.event_type;
      const reset = kind === "sync.reset";
      const id = event.canvas_id ?? useCanvasStore.getState().activeCanvasId;
      if (reset) {
        void useWorkspaceStore.getState().refreshWorkspaceLists().catch(() => {});
        void refreshActiveCanvas().catch(() => {});
        if (id) void threads.loadHistory(id).catch(() => {});
        for (const sid of Object.keys(threads.queueBySession))
          void threads.refreshQueue(sid).catch(() => {});
        for (const run of Object.values(threads.activeRunBySession))
          void threads.recoverRun(run).catch(() => {});
      }
      if (reset || kind === "task.updated" || kind === "session.updated" || kind === "bot.updated") {
        if (id) void threads.loadSessions(id).catch(() => {});
        void threads.refreshInbox().catch(() => {});
        return;
      }
      if (kind === "memory.candidate_reviewed") return;
      handleServerEvent(event);
      if (kind === "workspace.repo_updated" || kind.startsWith("agent.run.")) {
        const { activePage, deskTool } = useWorkspaceStore.getState();
        if ((deskTool ?? activePage) === "files") void useRepoStore.getState().refresh();
      }
      threads.handleServerEvent(event);
    }, ok => setWsConnected(ok, client));
    return () => {
      live = false;
      disconnect?.();
    };
  }, [client, workspaceDir, connectionState, handleServerEvent, setWsConnected, refreshActiveCanvas]);

  useEffect(() => {
    if (!client || connectionState !== "ready" || !workspaceDir) return;
    void useAgentThreadsStore
      .getState()
      .refreshInbox()
      .catch(() => {});
  }, [client, connectionState, workspaceDir]);

  useEffect(() => {
    if (!client || connectionState !== "ready" || !workspaceDir || !activeCanvasId) return;
    void useAgentThreadsStore
      .getState()
      .loadHistory(activeCanvasId)
      .catch(() => {});
    void useAgentThreadsStore
      .getState()
      .loadSessions(activeCanvasId)
      .catch(() => {});
  }, [client, connectionState, workspaceDir, activeCanvasId]);
}
