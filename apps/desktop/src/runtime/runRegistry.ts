import { useWorkspaceStore } from "../stores/useWorkspaceStore";

// Only the window owns subscriptions. Pages and split panes read projections.
export const streams = new Map<string, AbortController>();
let generation = 0;

export function resetRegistry() {
  generation++;
  const previous = [...streams.values()];
  streams.clear();
  previous.forEach((controller) => controller.abort());
}

export function scope() {
  const { client, workspace } = useWorkspaceStore.getState();
  const epoch = generation;
  const current = () => {
    const now = useWorkspaceStore.getState();
    return (
      epoch === generation &&
      now.client === client &&
      now.workspace?.workspace_dir === workspace?.workspace_dir
    );
  };
  return { client, current };
}
