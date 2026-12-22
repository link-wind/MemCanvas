import { loadPreferences, mergeMemory } from "./modelMemory";
import { useWorkspaceStore } from "./useWorkspaceStore";
import { useCanvasStore } from "./useCanvasStore";
import { useAgentThreadsStore } from "./useAgentThreadsStore";
import type { Project } from "../api/types";

// Only editable text and navigation survive a switch. Fetch sessions, running
// workers, approvals and memory again under the new client's project scope.
const drafts = new Map<string, Record<string, string>>();
let revision = 0;

export async function enterProject(target: Pick<Project, "id"> | { root_path: string }) {
  const { client, workspace } = useWorkspaceStore.getState();
  if (!client || !workspace) return;
  const version = ++revision;
  const registry = client.forProject();
  const project = "id" in target
    ? await registry.switchProject(target.id)
    : await registry.registerProject(target.root_path);
  const next = client.forProject(project.id);
  const [info, canvases, capsules, artifacts, prefs] = await Promise.all([
    next.getWorkspace(), next.listCanvases(), next.listCapsules(), next.listArtifacts().catch(() => []), loadPreferences(next),
  ]);
  if (version !== revision || useWorkspaceStore.getState().client !== client) return;
  if (info.workspace_dir !== workspace.workspace_dir || info.project_id !== project.id ||
      !canvases.some(c => c.id === project.default_canvas_id)) throw Error("Project changed");
  const key = (id?: string) => JSON.stringify([info.workspace_dir, id]);
  drafts.set(key(workspace.project_id), useAgentThreadsStore.getState().draftsBySession);
  useWorkspaceStore.setState({
    ...mergeMemory(info, prefs),
    client: next, workspace: info, canvases, capsules, artifacts, wsConnected: false,
    repoStatus: null, codingAgents: [], activePage: "bots", deskTool: null,
    canvasOriginId: null, pendingTaskId: null, pendingDraftNodeIds: null,
    activeSessionId: null, pendingDeskSession: null, memoryPanelOpen: false,
    canvasDirectoryOpen: false, canvasInspectorOpen: false, sessionDirectoryOpen: false,
  });
  useAgentThreadsStore.setState({ draftsBySession: drafts.get(key(project.id)) ?? {} });
  const canvas = useCanvasStore.getState();
  canvas.resetEventSeq();
  void useWorkspaceStore.getState().refreshCodingAgents();
  await canvas.selectCanvas(project.default_canvas_id);
}
