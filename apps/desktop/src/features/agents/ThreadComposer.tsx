import { useEntityField } from "../../stores/keyed";
import { NoteSender, withNotes, withoutSent, type DiffNote } from "../chat/diffNotes";
import { MinimalComposer } from "../chat/MinimalComposer";
import { useContext, useImperativeHandle, useState } from "react";
import type { AgentSession, CodingPermissionMode } from "../../api/types";
import { Button } from "../../components/ui";
import { scope } from "../../runtime/runRegistry";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useCanvasStore, isCanvasReadOnly } from "../../stores/useCanvasStore";
import { codingRunOptions } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { AgentModelPicker } from "./AgentModelPicker";
import { reportError } from "./dispatch";

import { useModalStore } from "../../stores/useModalStore";

export function ThreadComposer({
  session,
  compact = false,
  parallel = false,
  onCommands,
}: {
  session: AgentSession;
  compact?: boolean;
  parallel?: boolean;
  onCommands?: () => void;
}) {
  const { client, locale, codingAgents, repoStatus, preferredCodingAgent, discoveringCodingAgents } =
    useWorkspaceStore();
  const zh = locale === "zh";
  const prompt = useAgentThreadsStore((s) => s.draftsBySession[session.id] ?? "");
  const notes = useAgentThreadsStore((s) => s.notesBySession[session.id])?.filter((n) => n.attached) ?? [];
  const outgoing = withNotes(prompt, notes);
  const runId = useAgentThreadsStore((s) => s.activeRunBySession[session.id]);
  const readOnly = useCanvasStore(isCanvasReadOnly);
  const threads = useAgentThreadsStore.getState();
  const [starting, setStarting] = useState(false);
  const draft = useAgentThreadsStore((s) => s.composerBySession[session.id]);
  const transport = draft?.transport ?? "auto";
  const turn = useEntityField(useAgentThreadsStore, "runsById", runId, "codexTurn");
  const [steering, setSteering] = useState(false);
  const requested = turn?.permission_mode ?? draft?.permission ?? "read-only";
  // Older sessions keep their transcript. Pin the local agent only on an explicit choice or send.
  const executor = session.executor === "builtin" ? preferredCodingAgent : session.executor;
  const customModel = draft?.model ?? (session.executor === "builtin" ? "" : session.model);
  const setPermission = (permission: CodingPermissionMode) => threads.configure(session.id, { permission });
  const [changing, setChanging] = useState(false);
  const adapter = codingAgents.find((a) => a.id === executor);
  const options = codingRunOptions(adapter, transport, requested);
  const git = !!repoStatus?.is_git_repo;
  const permissions = git
    ? options.permissions
    : options.permissions.filter((p) => p === "read-only" && (executor === "codex" || executor === "claude"));
  const permission = permissions.includes(requested) ? requested : permissions[0];
  const otherActive = useAgentThreadsStore((s) =>
    Object.keys(s.activeRunBySession).some(
      (id) => id !== session.id && s.sessionsById[id]?.canvas_id === session.canvas_id,
    ),
  );
  const automatic = permission !== "read-only" && (parallel || otherActive) ? "worktree" : "direct";
  const location = git ? (draft?.location ?? automatic) : "direct";
  const supported = adapter?.available && !!permission;
  const model = options.supportsModel ? customModel.trim() : "";
  const unavailable = !supported || readOnly || starting || changing || !!runId;
  const disabled = !outgoing.trim() || unavailable;
  const sender = useContext(NoteSender);
  useImperativeHandle(sender, () => (fileNotes) => send(fileNotes));

  async function steer() {
    if (!runId || !turn?.can_steer || !client || steering || !outgoing.trim() || readOnly) return;
    const { current } = scope();
    setSteering(true);
    try {
      const result = await client.steerCodex(runId, session.id, turn.turn_id, outgoing);
      if (!current()) return;
      if (!result.accepted || result.turn_id !== turn.turn_id)
        throw new Error(zh ? "指令未确认" : "Input not acknowledged");
      threads.editNotes(session.id, (prev) => withoutSent(prev, notes));
      const store = useAgentThreadsStore.getState();
      if (store.draftsBySession[session.id] === prompt) store.setDraft(session.id, "");
      useWorkspaceStore
        .getState()
        .pushToast(zh ? "Codex 已收到补充指令" : "Codex received your input", "info");
    } catch (err) {
      if (current()) reportError(err);
    } finally {
      setSteering(false);
    }
  }

  async function send(fileNotes?: DiffNote[]) {
    const originCanvas = useCanvasStore.getState().activeCanvasId;
    const { current } = scope();
    if (unavailable || session.archived || (originCanvas && originCanvas !== session.canvas_id)) {
      if (fileNotes)
        reportError(new Error(zh ? "当前无法发送，请稍后重试" : "Composer unavailable. Try again later."));
      return;
    }
    const sent = fileNotes ?? notes;
    setStarting(true);
    const body = {
      prompt: fileNotes ? withNotes("", fileNotes) : outgoing,
      session_id: session.id,
      focused_node_id: session.bound_node_ids[0],
      permission_mode: permission,
    };
    try {
      if (session.executor !== executor || session.model !== model)
        await threads.updateSession(session.id, { executor, model });
      if (
        useCanvasStore.getState().activeCanvasId !== originCanvas ||
        !current() ||
        !useAgentThreadsStore.getState().sessionsById[session.id]
      )
        return;
      const request = {
        ...body,
        coding_agent: executor,
        execution_location: location,
        transport: options.transport,
        model: model || undefined,
      } as const;
      if (sent.length) {
        await threads.launch(session.canvas_id, "coding", request, undefined, () => {
          threads.editNotes(session.id, (prev) => withoutSent(prev, sent));
          if (!fileNotes && useAgentThreadsStore.getState().draftsBySession[session.id] === prompt)
            threads.setDraft(session.id, "");
        });
      } else {
        await threads.launch(session.canvas_id, "coding", request);
      }
      if (
        client === useWorkspaceStore.getState().client &&
        useCanvasStore.getState().activeCanvasId === session.canvas_id
      ) {
        void useWorkspaceStore.getState().refreshRepoStatus(session.canvas_id);
        void useCanvasStore.getState().refreshActiveCanvas();
      }
    } catch (err) {
      reportError(err);
    } finally {
      setStarting(false);
    }
  }

  return (
    <MinimalComposer
      session={session}
      compact={compact}
      zh={zh}
      prompt={prompt}
      running={!!runId}
      turn={turn}
      agentModel={(adapter?.name ?? executor) + " · " + (model || (zh ? "默认模型" : "Default model"))}
      permissions={permissions}
      permission={permission}
      onPermission={setPermission}
      disabled={disabled}
      steerDisabled={!outgoing.trim() || readOnly || steering}
      onSend={() => void send()}
      onSteer={steer}
      onCommands={onCommands}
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
            if (!result.cancelled) void threads.loadHistory(session.canvas_id, session.id).catch(reportError);
          })
          .catch(reportError)
      }
      picker={
        <AgentModelPicker
          session={session}
          executor={executor}
          options={options}
          permission={permission}
          location={location}
          customModel={customModel}
          changing={changing}
          setChanging={setChanging}
          disabled={!!runId || starting}
        />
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
  );
}
