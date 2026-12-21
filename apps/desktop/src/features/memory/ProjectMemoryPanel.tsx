import { ApiError } from "../../api/client";
import { useMemorySelection } from "./MemoryActions";
import { useSessionDraft } from "../../stores/useSessionDraft";
import { useCallback, useEffect, useRef, useState } from "react";
import { Check, Clock, GitCommit, Layers, RefreshCw, Sparkles, X } from "lucide-react";
import type {
  MemoryCandidateRecord,
  MemoryVersionCompareResponse,
  ModuleIndexResponse,
} from "../../api/types";
import { Button } from "../../components/ui";
import { isCanvasReadOnly, useCanvasStore } from "../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";

export function ProjectMemoryPanel({
  canvasId,
  zh,
  onDraftFromModules,
  onOpenTask,
  taskId,
  onGenerate,
  onClose,
}: {
  canvasId: string;
  zh: boolean;
  onDraftFromModules?: (nodeIds: string[]) => void;
  onOpenTask?: (taskId: string) => void;
  taskId?: string;
  onGenerate?: () => void;
  onClose?: () => void;
}) {
  const t = (cn: string, en: string) => (zh ? cn : en);
  const { client, pushToast } = useWorkspaceStore();
  const focusNode = useCanvasStore((s) => s.focusCanvasNode);
  const [tab, setTab] = useState<"modules" | "candidates">(taskId ? "candidates" : "modules");
  type Target = { id: string; hash: string; title: string; content: string; rev: number };
  type Edit = { id: string; title: string; content: string; rev: number;
    target?: Target; conflict?: boolean; latest?: Target; modules?: string[] };
  const nodes = useCanvasStore(s => s.detail?.nodes);
  const readOnly = useCanvasStore(isCanvasReadOnly);
  const liveRev = useCanvasStore(s => s.detail?.canvas?.working_rev);
  const [edits, saveEdits] = useSessionDraft<Record<string, Edit>>(["reviews", canvasId], {});
  function setEdit(id: string, next?: Edit) {
    saveEdits(prev => {
      const copy = { ...prev };
      if (next) copy[id] = next;
      else delete copy[id];
      return copy;
    });
  }
  const [index, setIndex] = useState<ModuleIndexResponse | null>(null);
  const [candidates, setCandidates] = useState<MemoryCandidateRecord[]>([]);
  const [selectedIds, setSelectedIds] = useMemorySelection();
  const linked = useWorkspaceStore(s => s.deskTool === "canvas");
  const [compare, setCompare] = useState<MemoryVersionCompareResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const requestId = useRef(0);

  const load = useCallback(async () => {
    if (!client) return;
    const request = ++requestId.current;
    setBusy(true);
    try {
      const [modIdx, cands] = await Promise.all([
        client.getCanvasModules(canvasId),
        taskId ? client.listMemoryCandidates(canvasId, taskId) : client.listMemoryCandidates(canvasId),
      ]);
      if (request !== requestId.current) return;
      setIndex(modIdx);
      setCandidates(cands);
    } catch (err) {
      if (request === requestId.current) pushToast(err instanceof Error ? err.message : String(err), "error");
    } finally {
      if (request === requestId.current) setBusy(false);
    }
  }, [canvasId, client, pushToast, taskId]);

  useEffect(() => {
    void load();
    return () => { requestId.current += 1; };
  }, [load, liveRev]);

  async function handleRefreshStatic() {
    if (!client || busy) return;
    setBusy(true);
    try {
      const modIdx = await client.refreshCanvasModules(canvasId);
      setIndex(modIdx);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    } finally {
      setBusy(false);
    }
  }

  async function inspectTarget(cand: MemoryCandidateRecord, id: string, conflict = false) {
    if (!client) return;
    const edit = edits[cand.id];
    setBusy(true);
    try {
      const { current } = await client.compareMemoryVersion(canvasId, id, {});
      if (!current?.hash || current.status !== "active") {
        pushToast(t("原决策已不可用，请保留为新证据", "The decision is unavailable. Keep as new evidence."), "error");
        return;
      }
      const target = { id, hash: current.hash, rev: current.working_rev, title: current.title, content: current.content };
      if (conflict && edit) setEdit(cand.id, { ...edit, latest: target, conflict: true });
      else setEdit(cand.id, {
        id: cand.id, title: edit?.title ?? target.title, content: edit?.content ?? cand.content,
        target, rev: target.rev,
      });
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    } finally {
      setBusy(false);
    }
  }

  async function handleReview(
    cand: MemoryCandidateRecord,
    action: "accept" | "reject" | "defer",
  ) {
    if (!client || busy || readOnly) return;
    const edit = edits[cand.id];
    if (action === "accept" && edit?.conflict) return;
    setBusy(true);
    try {
      await client.reviewMemoryCandidate(canvasId, cand.id, {
        action,
        ...(action === "accept" && edit?.id === cand.id
          ? { title: edit.title.trim(), content: edit.content.trim() } : {}),
        expected_rev: edit?.rev ?? cand.current_working_rev ?? index?.working_rev ?? 0,
        expected_target_hash: edit?.target?.hash ?? cand.target_hash,
        ...(edit?.target ? { update_decision_id: edit.target.id, kind: "decision" as const } : {}),
        ...(edit?.modules ? { applicable_modules: edit.modules } : {}),
      });
      setEdit(cand.id);
      if (useWorkspaceStore.getState().client !== client) return;
      await load();
      if (useCanvasStore.getState().activeCanvasId === canvasId && action === "accept") {
        await useCanvasStore.getState().refreshActiveCanvas();
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        if (edit?.target) {
          setEdit(cand.id, { ...edit, conflict: true });
          await inspectTarget(cand, edit.target.id, true);
        } else if (edit) setEdit(cand.id, { ...edit, conflict: true });
        await load();
        pushToast(err.details?.reason === "unmerged_source"
          ? t("来源提交尚未合入，暂不能写回", "Merge the source commit before accepting")
          : t("记忆已变化，保留了草稿，请重新核对", "Memory changed. Review the saved draft again."), "error");
      } else pushToast(err instanceof Error ? err.message : String(err), "error");
    } finally {
      setBusy(false);
    }
  }

  async function openCompare(nodeId: string, snapshotVersion?: number) {
    if (!client) return;
    try {
      const res = await client.compareMemoryVersion(canvasId, nodeId, { snapshotVersion });
      setCompare(res);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  }

  const provenanceLabel = (p: string) =>
    p === "code_analysis"
      ? t("代码分析", "Code analysis")
      : p === "model_inferred"
        ? t("模型推断", "Inferred")
        : t("人工决策", "Human decision");

  return (
    <aside
      aria-label={t("项目记忆与模块索引", "Project Memory & Module Index")}
      className={taskId ? "coord-memory" : "flex h-full w-80 shrink-0 flex-col border-r border-border-subtle bg-surface-subtle text-xs"}
    >
      {taskId ? (
        <div className="coord-card-head">
          <strong>{t("仅采纳的内容会写入画布", "Only accepted entries are saved to the canvas")}</strong>
          <Button size="xs" disabled={readOnly || !onGenerate || busy || candidates.some(c => edits[c.id] && ["pending", "deferred"].includes(c.status))} onClick={onGenerate}>
            <Sparkles size={13} /> {t("生成记忆候选", "Generate memory candidates")}
          </Button>
        </div>
      ) : (
      <div className="flex items-center gap-1 border-b border-border-subtle px-3 py-2">
        <Layers size={14} />
        <strong className="mr-auto">{t("项目解构与记忆", "Project Memory")}</strong>
        <Button size="xs" variant={tab === "modules" ? "primary" : "ghost"} onClick={() => setTab("modules")}>
          {t("模块", "Modules")} ({index?.modules.length ?? 0})
        </Button>
        <Button size="xs" variant={tab === "candidates" ? "primary" : "ghost"} onClick={() => setTab("candidates")}>
          {t("候选", "Candidates")} ({candidates.filter((c) => c.status === "pending").length})
        </Button>
        {onClose && (
          <button type="button" aria-label={t("关闭", "Close")} onClick={onClose} className="p-1 opacity-70 hover:opacity-100">
            <X size={14} />
          </button>
        )}
      </div>
      )}

      <div className={taskId ? "mt-3" : "min-h-0 flex-1 space-y-3 overflow-auto p-3"}>
        {tab === "modules" && (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <Button size="xs" disabled={busy} onClick={() => void handleRefreshStatic()}>
                <RefreshCw size={12} /> {t("增量刷新结构", "Incremental refresh")}
              </Button>
              {selectedIds.length > 0 && onDraftFromModules && (
                <Button
                  size="xs"
                  variant="primary"
                  onClick={() => { onClose?.(); onDraftFromModules(selectedIds); }}
                >
                  <Sparkles size={12} /> {t(`从 ${selectedIds.length} 个模块发起草案`, `Draft from ${selectedIds.length}`)}
                </Button>
              )}
            </div>
            {!!index?.missing_info.length && (
              <p className="text-ink-muted">
                {index.missing_info.map(reason => reason === "no_repo_bound"
                  ? t("项目未绑定代码仓库，显示已有画布记录。", "No repository linked. Showing existing nodes.")
                  : reason === "static_index_deferred" ? t("刷新结构以查看代码模块。", "Refresh to inspect code modules.") : reason).join(" ")}
              </p>
            )}
            <div className="space-y-2">
              {(index?.modules ?? []).map((m) => (
                <div key={m.id} className="rounded border border-border-subtle bg-surface p-2">
                  <div className="flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      aria-label={m.title}
                      checked={selectedIds.includes(m.id)}
                      onChange={(e) =>
                        setSelectedIds((prev) =>
                          e.target.checked ? [...prev, m.id] : prev.filter((id) => id !== m.id),
                        )
                      }
                    />
                    <button
                      type="button"
                      className="truncate font-medium text-ink-primary hover:underline"
                      onClick={() => { focusNode(m.id); if (linked) onClose?.(); }}
                    >
                      {m.title}
                    </button>
                    <span className="ml-auto rounded bg-surface-muted px-1.5 py-0.5 text-[10px]">
                      {provenanceLabel(m.provenance)}
                    </span>
                  </div>
                  {m.entrypoints.length > 0 && (
                    <p className="mt-1 truncate font-mono text-[11px] text-ink-muted">
                      {m.entrypoints.join(", ")}
                    </p>
                  )}
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-ink-muted">
                    <span>{t(`依赖 ${m.dependencies.length}`, `Deps ${m.dependencies.length}`)}</span>
                    <span>{t(`任务 ${m.linked_tasks.length}`, `Tasks ${m.linked_tasks.length}`)}</span>
                    {onOpenTask && m.linked_tasks.map((lt) => (
                      <button
                        key={lt.task_id}
                        type="button"
                        className="text-accent-link hover:underline"
                        onClick={() => { onClose?.(); onOpenTask(lt.task_id); }}
                      >
                        #{lt.task_number}
                      </button>
                    ))}
                    {index && index.latest_version > 0 && (
                      <button
                        type="button"
                        className="text-accent-link hover:underline"
                        onClick={() => void openCompare(m.id, index.latest_version)}
                      >
                        {t("对比历史版本", "Compare snapshot")}
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
            {!!index?.inferred_candidates.length && (
              <div className="space-y-1 border-t border-border-subtle pt-2">
                <p className="font-medium text-ink-muted">
                  {t("静态分析候选模块（未覆写人工决策）", "Static candidates (non-destructive)")}
                </p>
                {index.inferred_candidates.map((c) => (
                  <div key={c.module_key} className="rounded border border-dashed border-border-default p-2">
                    <strong>{c.title}</strong> · {c.file_count} {t("文件", "files")}
                    <p className="truncate font-mono text-[11px] text-ink-muted">{c.entrypoints.join(", ")}</p>
                  </div>
                ))}
              </div>
            )}
          </>
        )}

        {tab === "candidates" && (
          <div className="space-y-2">
            {busy && <p role="status">{t("正在更新…", "Updating…")}</p>}
            {!busy && candidates.length === 0 && (
              <p className="text-ink-muted">{t("暂无待审记忆候选", "No memory candidates yet")}</p>
            )}
            {readOnly && <p>{t("历史版本只读，返回当前画布后可审核。", "Return to the working canvas to review.")}</p>}
            {candidates.map((cand) => {
              const pending = !readOnly && (cand.status === "pending" || cand.status === "deferred");
              const edit = pending ? edits[cand.id] : undefined;
              const modules = edit?.modules ?? cand.applicable_modules;
              const decisionTargets = nodes?.filter(n => cand.applicable_modules.includes(n.id) &&
                n.kind === "decision" && n.status === "active" && !n.metadata.constraint && n.metadata.severity !== "hard") ?? [];
              const rev = cand.current_working_rev ?? index?.working_rev ?? 0;
              const currentRev = Math.max(rev, liveRev ?? 0);
              const changed = !!edit && (edit.conflict || currentRev > edit.rev);
              const name = (id: string) => index?.modules.find(m => m.id === id)?.title ?? id;
              return (
              <div key={cand.id} className={taskId ? "space-y-2 border-t border-border-subtle py-3" : "space-y-1.5 rounded border border-border-subtle bg-surface p-2"} data-candidate={cand.id}>
                <div className="flex items-center gap-1.5">
                  <span className="rounded bg-surface-muted px-1.5 py-0.5 font-mono text-[10px]">{zh ? ({ evidence: "证据", decision: "决策", constraint: "约束", open_question: "问题" })[cand.kind] : cand.kind}</span>
                  <strong className="truncate">{cand.title}</strong>
                  <span className="ml-auto shrink-0 text-xs text-ink-muted">{zh
                    ? ({ pending: "待审阅", accepted: "已采纳", rejected: "已拒绝", deferred: "已延后" })[cand.status]
                    : cand.status}</span>
                </div>
                {modules.length > 0 && <p className="coord-muted">
                  {t("关联", "Linked")} · {modules.map(name).join(" / ")}
                </p>}
                {pending && cand.target_node_id && <div className="coord-muted">
                  {t("将更新原记录", "Updating")} · {name(cand.target_node_id)}
                  <p className="whitespace-pre-wrap">{cand.old_value}</p>
                </div>}
                {pending && !cand.target_node_id && (cand.kind === "evidence" || cand.kind === "decision") && <div className="flex flex-wrap items-center gap-2">
                  <span className="coord-muted">{edit?.target ? t("更新原决策", "Update decision") :
                    cand.kind === "decision" ? t("新增决策，保留原记录", "Add decision and keep the original") :
                    modules.length ? t("新增关联证据，保留原记录", "Add evidence and keep the original") : t("新增证据", "Add evidence")}</span>
                  {decisionTargets.length > 0 && <select className="coord-select max-w-full" disabled={busy}
                    aria-label={t("写回方式", "Write-back mode")} value={edit?.target?.id ?? ""}
                    onChange={e => {
                      const id = e.target.value;
                      if (id) void inspectTarget(cand, id);
                      else if (edit) setEdit(cand.id, { id: cand.id, title: cand.title, content: edit.content, rev });
                    }}>
                    <option value="">{cand.kind === "decision" ? t("新增决策", "Add decision") : t("新增证据", "Add evidence")}</option>
                    {decisionTargets.map(n => <option key={n.id} value={n.id}>{t("更新决策", "Update")} · {n.title}</option>)}
                  </select>}
                </div>}
                {edit?.target && <div className="coord-review-version">
                  <strong>{t("原决策", "Original decision")} · r{edit.target.rev} · {edit.target.title}</strong>
                  <p>{edit.target.content}</p>
                  {edit.latest && <><strong>{t("当前决策", "Current decision")} · r{edit.latest.rev} · {edit.latest.title}</strong>
                    <p>{edit.latest.content}</p></>}
                  <strong>{t("拟写入内容", "Proposed content")}</strong>
                </div>}
                {edit && changed && <div role="alert" className="flex flex-wrap items-center gap-2">
                  {t("画布已变化，请重新核对。", "The canvas changed. Review again.")}
                  {edit.target && (!edit.latest || edit.latest.rev < currentRev) ?
                    <Button size="xs" disabled={busy} onClick={() => void inspectTarget(cand, edit.target!.id, true)}>
                      {t("查看最新决策", "Show current decision")}
                    </Button> :
                    <Button size="xs" disabled={busy} onClick={() => setEdit(cand.id, { ...edit, conflict: false,
                      target: edit.latest, latest: undefined, rev: edit.latest?.rev ?? currentRev })}>
                      {t("已重新核对", "Reviewed changes")}
                    </Button>}
                </div>}
                {edit && !edit.target && !cand.target_node_id && !!index?.modules.length && <details>
                  <summary>{t("选择关联记录", "Choose related nodes")}</summary>
                  {index.modules.map(m => <label className="flex gap-2 py-1" key={m.id}>
                    <input type="checkbox" checked={modules.includes(m.id)} onChange={e => setEdit(cand.id, { ...edit,
                      modules: e.target.checked ? [...modules, m.id] : modules.filter(id => id !== m.id) })} />
                    {m.title}
                  </label>)}
                </details>}
                {edit?.id === cand.id ? (
                  <div className="grid gap-2">
                    <input aria-label={t("记忆标题", "Memory title")} className="coord-input"
                      maxLength={240} value={edit.title} onChange={e => setEdit(cand.id, {...edit, title: e.target.value})} />
                    <textarea aria-label={t("记忆内容", "Memory content")} className="coord-textarea"
                      rows={5} maxLength={16000} value={edit.content} onChange={e => setEdit(cand.id, {...edit, content: e.target.value})} />
                  </div>
                ) : <p className="whitespace-pre-wrap break-words text-ink-secondary">{cand.content}</p>}
                {taskId && !!cand.test_summary && <p className="coord-muted">{t("验证记录", "Checks")} · {cand.test_summary}</p>}
                <div className="flex flex-wrap gap-2 font-mono text-[10px] text-ink-muted">
                  {cand.source_run_id && <span>run:{cand.source_run_id.slice(0, 10)}</span>}
                  {cand.source_commit_sha && (
                    <span className="inline-flex items-center gap-0.5">
                      <GitCommit size={10} /> {cand.source_commit_sha.slice(0, 7)}
                    </span>
                  )}
                  {cand.snapshot_version && (
                    <button
                      type="button"
                      className="text-accent-link hover:underline"
                      onClick={() => cand.accepted_node_id && void openCompare(cand.accepted_node_id, cand.snapshot_version!)}
                    >
                      v{cand.snapshot_version}
                    </button>
                  )}
                </div>
                {cand.status === "accepted" && cand.accepted_node_id && <button type="button" className="desk-link"
                  onClick={() => {
                    onClose?.();
                    setSelectedIds([]);
                    useWorkspaceStore.getState().focusCanvasNode(cand.accepted_node_id!, canvasId);
                  }}>
                  {t("在画布定位", "Show on canvas")} · {cand.title}
                </button>}
                {pending && cand.target_changed && <p role="alert">{t("原记录已变化，无法覆盖。请重新生成候选。", "The original changed. Create a new candidate.")}</p>}
                {pending && (
                  <div className="flex flex-wrap gap-1 pt-1">
                    {(taskId || linked) && <Button size="xs" disabled={busy}
                      onClick={() => setEdit(cand.id, edit ? undefined : { id: cand.id, title: cand.title, content: cand.content, rev: cand.current_working_rev ?? index?.working_rev ?? 0 })}>
                      {edit?.id === cand.id ? t("取消编辑", "Cancel edit") : t("编辑后采纳", "Edit before accepting")}
                    </Button>}
                    <Button size="xs" variant="primary" disabled={busy || changed || cand.target_changed || (!!edit && (!edit.title.trim() || !edit.content.trim()))} onClick={() => void handleReview(cand, "accept")}>
                      <Check size={12} /> {edit?.target ? t("确认更新原决策", "Confirm decision update") : t("采纳", "Accept")}
                    </Button>
                    <Button size="xs" disabled={busy || !!edit} onClick={() => void handleReview(cand, "reject")}>
                      <X size={12} /> {t("拒绝", "Reject")}
                    </Button>
                    {cand.status === "pending" && <Button size="xs" variant="ghost" disabled={busy || !!edit} onClick={() => void handleReview(cand, "defer")}>
                      <Clock size={12} /> {t("延后", "Defer")}
                    </Button>}
                  </div>
                )}
              </div>
            ); })}
          </div>
        )}

        {compare && (
          <div className="space-y-1.5 rounded border border-border-default bg-surface p-2" data-testid="memory-version-compare">
            <div className="flex items-center justify-between">
              <strong>{t("只读版本对照", "Read-only Version Compare")}</strong>
              <button type="button" onClick={() => setCompare(null)} aria-label={t("关闭对照", "Close compare")}>
                <X size={12} />
              </button>
            </div>
            <p className="text-[11px] text-ink-muted">
              {t("历史版本：", "Historical: ")} {compare.historical?.content ?? t("无历史记录", "None")}
            </p>
            <p className="text-[11px] text-ink-primary">
              {t("当前版本：", "Current: ")} {compare.current?.content ?? t("已删除", "Deleted")}
            </p>
          </div>
        )}
      </div>
    </aside>
  );
}
