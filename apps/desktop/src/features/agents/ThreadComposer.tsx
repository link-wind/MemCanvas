import { ContextPreview, usePreviousTurn } from "../chat/HandoffRow";
import { useAgentCatalogEntry } from "../../stores/useCatalogStore";
import { rememberedModel, resolveModel } from "../modelCatalog";
import { defaultEffort } from "../chat/composer/EffortSlider";
import { deliver } from "../../stores/threadDelivery";
import { composingDraft } from "../chat/composer/imeGuard";
import { useContext, useEffect, useImperativeHandle, useState } from "react";
import type { AgentSession, CodingPermissionMode } from "../../api/types";
import { Button } from "../../components/ui";
import { scope } from "../../runtime/runRegistry";
import { useEntityEntry, useEntityField } from "../../stores/keyed";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { isCanvasReadOnly, useCanvasStore } from "../../stores/useCanvasStore";
import { codingRunOptions } from "../../stores/useInspectorStore";
import { useModalStore } from "../../stores/useModalStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { HostMcpNotice } from "../chat/HostMcpNotice";
import { ComposerTrayStack } from "../chat/ComposerTrayStack";
import type { ModelChoice } from "../chat/composer/ModelEffortSwitcher";
import { ComposerCard } from "../chat/composer/ComposerCard";
import {
  ready, EMPTY_ATTACHMENTS,
  EMPTY_MEMORY_REFS,
  serializeOutgoingPrompt,
  useComposerMediaStore,
} from "../chat/composer/useComposerMediaStore";
import { NoteSender, withNotes, withoutSent, type DiffNote } from "../chat/diffNotes";
import { reportError } from "./dispatch";

