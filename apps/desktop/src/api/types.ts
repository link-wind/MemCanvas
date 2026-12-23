import type * as Wire from "./schema.generated";
import type { AgentRunResult } from "./schema.generated";

export type * from "./schema.generated";
export type HostMcpTransport = Wire.HostMcpCreate["transport"];
export type TidyApply = Pick<Wire.TidyPreview, "ops"> & { expected_rev: number };
export type MemoryCategory = Wire.MemoryItem["category"];
export type ReviewOptions = Wire.ReviewRequest;
export type BotTemplateKey = NonNullable<Wire.WorkbenchBot["template_key"]>;
export type PatrolMode = NonNullable<Wire.LookAroundRequest["mode"]>;
export type BotRequest = Wire.Post["/api/canvases/{canvas_id}/bot-home"]["body"];
export type CapsuleContract = Wire.CapsuleContract_Output;
export type CodingPreferences = Wire.CodingPreferences & Required<Pick<Wire.CodingPreferences,
  "preferred_coding_agent" | "auto_sync_drift_after_code_run" | "cli_overrides">>;
// SQLite history and old snapshots predate the revision envelope.
export type ServerEvent = Pick<Wire.RuntimeEvent, "event_type"> & Partial<Wire.RuntimeEvent>;
export type BotView = Omit<Wire.BotView, "state_rev"> & { state_rev?: number };
export type TaskSnapshot = Omit<Wire.TaskSnapshot, "state_rev"> & { state_rev?: number };

// Desktop-only presentation state and file upload options.
export interface AgentRunRecord {
  id: string;
  createdAt: string;
  prompt: string;
  model: string;
  status?: string;
  mode?: "architect" | "code";
  result: AgentRunResult;
}
export type ToastTone = "info" | "success" | "error";
export interface ToastItem {
  id: string;
  message: string;
  tone: ToastTone;
}
export interface RestoreWorkspaceOptions {
  target_name?: string;
  overwrite_current?: boolean;
}
