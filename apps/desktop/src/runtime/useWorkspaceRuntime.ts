import { hideRewound } from "../stores/threadDelivery";
import { hydrateCatalog, useCatalogStore } from "../stores/useCatalogStore";
import { runtimeSync } from "./runtimeSync";
import { useEffect } from "react";
import { useCanvasStore } from "../stores/useCanvasStore";
import { useAgentThreadsStore } from "../stores/useAgentThreadsStore";
import { useAttentionStore } from "../stores/useAttentionStore";
import { useWorkspaceStore } from "../stores/useWorkspaceStore";
import { useRepoStore } from "../stores/useRepoStore";

export function useWorkspaceRuntime() {
  const client = useWorkspaceStore((s) => s.client);
  const workspaceDir = useWorkspaceStore((s) => s.workspace?.workspace_dir);
  const projectId = useWorkspaceStore((s) => s.client?.projectId);
  const workspaceProject = useWorkspaceStore((s) => s.workspace?.project_id);
  const repo = useWorkspaceStore((s) => s.workspace?.repo_root);
  const connectionState = useWorkspaceStore((s) => s.connectionState);
  const setWsConnected = useWorkspaceStore((s) => s.setWsConnected);
  const activeCanvasId = useCanvasStore((s) => s.activeCanvasId);
  const handleServerEvent = useCanvasStore((s) => s.handleServerEvent);
  const refreshActiveCanvas = useCanvasStore((s) => s.refreshActiveCanvas);

  useEffect(() => {
    if (!client || connectionState !== "ready") return;
    let live = true;
    const valid = () =>
      live && client.projectId === projectId &&
      useWorkspaceStore.getState().workspace?.project_id === workspaceProject &&
      useWorkspaceStore.getState().workspace?.repo_root === repo &&
      useWorkspaceStore.getState().client === client &&
      useWorkspaceStore.getState().workspace?.workspace_dir === workspaceDir;
    const unsubscribe = runtimeSync.onCatalog((entry) => {
      if (!valid()) return;
      const store = useCatalogStore.getState();
      store.merge(store.bind(client), [entry]);
    });
    const disconnect = runtimeSync.connect(client, valid, event => {
      const threads = useAgentThreadsStore.getState();
      const kind = event.event_type;
      if (kind === "catalog.updated") return;
      const reset = kind === "sync.reset";
      const id = event.canvas_id ?? useCanvasStore.getState().activeCanvasId;
      if (reset) {
        hydrateCatalog(client);
        void useWorkspaceStore.getState().refreshWorkspaceLists().catch(() => {});
        void refreshActiveCanvas().catch(() => {});
        if (id) void threads.loadHistory(id).catch(() => {});
        for (const sid of Object.keys(threads.queueBySession))
          void threads.refreshQueue(sid).catch(() => {});
        for (const run of Object.values(threads.activeRunBySession))
          void threads.recoverRun(run).catch(() => {});
      }
      if (kind === "session.updated" && typeof event.payload?.session_id === "string"
        && Array.isArray(event.payload.rewound_run_ids)) {
        hideRewound(event.payload.session_id, event.payload.rewound_run_ids);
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
      if (kind === "agent.run.completed" || kind === "agent.run.failed") {
        const payload = event.payload ?? {};
        const visibility = payload.visibility === "coordinator_only" ? "coordinator_only" : "user_facing";
        const runId = typeof payload.run_id === "string" ? payload.run_id : event.entity_id;
        const sessionId =
          typeof payload.session_id === "string"
            ? payload.session_id
            : runId
              ? threads.runsById[runId]?.sessionId
              : undefined;
        if (sessionId) {
          useAttentionStore.getState().recordDelivery({ sessionId, visibility });
        }
      }
      threads.handleServerEvent(event);
    }, ok => {
      setWsConnected(ok, client);
      if (ok && valid()) hydrateCatalog(client);
    });
    useCatalogStore.getState().bind(client);
    return () => {
      live = false;
      unsubscribe();
      useCatalogStore.getState().reset();
      useAttentionStore.getState().reset();
      disconnect?.();
    };
  }, [client, workspaceDir, projectId, workspaceProject, repo, connectionState, handleServerEvent, setWsConnected, refreshActiveCanvas]);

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
