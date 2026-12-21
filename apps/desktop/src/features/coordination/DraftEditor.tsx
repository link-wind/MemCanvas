import { formatErrorCode } from "./planValidation";
import { AlertTriangle, ChevronRight, Play, Plus, Trash2, XCircle } from "lucide-react";
import { Dependencies, PlanItemSummary, PlanOverview, writePaths } from "./PlanReview";
import { type useTaskActions } from "./useTaskActions";
import { ListInput } from "./planInputs";

export function DraftEditor(model: NonNullable<ReturnType<typeof useTaskActions>>) {
  const {
    zh, t, codingAgents, nodes, snapshot, busy, draftItems, editBase, editingActive, draftChanged,
    handleSaveDraft, handleConfirm, draft, activePlan, visibleSection, canRevise, legacyWorker,
    canConfirm, readyCount, readyKeys, queuedCount, addItemRow, updateItem, removeItem,
  } = model;
  return (<>
        {snapshot && visibleSection === "draft" && (
          <div className="coord-card coord-plan" inert={busy === "generate" || busy === "save" || busy === "revise"}>
            <div className="coord-card-head">
              <strong>{t("分工与依赖", "Assignments and dependencies")}</strong>
              <div className="coord-row-actions" hidden={!canRevise}>
                <button type="button" className="coord-btn" onClick={addItemRow}>
                  <Plus size={14} /> {t("添加分工项", "Add item")}
                </button>
                <button
                  type="button"
                  className="coord-btn"
                  disabled={!!busy || draftChanged}
                  onClick={() => void handleSaveDraft(activePlan ? "revise" : "save")}
                >
                  {t("保存草案", "Save draft")}
                </button>
                <button type="button" className="coord-btn" disabled={!!busy || draftChanged}
                  onClick={() => void handleSaveDraft(activePlan ? "revise" : "save", true)}>
                  {t("保存并返回对话", "Save and return to chat")}
                </button>
                {draft?.status === "draft" && (
                  <>
                    <button
                      type="button"
                      className="coord-btn"
                      disabled={!!busy || draftChanged}
                      onClick={() => void handleSaveDraft("reject")}
                    >
                      {t("退回重拟", "Reject")}
                    </button>
                    <button
                      type="button"
                      className="coord-btn"
                      disabled={!!busy || draftChanged}
                      onClick={() => void handleSaveDraft("cancel")}
                    >
                      <XCircle size={14} /> {t("取消草案", "Cancel draft")}
                    </button>
                  </>
                )}
              </div>
            </div>

            {draft?.raw_model_output && draft.errors.length > 0 && (
              <details className="coord-raw-box">
                <summary>
                  <ChevronRight size={14} /> {t("查看模型原始输出", "View raw model output")}
                </summary>
                <pre>{draft.raw_model_output}</pre>
              </details>
            )}

            {/* Plan Diff Banner for mid-execution revisions (Task 3.7) */}
            {snapshot.plan_diff && (
              <div className="coord-diff-banner" data-testid="plan-diff-banner">
                <strong>{t("执行中计划变更差异（需重新确认）", "Mid-execution plan diff (re-confirmation required)")}</strong>
                <div className="coord-diff-tags">
                  {snapshot.plan_diff.added_items.length > 0 && (
                    <span>+{t("新增", "Added")}: {snapshot.plan_diff.added_items.join(", ")}</span>
                  )}
                  {snapshot.plan_diff.modified_items.length > 0 && (
                    <span>~{t("修改", "Modified")}: {snapshot.plan_diff.modified_items.join(", ")}</span>
                  )}
                  {snapshot.plan_diff.removed_items.length > 0 && (
                    <span>-{t("移除", "Removed")}: {snapshot.plan_diff.removed_items.join(", ")}</span>
                  )}
                  <span>
                    {t("受影响待派工", "Affected future")}: {snapshot.plan_diff.affected_future_items.join(", ") || "-"}
                  </span>
                  <span>
                    {t("继续运行的独立项", "Unaffected running")}: {snapshot.plan_diff.unaffected_running_items.join(", ") || "-"}
                  </span>
                </div>
              </div>
            )}

            {/* Validation errors & warnings */}
            {draft && (draft.errors.length > 0 || draft.warnings.length > 0) && (
              <div className="coord-alerts" role="alert">
                {draft.errors.map((err, i) => (
                  <p key={`${err.code}-${i}`} className="coord-alert-err">
                    <AlertTriangle size={14} /> {formatErrorCode(err, zh)}
                  </p>
                ))}
                {draft.warnings.map((w, i) => (
                  <p key={`${w}-${i}`} className="coord-alert-warn">
                    <AlertTriangle size={14} /> {w === "dirty_repo" ? t("仓库存在未提交改动", "Dirty repository") : w}
                  </p>
                ))}
              </div>
            )}

            {!!draftItems.length && <PlanOverview items={draftItems} zh={zh}
              ready={!editingActive && !draft?.errors.length && draft?.status === "draft" ? readyKeys : []} />}
            <div className="coord-items-list">
              {draftItems.length === 0 && (
                <p className="coord-muted">
                  {t(
                    "尚未添加分工项。可点击「只读起草分工」由模型生成，或点击「添加分工项」手工编排。",
                    "No items yet. Generate a read-only draft or click 'Add item' to author manually.",
                  )}
                </p>
              )}
              {draftItems.map((item, idx) => (
                <details key={(editBase?.revision ?? snapshot.draft.revision) + ":" + idx} className="coord-item-editor" data-draft-item={item.item_key}
                  open={idx >= snapshot.draft.items.length}>
                  <PlanItemSummary item={item} items={draftItems} zh={zh} />
                  <fieldset disabled={!canRevise} className="coord-edit-fields">
                  <div className="coord-item-row">
                    <input
                      type="text"
                      className="coord-input coord-key"
                      aria-label={t("分工标识", "Item key")}
                      placeholder={t("标识", "Key")}
                      value={item.item_key}
                      onChange={(e) => updateItem(idx, { item_key: e.target.value })}
                    />
                    <input
                      type="text"
                      className="coord-input coord-title"
                      aria-label={t("分工标题", "Item title")}
                      placeholder={t("标题", "Title")}
                      value={item.title}
                      onChange={(e) => updateItem(idx, { title: e.target.value })}
                    />
                    <select
                      className="coord-select"
                      aria-label={t("执行器", "Executor")}
                      value={item.executor}
                      onChange={(e) => {
                        const executor = e.target.value;
                        updateItem(idx, {
                          executor,
                          transport: "auto",
                          provider: "",
                          model: "",
                          permission_mode: "read-only",
                        });
                      }}
                    >
                      {item.executor === "builtin" && <option disabled value="builtin">{t("旧分工，请选择 Agent", "Legacy item — select agent")}</option>}
                      {codingAgents.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.id} ({a.available ? "ok" : "off"})
                        </option>
                      ))}
                    </select>
                    <select
                      className="coord-select"
                      aria-label={t("执行位置", "Execution location")}
                      value={item.execution_location}
                      onChange={(e) => updateItem(idx, { execution_location: e.target.value })}
                    >
                      <option value="direct">direct</option>
                      <option value="worktree">worktree</option>
                    </select>
                    <select
                      className="coord-select"
                      aria-label={t("权限模式", "Permission")}
                      value={item.permission_mode}
                      onChange={(e) => updateItem(idx, { permission_mode: e.target.value })}
                    >
                      <option value="read-only">read-only</option>
                      <option value="ask">ask</option>
                      <option value="auto">auto</option>
                    </select>
                    <button
                      type="button"
                      className="desk-icon"
                      aria-label={t("删除分工项", "Remove item")}
                      onClick={() => removeItem(idx)}
                    >
                      <Trash2 />
                    </button>
                  </div>
                  <div className="coord-item-row">
                    {item.executor !== "builtin" && (item.model ||
                      codingAgents.some(a => a.id === item.executor && a.supports_model_override)) && (
                      <label className="coord-inline-field coord-model-field">
                        <span>{t("执行模型", "Worker model")}</span>
                        <input
                          className="coord-input"
                          value={item.model}
                          placeholder={t("使用 CLI 默认模型", "CLI default model")}
                          onChange={(e) => updateItem(idx, { model: e.target.value })}
                        />
                      </label>
                    )}
                    {item.executor === "codex" && (
                      <label className="coord-inline-field">
                        <span>{t("通信协议", "Transport")}</span>
                        <select className="coord-select"
                          value={item.transport === "stream-json" ? "stream-json" : "app-server"}
                          onChange={(e) => updateItem(idx, {
                            transport: e.target.value === "stream-json" ? "stream-json" : "app-server",
                          })}>
                          <option value="app-server">App Server</option>
                          <option value="stream-json">{t("exec（非交互）", "exec (non-interactive)")}</option>
                        </select>
                      </label>
                    )}
                  </div>
                  <textarea
                    rows={2}
                    className="coord-textarea"
                    aria-label={t("任务指令", "Item prompt")}
                    placeholder={t("明确要完成的调查、验证或输出要求", "Describe exact assignment & verification prompt")}
                    value={item.prompt}
                    onChange={(e) => updateItem(idx, { prompt: e.target.value })}
                  />
                  <Dependencies items={draftItems} item={item} zh={zh} change={depends_on => updateItem(idx, { depends_on })} />
                  <div className="coord-item-meta-grid">
                    <label className="coord-mini-field">
                      <span>{t("预期交付", "Expected handoff")}</span>
                      {Array.isArray(item.expected_handoff) ? (
                        <textarea
                          rows={1}
                          className="coord-textarea"
                          value={item.expected_handoff.join("\n")}
                          onChange={(e) => updateItem(idx, { expected_handoff: e.target.value.split("\n") })}
                        />
                      ) : <code>{JSON.stringify(item.expected_handoff)}</code>}
                    </label>
                    <label className="coord-mini-field">
                      <span>{t("允许范围 (路径)", "Allowed scope")}</span>
                      <ListInput
                        value={writePaths(item.allowed_scope).join(", ")}
                        placeholder="apps/desktop/src"
                        onChange={(items) => updateItem(idx, { allowed_scope: Array.isArray(item.allowed_scope) ? items :
                          { ...item.allowed_scope, [item.allowed_scope.write_paths && !item.allowed_scope.paths ? "write_paths" : "paths"]: items } })}
                      />
                    </label>
                    <label className="coord-mini-field">
                      <span>{t("验收标准", "Acceptance criteria")}</span>
                      <ListInput
                        value={item.acceptance_criteria.join(", ")}
                        placeholder={t("列出关键结论与命令证据", "List required findings/tests")}
                        onChange={(items) => updateItem(idx, { acceptance_criteria: items })}
                      />
                    </label>
                    <label className="coord-mini-field">
                      <span>{t("关联节点 (可选)", "Node refs (optional)")}</span>
                      <ListInput
                        value={item.node_refs.map((r) => (typeof r === "string" ? r : String(r.node_id ?? ""))).join(", ")}
                        placeholder={nodes[0]?.id ?? t("留空表示无绑定节点", "Empty = no node binding")}
                        onChange={(items) => updateItem(idx, { node_refs: items })}
                      />
                    </label>
                  </div>
                  </fieldset>
                </details>
              ))}
            </div>

            {canRevise && (editingActive || draft?.status === "draft") && <div className="coord-confirm-bar">
              <span className="coord-muted">
                {draftChanged
                  ? t("当前草案已更新，请先核对版本。", "Review the latest draft before confirming.")
                  : legacyWorker
                  ? t("请为旧分工选择本机 Agent 并保存草案。", "Select a local agent for each legacy item and save the draft.")
                  : editingActive
                  ? t("草案有未保存编辑，请先点击「保存草案」校验后再确认。", "Save draft to validate changes before confirming.")
                  : draft?.status === "draft"
                    ? t(
                        `立即启动 ${readyCount} 项，排队等待 ${queuedCount} 项`,
                        `Start ${readyCount} immediately, ${queuedCount} queued`,
                      )
                    : t(`当前草案状态：${draft?.status ?? "-"}`, `Draft status: ${draft?.status ?? "-"}`)}
              </span>
              <button
                type="button"
                className="coord-btn coord-btn-primary"
                disabled={!canConfirm || !!busy}
                onClick={() => void handleConfirm()}
              >
                <Play size={14} />{" "}
                {t(`确认并启动 ${readyCount} 项`, `Confirm & start ${readyCount}`)}
              </button>
            </div>}
          </div>
        )}
  </>);
}
