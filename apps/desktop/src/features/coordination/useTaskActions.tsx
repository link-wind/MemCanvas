import { runtimeSync } from "../../runtime/runtimeSync";
import { formatErrorCode } from "./planValidation";
import { taskAttention } from "../bots/deskModel";
import { useDispatchReceipt } from "./useDispatchReceipt";
import { useEffect } from "react";
import type { CoordinationAttemptRecord, DraftPlanItemInput } from "../../api/types";
import { decisionKey } from "../../stores/useAgentThreadsStore";
import { reportError } from "../agents/dispatch";
import { emptyItem } from "./planInputs";
import { type useTaskEditor } from "./useTaskEditor";

export function useTaskActions(model: NonNullable<ReturnType<typeof useTaskEditor>>) {
  const {
    workspaceId, canvasId, bot, taskId, zh, onClose, onCreated, focusRequest, t, client, pushToast,
    inbox, replies, section, setSection, setMemoryRefresh, body, requestNumber, inspectNumber,
    snapshot, focusHandled, setPreview, showGoal, setLoading, busy, setBusy, saveGoal, goal, title,
    maxConcurrency, draftItems, setDraftItems, selectedRefs, draftAgent, canDraft, draftModel,
    editBase, editingActive, draftChanged, preview, editingActiveRef, setEditing,
    setInspectedAttemptId, inspectedInputs, setInspectedInputs, setInspectedEvidence, setMemoryCompare,
    setMsgTargetAttempt, composer, hydrateFromSnapshot, refresh,
  } = model;
  async function handleCreateGoal() {
    if (!client || !goal.trim() || busy) return;
    setBusy("create");
    try {
      const res = await client.createTask(canvasId, {
        goal: goal.trim(),
        title: title.trim() || undefined,
        bot_id: bot.id,
        source_session_id: bot.home_session_id,
        references: selectedRefs,
        items: draftItems.filter((i) => i.item_key.trim() && i.prompt.trim()),
        max_concurrency: maxConcurrency,
      });
      saveGoal(undefined);
      onCreated(res.task.id, goal.trim());
      runtimeSync.homeChanged(canvasId);

    } catch (err) {
      reportError(err);
    } finally {
      setBusy("");
    }
  }

  async function handlePreviewContext() {
    if (!client || !snapshot || busy || editingActive || !canDraft) return;
    setPreview(null);
    setBusy("preview");
    try {
      const p = await client.previewTaskDraftContext(snapshot.task.id, {
        coding_agent: draftAgent,
        model: draftModel.trim(),
      });
      setPreview(p);
    } catch (err) {
      reportError(err);
    } finally {
      setBusy("");
    }
  }

  async function handleGenerateDraft() {
    if (!client || !snapshot || busy || !preview) return;
    setPreview(null);
    setBusy("generate");
    try {
      const res = await client.generateTaskDraft(snapshot.task.id, {
        coding_agent: draftAgent,
        model: draftModel.trim(),
        context_digest: preview.context_digest,
      });
      setEditing(false);
      await refresh(snapshot.task.id, true);
      if (res.error) {
        pushToast(formatErrorCode(res.error as { code: string }, zh), "error");
      }
    } catch (err) {
      reportError(err);
    } finally {
      setBusy("");
    }
  }

  async function handleSaveDraft(action: "save" | "revise" | "cancel" | "reject", returnToChat = false) {
    if (!client || !snapshot || busy || draftChanged) return;
    setPreview(null);
    setBusy(action);
    try {
      const saved = await client.editTaskDraft(snapshot.task.id, {
        action,
        expected_revision: editBase?.revision ?? snapshot.draft.revision,
        ...(action === "save" || action === "revise"
          ? {
              title: title.trim() || undefined,
              goal: goal.trim() || undefined,
              max_concurrency: maxConcurrency,
              references: selectedRefs,
              items: draftItems,
            }
          : {}),
      });
      setEditing(false);
      await refresh(snapshot.task.id, true);
      if (returnToChat && !saved.draft.errors.length) onClose();
      runtimeSync.homeChanged(canvasId);
    } catch (err) {
      reportError(err);
    } finally {
      setBusy("");
    }
  }

  const receipt = useDispatchReceipt(workspaceId, canvasId, taskId, snapshot, matched => {
    if (!taskId) return;
    // A late receipt must not discard edits to a newer draft.
    if (matched && !editingActiveRef.current) setSection("execution");
    void refresh(taskId);
    runtimeSync.homeChanged(canvasId);
  });

  async function handleConfirm() {
    if (!client || !snapshot || busy || !canConfirm) return;
    setBusy("confirm");
    try {
      await receipt.confirm();
    } finally {
      setBusy("");
    }
  }

  async function handleGenerateMemoryCandidates() {
    if (!client || !snapshot || busy) return;
    setBusy("memory_candidates");
    try {
      const created = await client.generateMemoryCandidates(snapshot.task.id);
      setMemoryRefresh((v) => v + 1);
      setSection("memory");
      pushToast(
        created.length > 0
          ? t(`已生成 ${created.length} 条候选，请逐条审阅`, `Generated ${created.length} memory candidate(s) for review`)
          : t("暂无新的待审记忆候选", "No new memory candidates generated"),
        created.length > 0 ? "success" : "info",
      );
    } catch (err) {
      reportError(err);
    } finally {
      setBusy("");
    }
  }

  async function handleCompareNodeMemory(nodeId: string, attemptId?: string) {
    if (!client) return;
    try {
      const cmp = await client.compareMemoryVersion(canvasId, nodeId, { attemptId });
      setMemoryCompare({
        node_id: cmp.node_id,
        historical: cmp.historical,
        current: cmp.current,
        changed: cmp.changed,
      });
    } catch (err) {
      reportError(err);
    }
  }

  async function handleControl(action: "pause" | "resume" | "cancel") {
    if (!client || !snapshot || busy) return;
    setBusy(action);
    try {
      const epoch = runtimeSync.generation;
      const snap = await client.controlTask(snapshot.task.id, action);
      if (epoch !== runtimeSync.generation) return;
      if (hydrateFromSnapshot(snap, false)) {
        requestNumber.current++;
        setLoading(false);
      } else void refresh(snapshot.task.id);
      runtimeSync.homeChanged(canvasId);
    } catch (err) {
      reportError(err);
    } finally {
      setBusy("");
    }
  }

  async function handleItemAction(itemId: string, action: "verify" | "retry", expectedAttempt: number, attemptId: string) {
    if (!client || !snapshot || busy) return;
    setBusy(`${action}:${itemId}`);
    try {
      const epoch = runtimeSync.generation;
      const snap =
        action === "verify"
          ? await client.verifyTaskItem(snapshot.task.id, itemId, expectedAttempt, attemptId)
          : await client.retryTaskItem(snapshot.task.id, itemId, expectedAttempt, attemptId);
      if (epoch !== runtimeSync.generation) return;
      if (hydrateFromSnapshot(snap, false)) {
        requestNumber.current++;
        setLoading(false);
      } else void refresh(snapshot.task.id);

      runtimeSync.homeChanged(canvasId);
    } catch (err) {
      reportError(err);
    } finally {
      setBusy("");
    }
  }

  async function inspectAttempt(attempt: CoordinationAttemptRecord) {
    if (!client || !snapshot) return;
    const inspect = ++inspectNumber.current;
    setInspectedAttemptId(attempt.id);
    setInspectedInputs(null);
    setInspectedEvidence(null);
    setMemoryCompare(null);
    try {
      const [inputs, ev] = await Promise.all([
        client.getTaskInputs(snapshot.task.id, attempt.id),
        client.getTaskEvidence(snapshot.task.id, attempt.id),
      ]);
      if (inspect !== inspectNumber.current) return;
      setInspectedInputs(inputs);
      setInspectedEvidence(ev);
      requestAnimationFrame(() => body.current?.querySelector<HTMLElement>(".coord-inspector")?.focus());
    } catch (err) {
      reportError(err);
    }
  }

  function replyTo(id: string) {
    setMsgTargetAttempt(id);
    requestAnimationFrame(() => composer.current?.querySelector("textarea")?.focus());
  }

  type RuntimeRef = { node_id: string; title: string; working_rev: number; reason?: string };
  const manifest = inspectedInputs?.context_manifest as {
    selected_refs?: RuntimeRef[]; omitted_refs?: RuntimeRef[];
  } | undefined;
  const pendingDecisions = (snapshot?.pending_decisions ?? []).filter(item =>
    !["closed", "resolved", "rejected"].includes(replies[decisionKey(item)]));
  const draft = snapshot?.draft;
  const activePlan = snapshot?.active_plan;
  const visibleSection = !activePlan ? "draft" : section;
  const verified = snapshot?.items.filter((item) => item.status === "verified").length ?? 0;
  const needsDecision = (attempt: string) => pendingDecisions.some(dec => dec.attempt_id === attempt);
  const reviewCount = snapshot?.items.filter(item =>
    item.status === "awaiting_verification" && !needsDecision(item.attempt_id)).length ?? 0;
  const liveRequests = Object.entries(inbox).filter(([,entry]) =>
    entry.canvas_id === canvasId && entry.kind !== "decision" &&
    (!entry.task_id || entry.task_id === taskId) &&
    snapshot?.items.some(item => entry.run_id === item.run_id &&
      (!entry.attempt_id || entry.attempt_id === item.attempt_id)));
  const taskStatus = taskAttention(snapshot?.task.status ?? "", [
    ...(pendingDecisions.length ? ["decision"] : []),
    ...liveRequests.map(([,entry]) => entry.kind),
    ...(snapshot?.items.map(item => item.status) ?? []),
  ]);
  const canRevise = !["completed", "cancelled"].includes(snapshot?.task.status ?? "");
  useEffect(() => {
    if (body.current) body.current.scrollTop = 0;
  }, [visibleSection, activePlan?.id]);
  useEffect(() => {
    if (!focusRequest || focusRequest.task !== taskId || !snapshot || focusHandled.current === focusRequest) return;
    if (visibleSection !== "execution" && activePlan) {
      setSection("execution");
      return;
    }
    if (focusAssignment(focusRequest.attempt, focusRequest.interaction)) focusHandled.current = focusRequest;
  }, [focusRequest, taskId, visibleSection, activePlan, snapshot, inbox]);

  function focusAssignment(attempt: string, interaction?: string) {
    const el = Array.from(body.current?.querySelectorAll<HTMLElement>("[data-attempt],[data-interaction]") ?? [])
      .find(node => interaction ? node.dataset.interaction === interaction : node.dataset.attempt === attempt);
    if (!el) return false;
    el.focus({ preventScroll: true });
    el.scrollIntoView?.({ block: "center" });
    return true;
  }

  const legacyWorker = draftItems.some((item) => item.executor === "builtin");
  const canConfirm =
    !receipt.locked && !!draft &&
    draft.status === "draft" &&
    draft.items.length > 0 &&
    draft.errors.length === 0 &&
    !legacyWorker &&
    !editingActive;
  const readyCount = draft?.ready_batch_item_keys?.length ??
    Math.min(draft?.items.filter((item) => !item.depends_on.length).length ?? 0, maxConcurrency);
  const readyKeys = draft?.ready_batch_item_keys ?? draft?.items.filter(item => !item.depends_on.length)
    .slice(0, readyCount).map(item => item.item_key) ?? [];
  const simpleGoal = !!draft?.items.length && !showGoal && !preview && draft.status !== "cancelled" &&
    draft.status !== "rejected" && !draft.errors.length && !selectedRefs.length;
  const queuedCount = Math.max(0, (draft?.items.length ?? 0) - readyCount);
  const watchableSessions = (snapshot?.items ?? [])
    .slice().sort((a, b) => Number(b.status === "running") - Number(a.status === "running"))
    .map((i) => i.session_id)
    .filter((id): id is string => !!id);

  function addItemRow() {
    setEditing(true);
    setDraftItems(prev => {
      let n = prev.length + 1;
      while (prev.some(row => row.item_key === "item_" + n)) n++;
      return [...prev, emptyItem(n, draftAgent, draftModel.trim())];
    });
  }

  function updateItem(idx: number, patch: Partial<DraftPlanItemInput>) {
    setEditing(true);
    setDraftItems(prev => prev.map((it, i) => {
      if (i === idx) return { ...it, ...patch };
      const key = prev[idx].item_key;
      if (patch.item_key !== undefined && it.depends_on.includes(key) && prev.filter(p => p.item_key === key).length === 1) {
        return { ...it, depends_on: it.depends_on.map(dep => dep === key ? patch.item_key! : dep) };
      }
      return it;
    }));
  }

  function removeItem(idx: number) {
    setEditing(true);
    setDraftItems((prev) => prev.filter((_, i) => i !== idx));
  }
  return {
    ...model, handleCreateGoal, handlePreviewContext, handleGenerateDraft, handleSaveDraft, receipt,
    handleConfirm, handleGenerateMemoryCandidates, handleCompareNodeMemory, handleControl,
    handleItemAction, inspectAttempt, replyTo, manifest, pendingDecisions, draft, activePlan,
    visibleSection, verified, needsDecision, reviewCount, liveRequests, taskStatus, canRevise,
    focusAssignment, legacyWorker, canConfirm, readyCount, readyKeys, simpleGoal, queuedCount,
    watchableSessions, addItemRow, updateItem, removeItem,
  };
}