export function ThreadComposer({
  session: initial,
  compact = false,
  parallel = false,
  onStartPlanWithRefs,
}: {
  session: AgentSession;
  compact?: boolean;
  parallel?: boolean;
  onStartPlanWithRefs?: (ids: string[], goal: string) => void;
}) {
  const { client, locale, codingAgents, repoStatus, preferredCodingAgent, discoveringCodingAgents,
    lastUsedAgent, lastUsedModels, lastUsedEfforts } = useWorkspaceStore();
  const session = useEntityEntry(useAgentThreadsStore, "sessionsById", initial.id) ?? initial;
  const zh = locale === "zh";
  const prompt = useAgentThreadsStore((s) => s.draftsBySession[session.id] ?? "");
  const notes = useAgentThreadsStore((s) => s.notesBySession[session.id])?.filter((n) => n.attached) ?? [];
  const attachments = useComposerMediaStore(
    (s) => s.attachmentsBySession[session.id] ?? EMPTY_ATTACHMENTS,
  );
  const memoryRefs = useComposerMediaStore(
    (s) => s.memoryRefsBySession[session.id] ?? EMPTY_MEMORY_REFS,
  );
  const replyTarget = useComposerMediaStore(s => s.replyBySession[session.id]);
  const outgoing = serializeOutgoingPrompt(prompt, notes, memoryRefs, replyTarget);
  const blocked = attachments.some(item => !ready(item));
  const hasDraft = !!outgoing.trim() || !!attachments.length;
  const runId = useEntityEntry(useAgentThreadsStore, "activeRunBySession", session.id);
  useEffect(() => {
    void useAgentThreadsStore.getState().refreshQueue(session.id).catch(reportError);
  }, [client, session.id]);
  const readOnly = useCanvasStore(isCanvasReadOnly);
  const threads = useAgentThreadsStore.getState();
  const [starting, setStarting] = useState(false);
  const draft = useAgentThreadsStore((s) => s.composerBySession[session.id]);
  const transport = draft?.transport ?? "auto";
  const turn = useEntityField(useAgentThreadsStore, "runsById", runId, "codexTurn");
  const [held, setHeld] = useState(false);
  const previous = usePreviousTurn(session.id, runId);
  const reset = !!draft?.resetContext;
  const canSteer = !!runId && !!turn?.can_steer && !reset && !previous?.foreign(session);
  useEffect(() => {
    // Hold the modifier across the gap between run launch and the driver's turn/started event.
    if (!runId) return;
    const preview = (e: KeyboardEvent) => setHeld(e.metaKey || e.ctrlKey);
    const reset = () => setHeld(false);
    window.addEventListener("keydown", preview);
    window.addEventListener("keyup", preview);
    window.addEventListener("blur", reset);
    return () => {
      window.removeEventListener("keydown", preview);
      window.removeEventListener("keyup", preview);
      window.removeEventListener("blur", reset);
      reset();
    };
  }, [runId]);

  const [posting, setPosting] = useState(false);
  const requested = draft?.permission ?? turn?.permission_mode ?? "read-only";
  // Older sessions keep their transcript. Pin the local agent only on an explicit choice or send.
  const executor = session.executor === "builtin" ? lastUsedAgent ?? preferredCodingAgent : session.executor;
  const instance = session.executor === executor ? session.provider_instance_id ?? executor : executor;
  const catalogEntry = useAgentCatalogEntry(executor, instance);
  const chosen = draft?.model?.trim() || session.model?.trim() ||
    rememberedModel(catalogEntry, lastUsedModels[executor]) || resolveModel(catalogEntry)?.id || "";
  const resolvedModel = resolveModel(catalogEntry, chosen);
  const rememberedEffort = lastUsedEfforts[executor];
  const setPermission = (permission: CodingPermissionMode) => threads.configure(session.id, { permission });
  const [changing, setChanging] = useState(false);
  const adapter = codingAgents.find((a) => a.id === executor);
  const options = codingRunOptions(adapter, transport, requested);
  const git = !!repoStatus?.is_git_repo;
  const boundFolder = !!repoStatus?.bound && !!repoStatus?.repo_root;
  const permissions = (git || boundFolder)
    ? options.permissions
    : options.permissions.filter((p) => p === "read-only");
  const permission = permissions.includes(requested) ? requested : permissions[0];
  const otherActive = useAgentThreadsStore((s) =>
    Object.keys(s.activeRunBySession).some(
      (id) => id !== session.id && s.sessionsById[id]?.canvas_id === session.canvas_id,
    ),
  );
  const automatic = permission !== "read-only" && (parallel || otherActive) ? "worktree" : "direct";
  const location = git ? (draft?.location ?? automatic) : "direct";
  const supported = adapter?.available && !!permission;
  const model = options.supportsModel ? chosen : "";
  const reasoning_effort = options.supportsModel
    ? draft?.reasoning_effort ?? (session.reasoning_effort?.trim() ||
      (resolvedModel?.efforts.includes(rememberedEffort) ? rememberedEffort : defaultEffort(catalogEntry, resolvedModel)))
    : null;
  const unavailable = blocked || !supported || readOnly || session.archived || posting || changing || (starting && !runId);
  const delivery = useAgentThreadsStore(s => s.deliveryBySession[session.id]);
  const disabled = !hasDraft || unavailable || delivery?.status === "sending";
  const sender = useContext(NoteSender);
  useImperativeHandle(sender, () => (fileNotes) => send(fileNotes));

  async function save(choice: ModelChoice) {
    const { current } = scope();
    if (!client || changing || readOnly || session.archived) return false;
    setChanging(true);
    try {
      await threads.updateSession(session.id, choice);
      if (!current() || !useAgentThreadsStore.getState().sessionsById[session.id]) return false;
      useWorkspaceStore.getState().rememberModelChoice(choice);
      threads.configure(session.id, {
        model: choice.model,
        reasoning_effort: choice.reasoning_effort,
        ...(choice.executor !== executor ? { transport: "auto", permission: "read-only" } as const : {}),
      });
      return true;
    } catch (error) {
      if (current()) reportError(error);
      return false;
    } finally {
      setChanging(false);
    }
  }

  const effectivePrompt = outgoing.trim()
    ? outgoing
    : zh
      ? "请查看附件。"
      : "Please inspect the attached files.";
  const attachmentPayload = attachments.map(
    ({ id, name, media_type, size_bytes, kind, line_count, preview_text }) => ({
      id,
      name,
      media_type,
      size_bytes,
      kind,
      line_count,
      preview_text,
    }),
  );

  const request = {
    prompt: effectivePrompt,
    ...(reset && { reset_context: true }),
    focused_node_id: session.bound_node_ids[0],
    permission_mode: permission,
    coding_agent: executor,
    ...(instance !== executor && { provider_instance_id: instance }),
    execution_location: location,
    transport: options.transport,
    model: model || undefined,
    reasoning_effort,
    ...(attachmentPayload.length ? { attachments: attachmentPayload } : {}),
  } as const;

  function accepted(sent: DiffNote[], consumeDraft: boolean) {
    if (reset) threads.configure(session.id, { resetContext: false });
    if (sent.length) threads.editNotes(session.id, (prev) => withoutSent(prev, sent));
    if (consumeDraft) {
      useComposerMediaStore.getState().pushHistory(session.id, prompt);
      const media = useComposerMediaStore.getState();
      if (replyTarget && media.replyBySession[session.id] === replyTarget) media.setReplyTarget(session.id);
      if (composingDraft(session.id)) return;
      if ((media.attachmentsBySession[session.id] ?? EMPTY_ATTACHMENTS) === attachments &&
          (media.memoryRefsBySession[session.id] ?? EMPTY_MEMORY_REFS) === memoryRefs) {
        media.clearAttachments(session.id);
        media.clearMemoryRefs(session.id);
      }
      if (useAgentThreadsStore.getState().draftsBySession[session.id] === prompt) {
        threads.setDraft(session.id, "");
      }
    }
  }

  async function followUp(steer: boolean) {
    if (blocked || !runId || !client || posting || readOnly || session.archived) return;
    if (steer ? (!turn?.can_steer || !outgoing.trim()) : (!hasDraft || unavailable)) return;
    const { current } = scope();
    setPosting(true);
    try {
      if (steer && turn) {
        const result = await client.steerTurn(runId, session.id, turn.turn_id, outgoing);
        if (!current()) return;
        if (!result.accepted || result.turn_id !== turn.turn_id || result.run_id !== runId) {
          throw new Error(zh ? "指令未确认" : "Input not acknowledged");
        }
        useWorkspaceStore.getState().pushToast(zh ? "已收到补充指令" : "Input received", "info");
      } else {
        await client.enqueueTurn(session.id, request);
        if (!current()) return;
        void threads.refreshQueue(session.id).catch(reportError);
      }
      accepted(notes, true);
    } catch (err) {
      if (current()) reportError(err);
    } finally {
      setPosting(false);
    }
  }

  async function send(fileNotes?: DiffNote[]) {
    const originCanvas = useCanvasStore.getState().activeCanvasId;
    const { current } = scope();
    if (delivery?.status === "sending" || unavailable || runId || (originCanvas && originCanvas !== session.canvas_id)) {
      if (fileNotes) {
        reportError(new Error(zh ? "当前无法发送，请稍后重试" : "Composer unavailable. Try again later."));
      }
      return;
    }
    const sent = fileNotes ?? notes;
    setStarting(true);
    const body = {
      ...request,
      idempotency_key: crypto.randomUUID(),
      session_id: session.id,
      prompt: fileNotes ? withNotes("", fileNotes) : effectivePrompt,
      ...(fileNotes ? { attachments: undefined } : {}),
    };
    const needsCallback = reset || !!replyTarget || sent.length > 0 || attachments.length > 0 || memoryRefs.length > 0;
    try {
      await deliver(body, async () => {
        if (
          session.executor !== executor ||
          session.model !== model ||
          (session.reasoning_effort ?? null) !== reasoning_effort
        ) {
          await threads.updateSession(session.id, { executor, model, reasoning_effort });
        }
        if (
          useCanvasStore.getState().activeCanvasId !== originCanvas ||
          !current() ||
          !useAgentThreadsStore.getState().sessionsById[session.id]
        ) {
          return;
        }
        if (model) useWorkspaceStore.getState().rememberModelChoice({ executor, model, reasoning_effort });
        if (needsCallback) {
          await threads.launch(session.canvas_id, "coding", body, undefined, () =>
            accepted(sent, !fileNotes),
          );
        } else {
          await threads.launch(session.canvas_id, "coding", body);
          if (!fileNotes) useComposerMediaStore.getState().pushHistory(session.id, prompt);
        }
        if (
          client === useWorkspaceStore.getState().client &&
          useCanvasStore.getState().activeCanvasId === session.canvas_id
        ) {
          void useWorkspaceStore.getState().refreshRepoStatus(session.canvas_id);
          void useCanvasStore.getState().refreshActiveCanvas();
        }
      }, fileNotes ? body.prompt : prompt);
    } catch (err) {
      reportError(err);
    } finally {
      setStarting(false);
    }
  }

  return (
    <>
      <HostMcpNotice key={session.id} id={session.id} runId={runId} zh={zh} />
      <ComposerTrayStack held={held && canSteer} sessionId={session.id} zh={zh} />
      <ContextPreview session={session} previous={previous} model={model} effort={reasoning_effort}
        zh={zh} reset={reset} onCancel={() => threads.configure(session.id, { resetContext: false })} />
      <ComposerCard
        key={session.id}
        canvasId={session.canvas_id}
        compact={compact}
        prompt={prompt}
        notes={notes}
        hasDraft={hasDraft}
        onStartPlanWithRefs={onStartPlanWithRefs}
        options={{
          zh,
          sessionId: session.id,
          running: !!runId,
          executor,
          provider_instance_id: instance,
          model,
          reasoning_effort,
          supportsModel: !!options.supportsModel,
          location,
          permissions,
          permission,
          onPermission: setPermission,
          changing,
          save,
        }}
        held={held}
        canSteer={canSteer}
        disabled={disabled}
        steerDisabled={blocked || !outgoing.trim() || readOnly || posting || session.archived}
        onSend={() => void send()}
        onQueue={() => void followUp(false)}
        onSteer={() => void followUp(true)}
        onStop={() =>
          runId &&
          void client
            ?.cancelAgentRun(runId)
            .then((result) => {
              if (client !== useWorkspaceStore.getState().client) return;
              useWorkspaceStore
                .getState()
                .pushToast(
                  result.cancelled
                    ? zh
                      ? "已请求停止"
                      : "Stop requested"
                    : zh
                      ? "运行已结束或不可用"
                      : "Run ended or unavailable",
                  "info",
                );
              if (!result.cancelled) {
                void threads.loadHistory(session.canvas_id, session.id).catch(reportError);
              }
            })
            .catch(reportError)
        }
        notice={
          !supported && (
            <div
              className="flex flex-wrap items-center gap-1 px-1 pt-1 text-xs text-ink-secondary"
              role="status"
            >
              {discoveringCodingAgents ? (
                zh ? (
                  "正在检测本机 Agent，可先输入目标"
                ) : (
                  "Checking local agents. You can draft now."
                )
              ) : !adapter?.available ? (
                <>
                  {zh ? "未检测到所选 Agent" : "Selected agent not detected"}
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => useModalStore.getState().openSettingsModal("coding", executor)}
                  >
                    {zh ? "配置本机 Agent" : "Configure local agents"}
                  </Button>
                </>
              ) : (
                <Button size="sm" variant="ghost" onClick={() => useModalStore.getState().openWorkspaceModal()}>
                  {zh ? "打开 Git 项目以运行 Agent" : "Open a Git project to run an agent"}
                </Button>
              )}
            </div>
          )
        }
      />
    </>
  );
}
