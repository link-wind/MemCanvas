import { runtimeSync } from "../../runtime/runtimeSync";
import { useSessionDraft } from "../../stores/useSessionDraft";
import { useCallback, useEffect, useRef, useState } from "react";
import type {
  CoordinationEventRecord, DraftPlanItemInput, TaskDraftContextPreview, TaskReferenceInput,
  TaskSnapshot, WorkbenchBot,
} from "../../api/types";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { inboxKey, useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { reportError } from "../agents/dispatch";

export function useTaskEditor({
  workspaceId = "",
  canvasId,
  bot,
  taskId,
  initialNodeIds,
  initialGoal,
  initialSection = "execution",
  zh,
  onClose,
  onCreated,
  onOpenSession,
  onWatchPair,
  onSnapshot,
  focusRequest,
}: {
  workspaceId?: string;
  canvasId: string;
  bot: WorkbenchBot;
  taskId: string | null;
  initialNodeIds?: string[];
  initialGoal?: string;
  initialSection?: "draft" | "execution";
  zh: boolean;
  onClose: () => void;
  onCreated: (newTaskId: string, createdGoal: string) => void;
  onOpenSession: (sessionId: string) => void;
  onSnapshot?: (snapshot: TaskSnapshot) => void;
  focusRequest?: { task: string; attempt: string; interaction?: string };
  onWatchPair?: (pair: [string, string]) => void;
}) {
  const t = (cn: string, en: string) => (zh ? cn : en);
  const { client, preferredCodingAgent, codingAgents, pushToast } = useWorkspaceStore();
  const activePage = useWorkspaceStore((s) => s.activePage);
  const inbox = useAgentThreadsStore((s) => s.inboxById);
  const replies = useAgentThreadsStore((s) => s.replies);
  const [section, setSection] = useState<"execution" | "draft" | "memory">(initialSection);
  const [memoryRefresh, setMemoryRefresh] = useState(0);
  const body = useRef<HTMLDivElement>(null);
  const requestNumber = useRef(0);
  const inspectNumber = useRef(0);
  const nodes = useCanvasStore((s) => s.detail?.canvas.id === canvasId ? s.detail.nodes : undefined)?.filter((n) => n.status === "active") ?? [];
  const home = useAgentThreadsStore(s => s.sessionsById[bot.home_session_id]);
  const homeModel = useAgentThreadsStore(s => s.composerBySession[bot.home_session_id]?.model ?? home?.model);
  const defaultAgent = home && home.executor !== "builtin" ? home.executor : preferredCodingAgent;

  const [snapshot, setSnapshot] = useState<TaskSnapshot | null>(null);
  const focusHandled = useRef<typeof focusRequest>(undefined);
  const [reviewed, setPreview] = useState<TaskDraftContextPreview | null>(null);
  const [showGoal, setShowGoal] = useState(false);
  const [cancelPrompt, setCancelPrompt] = useState(false);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<string>("");

  // Goal & draft editing state
  const [saved, saveGoal] = useSessionDraft<{
    goal: string; title: string; maxConcurrency: number; refs: TaskReferenceInput[];
  } | undefined>(["goal", canvasId, bot.id], undefined, canvasId);
  const [goal, setGoal] = useState(taskId ? "" : saved?.goal || initialGoal || "");
  const [title, setTitle] = useState(taskId ? "" : saved?.title ?? "");
  const [maxConcurrency, setMaxConcurrency] = useState(taskId ? 2 : saved?.maxConcurrency ?? 2);
  const [draftItems, setDraftItems] = useState<DraftPlanItemInput[]>([]);
  const [selectedRefs, setSelectedRefs] = useState<TaskReferenceInput[]>(taskId ? [] : saved?.refs ?? []);
  const workingRev = useCanvasStore(s => s.detail?.canvas.id === canvasId ? s.detail.canvas.working_rev : undefined);
  useEffect(() => {
    if (!taskId) saveGoal({ goal, title, maxConcurrency, refs: selectedRefs });
  }, [goal, title, maxConcurrency, selectedRefs, taskId, saveGoal]);
  const [planner, setPlanner] = useState<"codex" | "claude" | null>(null);
  const draftAgent = planner ?? (defaultAgent === "claude" ? "claude" : "codex");
  const canDraft = codingAgents.some(a => a.id === draftAgent && a.available);
  const [modelChoice, setDraftModel] = useState<string | null>(null);
  const draftModel = modelChoice ?? (home?.executor === draftAgent ? homeModel ?? "" : "");
  const [editBase, setEditBase] = useState<TaskSnapshot["draft"] | null>(null);
  const editingActive = !!editBase;
  const draftChanged = !!editBase && !!snapshot && (editBase.revision !== snapshot.draft.revision ||
    editBase.status !== snapshot.draft.status || editBase.plan_digest !== snapshot.draft.plan_digest);
  const preview = reviewed && !editingActive && reviewed.task_id === snapshot?.task.id &&
    reviewed.draft_revision === snapshot.draft.revision &&
    reviewed.draft_status === snapshot.draft.status &&
    reviewed.model_processing_scope.provider === draftAgent &&
    reviewed.model_processing_scope.model === draftModel.trim() ? reviewed : null;
  const editingActiveRef = useRef(false);
  const setEditing = useCallback((value: boolean) => {
    if (value) setPreview(null);
    editingActiveRef.current = value;
    setEditBase(previous => value ? previous ?? snapshot?.draft ?? null : null);
  }, [snapshot?.draft]);

  // Per-attempt evidence/inputs inspector & directed messaging
  const [inspectedAttemptId, setInspectedAttemptId] = useState<string | null>(null);
  const [inspectedInputs, setInspectedInputs] = useState<Record<string, unknown> | null>(null);
  const [inspectedEvidence, setInspectedEvidence] = useState<Record<string, unknown> | null>(null);
  const [memoryCompare, setMemoryCompare] = useState<{
    node_id: string;
    historical: Record<string, unknown> | null;
    current: Record<string, unknown> | null;
    changed: boolean;
  } | null>(null);
  const [msgTargetAttempt, setMsgTargetAttempt] = useState<string>("");
  const composer = useRef<HTMLDivElement>(null);
  const [lastMsgReceipt, setLastMsgReceipt] = useState<CoordinationEventRecord | null>(null);

  const hydrateFromSnapshot = useCallback((snap: TaskSnapshot, forceItems = false) => {
    if (!runtimeSync.acceptSnapshot(snap.task.canvas_id, "task:" + snap.task.id, snap.state_rev)) return;
    setSnapshot(snap);
    if (forceItems) setShowGoal(false);
    if (forceItems || !editingActiveRef.current) {
      setGoal(snap.draft?.goal ?? snap.task.goal);
      setTitle(snap.draft?.title ?? snap.task.title);
      setMaxConcurrency(snap.draft?.max_concurrency ?? 2);
      setDraftItems(snap.draft?.items ?? []);
      setSelectedRefs(snap.task.references ?? []);
    }
    return true;
  }, []);

  const refresh = useCallback(
    async (id: string, forceItems = false) => {
      if (!client) return;
      const request = ++requestNumber.current;
      setLoading(true);
      try {
        const current = () => request === requestNumber.current;
        const snap = await runtimeSync.readTask(client, canvasId, id, current);
        if (!snap || !current()) return;
        if (!hydrateFromSnapshot(snap, forceItems)) return;
        const threads = useAgentThreadsStore.getState();
        if (snap.inbox.some(i => !threads.inboxById[inboxKey(i)])) {
          void threads.refreshInbox().catch(reportError);
        }
        if (snap.items.some(i => i.session_id && !threads.sessionsById[i.session_id])) {
          void threads.loadSessions(canvasId).catch(reportError);
        }
      } catch (err) {
        if (request === requestNumber.current) reportError(err);
      } finally {
        if (request === requestNumber.current) setLoading(false);
      }
    },
    [canvasId, client, hydrateFromSnapshot],
  );

  useEffect(() => {
    if (!taskId) return;
    void refresh(taskId);
    const release = runtimeSync.onTask(taskId, () => void refresh(taskId));
    return () => {
      requestNumber.current++;
      release();
    };
  }, [taskId, refresh]);

  const received = useRef<string[] | undefined>(undefined);
  useEffect(() => {
    if (!initialNodeIds?.length || received.current === initialNodeIds || (taskId && !snapshot)) return;
    received.current = initialNodeIds;
    if (snapshot && ["completed", "cancelled"].includes(snapshot.task.status)) {
      pushToast(t("任务已结束，请从画布另起草案", "The task is closed. Start a new draft."), "info");
      return;
    }
    setSelectedRefs(previous => [
      ...previous,
      ...initialNodeIds.filter(id => !previous.some(r => r.kind === "node" &&
        (r.ref === id || r.ref === canvasId + "@HEAD:" + id || (!r.ref && !r.version && r.node_id === id))))
        .map(ref => ({ kind: "node" as const, ref })),
    ]);
    setSection("draft");
    if (snapshot) setEditing(true);
  }, [initialNodeIds, canvasId, taskId, snapshot, setEditing, pushToast]);

  const deskTool = useWorkspaceStore(s => s.deskTool);
  const page = deskTool ?? activePage;
  const lastPage = useRef(page);
  useEffect(() => {
    if (page === "bots" && lastPage.current === "files" && taskId) void refresh(taskId);
    lastPage.current = page;
  }, [page, refresh, taskId]);

  useEffect(() => {
    if (snapshot) onSnapshot?.(snapshot);
  }, [snapshot, onSnapshot]);

  return {
    workspaceId, canvasId, bot, taskId, initialGoal, zh, onClose, onCreated, onOpenSession,
    onWatchPair, focusRequest, t, client, codingAgents, pushToast, inbox, replies, section, setSection,
    memoryRefresh, setMemoryRefresh, body, requestNumber, inspectNumber, nodes, defaultAgent, snapshot,
    focusHandled, setPreview, showGoal, setShowGoal, cancelPrompt, setCancelPrompt, loading,
    setLoading, busy, setBusy, saved, saveGoal, goal, setGoal, title, setTitle, maxConcurrency,
    setMaxConcurrency, draftItems, setDraftItems, selectedRefs, setSelectedRefs, workingRev,
    setPlanner, draftAgent, canDraft, setDraftModel, draftModel, editBase, editingActive, draftChanged,
    preview, editingActiveRef, setEditing, inspectedAttemptId, setInspectedAttemptId, inspectedInputs,
    setInspectedInputs, inspectedEvidence, setInspectedEvidence, memoryCompare, setMemoryCompare,
    msgTargetAttempt, setMsgTargetAttempt, composer, lastMsgReceipt, setLastMsgReceipt,
    hydrateFromSnapshot, refresh,
  };
}
