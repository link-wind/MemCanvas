import { createThread } from "../agents/dispatch";
import { AlertTriangle, ArrowLeft, Bot, Check, Trash2 } from "lucide-react";
import { Badge, Dialog } from "../../components/ui";
import { SafeHtmlFrame } from "./SafeHtmlFrame";
import { EDGE_TONE } from "./nodeTones";
import { useNodeInspector } from "./useNodeInspector";
import { NodeFields } from "./NodeFields";
import { AttachmentList } from "./AttachmentList";
import { AttachmentMount } from "./AttachmentMount";

export function NodeInspectorTab(props: Parameters<typeof useNodeInspector>[0]) {
  const model = useNodeInspector(props);
  if (!model) return null;
  const {
    embedded, locale, client, replaySnapshot, setSelectedNodeId, setHoveredNodeId, archiveNode,
    enterSnapshotReplay, askAgentAboutNode, agentRunning, t, isReplay, selectedNode, nodeTitleById,
    selectedCapsule, connectedEdges, saveState, lightboxAtt, setLightboxAtt, confirmArchive,
    setConfirmArchive, staleFindings,
  } = model;
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* Minimal Context Header: ← Agent + Autosave whisper + Ask Agent */}
      <div className="flex min-h-10 shrink-0 items-center justify-between gap-2 border-b border-border-subtle px-3 py-1">
        {!embedded && <button
          type="button"
          onClick={() => setSelectedNodeId(null)}
          className="inline-flex items-center gap-1.5 rounded-sm px-2 py-1 text-[13.5px] font-medium text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink-primary cursor-pointer"
        >
          <ArrowLeft size={15} aria-hidden="true" />
          <span>Agent</span>
        </button>}

        <div className="ml-auto flex flex-wrap items-center justify-end gap-1.5 whitespace-nowrap">
          {!isReplay && saveState === "saving" && (
            <span className="text-xs text-ink-muted">
              {locale === "zh" ? "保存中..." : "Saving..."}
            </span>
          )}
          {!isReplay && saveState === "saved" && (
            <span className="inline-flex items-center gap-1 text-xs text-artifact-ink">
              <Check size={13} aria-hidden="true" />
              {locale === "zh" ? "已保存" : "Saved"}
            </span>
          )}
          {!isReplay && <button type="button" className="rounded-sm px-1.5 py-1 text-xs font-medium text-accent-link hover:bg-surface-active"
            onClick={() => void createThread(selectedNode)}>{locale === "zh" ? "派发" : "Dispatch"}</button>}
          <button
            type="button"
            disabled={agentRunning}
            onClick={() => askAgentAboutNode(selectedNode.title, selectedNode.id)}
            className="inline-flex h-8 items-center gap-1.5 rounded-sm border border-border-subtle bg-surface-subtle px-2.5 text-[13px] font-medium text-ink-secondary transition-colors hover:border-border-default hover:text-ink-primary cursor-pointer disabled:opacity-45"
          >
            <Bot size={14} aria-hidden="true" />
            <span>{locale === "zh" ? "问 Agent" : "Ask Agent"}</span>
          </button>

          {!isReplay && (confirmArchive ? (
            <button
              type="button"
              onClick={async () => {
                setConfirmArchive(false);
                await archiveNode(selectedNode.id);
              }}
              className="inline-flex h-8 items-center gap-1 rounded-sm border border-danger-border bg-danger-bg px-2 text-xs font-semibold text-danger-ink hover:opacity-90 cursor-pointer"
            >
              <Trash2 size={13} aria-hidden="true" />
              <span>{locale === "zh" ? "确认归档" : "Confirm"}</span>
            </button>
          ) : (
            <button
              type="button"
              aria-label={locale === "zh" ? "归档删除节点" : "Archive node"}
              title={locale === "zh" ? "归档删除节点" : "Archive node"}
              onClick={() => setConfirmArchive(true)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-sm border border-border-subtle bg-surface-subtle text-ink-muted transition-colors hover:border-danger-border hover:bg-danger-bg hover:text-danger-ink cursor-pointer"
            >
              <Trash2 size={14} aria-hidden="true" />
            </button>
          ))}
        </div>
      </div>

      {/* Scrollable Body */}
      <div className="flex-1 overflow-y-auto divide-y divide-border-subtle">
        {isReplay && replaySnapshot && (
          <div className="flex items-center justify-between gap-2 bg-warning-bg px-4 py-2 text-xs text-warning-ink">
            <span className="truncate font-medium">
              {locale === "zh"
                ? `历史快照只读预览 · v${replaySnapshot.version} (${replaySnapshot.commit_msg})`
                : `Read-only snapshot preview · v${replaySnapshot.version}`}
            </span>
            <button
              type="button"
              onClick={() => void enterSnapshotReplay(null)}
              className="shrink-0 font-semibold text-warning-ink underline hover:opacity-80 cursor-pointer"
            >
              {locale === "zh" ? "返回当前版本后编辑" : "Return to HEAD to edit"}
            </button>
          </div>
        )}
        {/* Document-First Title & Description, followed by Linear-Style Property Table */}
      <NodeFields {...model} />

        {/* Live Code Drift Banner (shown ONLY when drifted) */}
        {staleFindings.length > 0 && (
          <section className="space-y-1.5 bg-danger-bg px-4 py-3 text-xs">
            <div className="flex items-center justify-between gap-2 font-semibold text-danger-ink">
              <span className="inline-flex items-center gap-1.5">
                <AlertTriangle size={13} aria-hidden="true" />
                <span>{locale === "zh" ? "挂载源码已漂移" : "Mounted code drifted"}</span>
              </span>
            </div>
            {staleFindings.map((f, idx) => (
              <p key={idx} className="m-0 text-xs leading-snug text-danger-ink">
                {f.message}
              </p>
            ))}
          </section>
        )}

        {/* Capsule Contract Details */}
        {selectedCapsule && (
          <section className="space-y-2 bg-capsule-surface px-4 py-3.5">
            <p className="m-0 text-xs leading-relaxed text-ink-secondary">
              {selectedCapsule.contract.purpose}
            </p>
            {selectedCapsule.lint_warnings.length > 0 && (
              <div className="space-y-1 rounded-sm border border-warning-border bg-warning-bg p-2.5">
                {selectedCapsule.lint_warnings.map((w, i) => (
                  <p key={i} className="m-0 text-xs leading-snug text-warning-ink">
                    <strong className="font-mono">{w.code}</strong>: {w.message}
                  </p>
                ))}
              </div>
            )}
          </section>
        )}

        {/* Multimodal Attachments & Live Previews */}
        <section className="space-y-2.5 px-4 py-3.5">
      <AttachmentList {...model} />

      <AttachmentMount {...model} />
        </section>

        {/* Connected Relations (Human Titles — ZERO raw node IDs) */}
        <section className="space-y-2 px-4 py-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-ink-muted">
              {locale === "zh" ? "关系" : "Relations"}
            </span>
          </div>

          {connectedEdges.length > 0 && (
            <ul className="m-0 flex list-none flex-col gap-1 p-0" role="list">
              {connectedEdges.map((edge) => {
                const srcId = edge.src_ref.split(":")[1];
                const dstId = edge.dst_ref.split(":")[1];
                const isOutgoing = srcId === selectedNode.id;
                const neighborId = isOutgoing ? dstId : srcId;
                const neighborTitle = nodeTitleById.get(neighborId) || neighborId;
                return (
                  <li key={edge.id}>
                    <button
                      type="button"
                      onMouseEnter={() => setHoveredNodeId(neighborId)}
                      onMouseLeave={() => setHoveredNodeId(null)}
                      onClick={() => {
                        setHoveredNodeId(null);
                        setSelectedNodeId(neighborId);
                      }}
                      className="flex w-full items-center justify-between gap-2 rounded-sm px-2.5 py-2 -mx-2.5 text-left transition-colors hover:bg-surface-subtle cursor-pointer"
                    >
                      <span className="truncate text-[13.5px] text-ink-primary">
                        {isOutgoing ? "→ " : "← "}
                        {neighborTitle}
                      </span>
                      <Badge tone={EDGE_TONE[edge.relation] || "neutral"}>
                        {t.edgeRelations[edge.relation] || edge.relation}
                      </Badge>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      </div>

      {/* Full-size Image / Interactive HTML Preview Lightbox */}
      <Dialog
        open={Boolean(lightboxAtt)}
        onClose={() => setLightboxAtt(null)}
        title={lightboxAtt?.title ?? ""}
        size="lg"
      >
        {lightboxAtt && client && (
          <div className="p-4">
            {lightboxAtt.type === "image" ? (
              <img
                src={client.artifactRawUrl(lightboxAtt.uri)}
                alt={lightboxAtt.title}
                className="max-h-[70vh] w-full rounded-sm border border-border-subtle bg-surface-subtle object-contain"
              />
            ) : (
              <SafeHtmlFrame
                client={client}
                uri={lightboxAtt.uri}
                title={lightboxAtt.title}
                className="h-[68vh] w-full rounded-sm border border-border-subtle bg-surface"
              />
            )}
          </div>
        )}
      </Dialog>
    </div>
  );
}
