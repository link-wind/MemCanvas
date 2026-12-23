import type { Delivery } from "./threadDelivery";
import type { DiffNote } from "../features/chat/diffNotes";
import type { MemCanvasApiClient } from "../api/client";
import type {
  AgentInboxItem, PendingDecisionItem, AgentRunResult, AgentSession,
  AgentStreamEvent, AgentTraceToolCall, CodexTurn, QueuedTurnItem, CodingRunRequest, CodingTransport, CodingPermissionMode, PersistedAgentRun, ServerEvent,
} from "../api/types";
export interface LiveStep {
  step: number;
  compiled_tokens: number;
  expansion_hint_count: number;
  assistant_content: string;
  tool_calls: AgentTraceToolCall[];
}

export interface ThreadRun {
  selection?: Pick<CodingRunRequest, "coding_agent" | "provider_instance_id" | "model" | "reasoning_effort" | "reset_context" | "attachments">;
  handoff?: import("../api/types").HandoffMetadata;
  modelSwitch?: string;
  memoryHits?: PersistedAgentRun["memory_hits"];
  codexTurn?: CodexTurn;
  context?: { context_tokens: number; context_window: number };
  error?: string;
  startedAt?: string;
  finishedAt?: string;
  id: string;
  sessionId: string;
  canvasId: string;
  prompt: string;
  mode: "agent" | "coding";
  status: string;
  lastSeq: number;
  streamingText: string;
  reasoningDuration?: number;
  reasoningStart?: number;
  streamingReasoning: string;
  liveSteps: LiveStep[];
  result?: AgentRunResult;
  record?: PersistedAgentRun;
  disconnected?: boolean;
  gap?: boolean;
}

export type EventListener = (event: AgentStreamEvent) => void;
type Approval = Parameters<MemCanvasApiClient["approveAgentTool"]>[1];
type Answer = Parameters<MemCanvasApiClient["answerAgentQuestion"]>[1];
interface ComposerOptions {
  resetContext?: boolean;
  location?: CodingRunRequest["execution_location"];
  transport?: CodingTransport;
  permission?: CodingPermissionMode;
  model?: string;
  reasoning_effort?: string | null;
}

export type ReplyState = "sending" | "checking" | "unknown" | "closed" | "resolved" | "rejected";
type DecisionReply = Parameters<MemCanvasApiClient["resolveTaskDecision"]>[2];

export function decisionKey(item: PendingDecisionItem) {
  return JSON.stringify([item.canvas_id, item.task_id, item.attempt_id, item.interaction_id, item.version]);
}

export interface Threads {
  deliveryBySession: Record<string, Delivery | undefined>;
  rewoundBySession: Record<string, Set<string>>;
  queueBySession: Record<string, QueuedTurnItem[]>;
  refreshQueue(sessionId: string): Promise<void>;
  lastRunBySession: Record<string, string>;
  notesBySession: Record<string, DiffNote[]>;
  editNotes(id: string, update: (notes: DiffNote[]) => DiffNote[]): void;
  replies: Record<string, ReplyState>;
  decide(item: PendingDecisionItem, body: DecisionReply): Promise<void>;
  checkReply(key: string, decision?: PendingDecisionItem): Promise<void>;
  composerBySession: Record<string, ComposerOptions>;
  configure(sessionId: string, options: ComposerOptions): void;
  sessionsById: Record<string, AgentSession>;
  runsById: Record<string, ThreadRun>;
  activeRunBySession: Record<string, string>;
  draftsBySession: Record<string, string>;
  inboxById: Record<string, AgentInboxItem>;
  setDraft(sessionId: string, text: string): void;
  loadHistory(canvasId: string, sessionId?: string): Promise<void>;
  loadSessions(canvasId: string): Promise<void>;
  createSession(canvasId: string, data: Partial<AgentSession>): Promise<AgentSession | undefined>;
  updateSession(id: string, data: Partial<AgentSession>): Promise<void>;
  launch(canvasId: string, mode: "coding", body: CodingRunRequest,
    listener?: EventListener, onAccepted?: () => void): Promise<void>;
  reconnect(runId: string, listener?: EventListener): Promise<void>;
  refreshInbox(): Promise<void>;
  recoverRun(runId: string): Promise<void>;
  approve(runId: string, data: Approval): Promise<void>;
  answer(runId: string, data: Answer): Promise<void>;
  handleServerEvent(event: ServerEvent): void;
  reset(): void;
}
