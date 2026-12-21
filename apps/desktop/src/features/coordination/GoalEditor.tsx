import { memoryKind } from "../memory/MemoryActions";
import { useModalStore } from "../../stores/useModalStore";
import { Plus, ShieldCheck, Sparkles, X } from "lucide-react";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { type useTaskActions } from "./useTaskActions";

export function GoalEditor(model: NonNullable<ReturnType<typeof useTaskActions>>) {
  const {
    canvasId, taskId, initialGoal, zh, t, nodes, snapshot, setPreview, busy, saved, goal, setGoal,
    title, setTitle, maxConcurrency, setMaxConcurrency, selectedRefs, setSelectedRefs, workingRev,
    setPlanner, draftAgent, canDraft, setDraftModel, draftModel, editingActive, preview, setEditing,
    handleCreateGoal, handlePreviewContext, handleGenerateDraft, draft, visibleSection, canRevise,
    simpleGoal,
  } = model;
  return (<>
        {visibleSection === "draft" && !simpleGoal && (!taskId || snapshot) && (
        <div className="coord-card" inert={!canRevise || busy === "generate" || busy === "save" || busy === "revise"}>
          <div className="coord-card-head">
            <strong>{t("目标与项目依据", "Goal and context")}</strong>
            <span className="coord-muted">
              {t("确认后才会启动执行器或创建工作树", "Workers and worktrees start only after confirmation")}
            </span>
          </div>
          {!taskId && initialGoal && saved?.goal && !goal.includes(initialGoal) &&
            <button type="button" className="desk-link" onClick={() => setGoal(prev => [prev, initialGoal].filter(Boolean).join("\n"))}>
              {t("将主对话内容追加到已有草稿", "Append the message to your existing draft")}
            </button>}
          <div className="coord-grid-2">
            <label className="coord-field">
              <span>{t("目标描述", "Goal")}</span>
              <textarea
                rows={2}
                className="coord-textarea"
                aria-label={t("目标描述", "Goal")}
                placeholder={t("例如：排查并缩短桌面端启动等待引擎的时间", "e.g., Reduce desktop startup wait for engine")}
                value={goal}
                onChange={(e) => {
                  setGoal(e.target.value);
                  if (snapshot) setEditing(true);
                }}
              />
            </label>
            <div className="coord-field-stack">
              <label className="coord-field">
                <span>{t("任务标题（可选）", "Title (optional)")}</span>
                <input
                  type="text"
                  className="coord-input"
                  value={title}
                  placeholder={t("默认取目标前文", "Defaults to goal summary")}
                  onChange={(e) => {
                    setTitle(e.target.value);
                    if (snapshot) setEditing(true);
                  }}
                />
              </label>
              <label className="coord-field">
                <span>{t("最大并发数", "Max concurrency")}</span>
                <input
                  type="number"
                  min={1}
                  max={16}
                  className="coord-input"
                  value={maxConcurrency}
                  onChange={(e) => {
                    setMaxConcurrency(Math.max(1, Math.min(16, Number(e.target.value) || 2)));
                    if (snapshot) setEditing(true);
                  }}
                />
              </label>
            </div>
          </div>

          <div className="coord-refs">
            <div className="coord-card-head">
              <span>{t("项目记忆", "Project memory")} · {t("所有分工可见", "Shared with all workers")}</span>
              <button className="coord-btn" type="button" onClick={() => useWorkspaceStore.getState().showDeskTool("canvas")}>
                <Plus size={13} /> {t("从画布引用", "Reference from canvas")}
              </button>
            </div>
            {selectedRefs.map((r, idx) => {
              const ref = r.ref ?? r.node_id ?? r.path ?? r.bot_id ?? "";
              const id = ref.split(":").at(-1)!;
              const local = r.kind === "node" && (!ref.includes("@") || ref.startsWith(canvasId + "@HEAD:")) &&
                (!r.canvas_id || r.canvas_id === canvasId) && !r.version;
              const node = local && nodes.find(n => n.id === id);
              const label = node ? node.title : ref;
              const sent = (draft?.authorization?.nodes as { ref: string; title: string; summary: string }[] | undefined)
                ?.find(n => n.ref === ref || n.ref === canvasId + "@HEAD:" + id);
              return <div key={idx} className="coord-ref-row">
                <div>
                  <button type="button" disabled={!node} title={ref} onClick={() => useWorkspaceStore.getState().focusCanvasNode(id, canvasId)}>
                    {node ? memoryKind(node.kind, zh) + " · " : ""}{label}
                    {node && workingRev != null ? " · r" + workingRev : ""}
                    {local && !node && t("（已失效）", " (unavailable)")}
                  </button>
                  {sent && <details>
                    <summary>{t("起草时的内容", "Draft context")} · r{draft?.frozen_rev}</summary>
                    <strong>{sent.title}</strong><p>{sent.summary}</p>
                  </details>}
                </div>
                <button type="button" className="desk-icon" aria-label={t("移除引用 ", "Remove reference ") + label}
                  onClick={() => { setSelectedRefs(prev => prev.filter((_, n) => n !== idx)); if (snapshot) setEditing(true); }}>
                  <X size={14} />
                </button>
              </div>;
            })}
          </div>

          {!snapshot && (
            <div className="coord-row-actions">
              <button
                type="button"
                className="coord-btn coord-btn-primary"
                disabled={!goal.trim() || !!busy}
                onClick={() => void handleCreateGoal()}
              >
                <Plus size={14} /> {t("创建目标草案", "Create goal draft")}
              </button>
            </div>
          )}

          {snapshot && (
            <div className="coord-draft-tools">
              <label className="coord-inline-field">
                <span>{t("协调 Agent", "Planner")}</span>
                <select className="coord-select" value={draftAgent} disabled={!!busy}
                  onChange={e => {
                    setPlanner(e.target.value === "claude" ? "claude" : "codex");
                    setDraftModel("");
                    setPreview(null);
                  }}>
                  <option value="codex">Codex</option>
                  <option value="claude">Claude Code</option>
                </select>
              </label>
              <label className="coord-inline-field coord-model-field">
                <span>{t("起草模型", "Draft model")}</span>
                <input className="coord-input" disabled={!!busy} value={draftModel}
                  placeholder={t("使用 CLI 默认模型", "CLI default model")}
                  onChange={e => { setDraftModel(e.target.value); setPreview(null); }} />
              </label>
              {!canDraft && <button type="button" className="coord-btn"
                onClick={() => useModalStore.getState().openSettingsModal("coding", draftAgent)}>
                {t("检测本机 Agent", "Check local agents")}
              </button>}
              <button
                type="button"
                className="coord-btn"
                disabled={!!busy || editingActive || !canDraft}
                onClick={() => void handlePreviewContext()}
              >
                <ShieldCheck size={14} /> {t("核对授权与模型范围", "Inspect auth & model scope")}
              </button>
              <button
                type="button"
                className="coord-btn"
                disabled={!!busy || !preview}
                onClick={() => void handleGenerateDraft()}
              >
                <Sparkles size={14} /> {busy === "generate"
                  ? t("正在起草…", "Drafting…") : t("只读起草分工", "Generate read-only draft")}
              </button>
            </div>
          )}

          {/* Pre-call Authorization & Model Processing Scope Disclosure (3.2) */}
          {preview && (
            <div className="coord-disclosure" data-testid="draft-preview-disclosure">
              <div className="coord-card-head">
                <strong>
                  <ShieldCheck size={14} /> {t("模型调用前授权核对", "Pre-call Authorization & Model Scope")}
                </strong>
                <span className="coord-badge">
                  {t("本机 CLI，可能调用外部模型", "Local CLI, may use an external model")}
                  {" · "}{draftAgent} / {preview.model_processing_scope.model_id || t("默认模型", "Default model")}
                </span>
              </div>
              <details className="coord-context">
                <summary>{t("查看起草时发送的目标与引用", "Review goal and references sent for drafting")}</summary>
                <p>{preview.context_summary.goal}</p>
                {preview.context_summary.project_memory && <pre>{preview.context_summary.project_memory}</pre>}
                <p>{preview.authorization_scope.bot.name} · {preview.authorization_scope.bot.role}</p>
                {preview.authorization_scope.nodes.map((node) => (
                  <p key={node.ref}><strong>{node.title}</strong> {node.summary}</p>
                ))}
                {preview.authorization_scope.files.map((file) => (
                  <p key={file.path}><strong>{file.path}</strong> {file.summary}</p>
                ))}
                {preview.authorization_scope.bots.map((bot) => (
                  <p key={bot.id}>{bot.name} · {bot.role}</p>
                ))}
              </details>
              <div className="coord-disclosure-grid">
                <div>
                  <small>{t("执行程序", "Executable")}</small>
                  <code>{preview.model_processing_scope.endpoint || t("未配置", "Unconfigured")}</code>
                </div>
                <div>
                  <small>{t("已排除未授权来源", "Excluded unauthorized sources")}</small>
                  <code>{preview.authorization_scope.excluded.join(", ")}</code>
                </div>
                <div>
                  <small>{t("代码基线", "Baseline")}</small>
                  <code>
                    {preview.base_sha ? preview.base_sha.slice(0, 10) : t("无 Git", "No Git")}
                    {preview.dirty_repo ? ` (${t("脏目录", "dirty")})` : ""}
                  </code>
                </div>
                <div>
                  <small>{t("执行器能力", "Capabilities")}</small>
                  <code>
                    {Object.entries(preview.capabilities)
                      .map(
                        ([name, cap]) =>
                          `${name}:${cap.available ? "ok" : "off"}${cap.mid_run_input ? "+input" : "/readonly-stream"}`,
                      )
                      .join(" · ")}
                  </code>
                </div>
              </div>
            </div>
          )}
        </div>
        )}
  </>);
}
