import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { isCanvasReadOnly, useCanvasStore } from "../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { useSessionDraft } from "../../stores/useSessionDraft";
import { X } from "lucide-react";
import { Button } from "../../components/ui";
import type { NodeKind } from "../../api/types";

export function memoryKind(kind: NodeKind, zh: boolean) {
  return zh ? ({ module: "模块", decision: "决策", evidence: "证据", reference: "引用", claim: "观点",
    artifact: "产物", question: "问题", capsule: "胶囊" })[kind] : kind;
}

const emptySelection: string[] = [];
export function useMemorySelection() {
  return useSessionDraft(["memory", "selection"], emptySelection);
}

// Only recognize references to active records on this canvas. The user must
// explicitly choose to take these into the shared plan before any draft call.
export function ChatReferences({ sessionId, zh, start }: {
  sessionId: string; zh: boolean; start: (ids: string[], goal: string) => void;
}) {
  const draft = useAgentThreadsStore(s => s.draftsBySession[sessionId] ?? "");
  const detail = useCanvasStore(s => s.detail);
  if (!detail || !draft.trim()) return null;
  if (!draft.includes("@HEAD:")) return <div className="desk-chat-refs">
    <button className="desk-link" onClick={() => start([], draft.trim())}>
      {zh ? "用这段话起草分工" : "Plan from this message"}
    </button>
  </div>;
  const refs = detail.nodes.flatMap(node => {
    if (node.status !== "active") return [];
    const token = `@[${node.title}](${detail.canvas.id}@HEAD:${node.id})`;
    return draft.includes(token) ? [{ node, token }] : [];
  });
  if (!refs.length) return null;
  const goal = refs.reduce((text, r) => text.replaceAll(r.token, ""), draft).trim();
  return <div className="desk-chat-refs">
    {refs.map(({ node, token }) => <div key={node.id}>
      <button title={node.title} onClick={() => useWorkspaceStore.getState().focusCanvasNode(node.id, detail.canvas.id)}>
        {memoryKind(node.kind, zh)} · {node.title} · r{detail.canvas.working_rev}
      </button>
      <button aria-label={(zh ? "移除引用 " : "Remove reference ") + node.title}
        onClick={() => useAgentThreadsStore.getState().setDraft(sessionId, draft.replaceAll(token, ""))}>
        <X size={13} />
      </button>
    </div>)}
    <Button size="xs" onClick={() => start(refs.map(r => r.node.id), goal)}>
      {zh ? "带引用起草分工" : "Plan with references"}
    </Button>
  </div>;
}

export function MemoryActions({ task, sessionId, archived, zh, onDraft }: {
  task: string | null; sessionId: string; archived: boolean; zh: boolean;
  onDraft: (ids: string[], goal?: string) => void;
}) {
  const t = (cn: string, en: string) => zh ? cn : en;
  const detail = useCanvasStore(s => s.detail);
  const selected = useCanvasStore(s => s.selectedNodeId);
  const readOnly = useCanvasStore(isCanvasReadOnly);
  const [picked, setPicked] = useMemorySelection();
  const nodes = detail?.nodes.filter(n => n.status === "active") ?? [];
  const highlighted = nodes.find(n => n.id === selected);
  const selectedNodes = nodes.filter(n => picked.includes(n.id));
  const chosen = selectedNodes.length ? selectedNodes : highlighted ? [highlighted] : [];
  const ids = chosen.map(n => n.id);
  function reference() {
    if (!detail) return;
    const threads = useAgentThreadsStore.getState();
    if (threads.sessionsById[sessionId]?.canvas_id !== detail.canvas.id) return;
    const draft = threads.draftsBySession[sessionId] ?? "";
    const refs = chosen.map(n => `@[${n.title}](${detail.canvas.id}@HEAD:${n.id})`).filter(r => !draft.includes(r));
    if (refs.length) threads.setDraft(sessionId, draft + (draft && !/\s$/.test(draft) ? " " : "") + refs.join(" ") + " ");
    setPicked([]);
    useWorkspaceStore.getState().showDeskTool(null);
  }
  return <div className="desk-memory-actions">
    {readOnly ? <span>{t("历史版本只读，请返回当前画布后引用", "Return to the working canvas to reference nodes")}</span> :
      <>
        <span title={chosen.map(n => n.title).join(" · ")}>
          {chosen.length > 1 ? t(`已选 ${chosen.length} 条`, `${chosen.length} selected`) :
            chosen.length ? chosen[0].title : t("选择画布节点或从模块列表勾选", "Select a node or choose modules")}
        </span>
        {highlighted && <Button size="xs" onClick={() => {
          if (picked.includes(highlighted.id)) {
            setPicked(picked.filter(id => id !== highlighted.id));
            useCanvasStore.getState().setSelectedNodeId(null);
          } else setPicked([...picked, highlighted.id]);
        }}>{picked.includes(highlighted.id) ? t("移出选择", "Remove") : t("加入选择", "Add to selection")}</Button>}
        {!!picked.length && <Button size="xs" onClick={() => {
          setPicked([]);
          useCanvasStore.getState().setSelectedNodeId(null);
        }}>{t("清空", "Clear")}</Button>}
        {!task && <Button size="xs" disabled={!ids.length || archived} onClick={reference}>
          {t("引用到对话", "Add to chat")}
        </Button>}
        <Button size="xs" variant="primary" disabled={!ids.length || archived} onClick={() => {
          const draft = useAgentThreadsStore.getState().draftsBySession[sessionId] ?? "";
          const goal = chosen.reduce((text, n) =>
            text.replaceAll(`@[${n.title}](${n.canvas_id}@HEAD:${n.id})`, ""), draft).trim();
          setPicked([]);
          onDraft(ids, task ? undefined : goal);
        }}>{task ? t("引用到草案", "Add to draft") : t("发起草案", "Start draft")}</Button>
      </>}
  </div>;
}
