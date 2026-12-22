import { toast } from "sonner";
import type { MemoryCategory } from "../../api/types";
import { scope } from "../../runtime/runRegistry";
import { runtimeSync } from "../../runtime/runtimeSync";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { reportError } from "../agents/dispatch";

export const categories = {
  decision: ["决策", "Decision"],
  constraint: ["约束", "Constraint"],
  convention: ["约定", "Convention"],
  architecture: ["架构", "Architecture"],
};

export function categoryName(category: MemoryCategory, zh: boolean) {
  return categories[category][zh ? 0 : 1];
}

export function memoryChanged(canvasId: string, runId?: string | null) {
  runtimeSync.homeChanged(canvasId);
  const canvas = useCanvasStore.getState();
  if (canvas.activeCanvasId === canvasId) void canvas.refreshActiveCanvas().catch(reportError);
  const threads = useAgentThreadsStore.getState();
  if (runId && threads.runsById[runId]) void threads.recoverRun(runId).catch(reportError);
}

export async function forgetMemory(
  canvasId: string, nodeId: string, runId: string | null, zh: boolean,
  onChange?: (forgotten: boolean) => void,
) {
  const { client, current } = scope();
  if (!client) return;
  onChange?.(true);
  try {
    const result = await client.forgetMemoryItem(canvasId, nodeId, runId ?? undefined);
    if (!current()) return;
    memoryChanged(canvasId, runId);
    toast(zh ? "已忘记这条项目记忆" : "Project memory forgotten", {
      id: result.forgotten_id,
      duration: 6000,
      action: {
        label: zh ? "撤销" : "Undo",
        onClick: async () => {
          if (!current()) return;
          try {
            await client.restoreForgottenMemory(canvasId, result.forgotten_id);
            if (current()) {
              onChange?.(false);
              memoryChanged(canvasId, runId);
            }
          } catch (error) {
            if (current()) reportError(error);
          }
        },
      },
    });
  } catch (error) {
    if (current()) onChange?.(false);
    throw error;
  }
}
