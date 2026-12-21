export function formatErrorCode(
  err: { code: string; item_key?: string; [k: string]: unknown },
  zh: boolean,
): string {
  const prefix = err.item_key ? `[${err.item_key}] ` : "";
  const map: Record<string, [string, string]> = {
    dependencies: ["等待前置分工验收", "Waiting for dependencies"],
    pending_decision: ["等待决策", "Waiting for a decision"],
    paused: ["派工已暂停", "Dispatch paused"],
    stale: ["输入已变化，请重新核对", "Inputs changed, review again"],
    revision_pending: ["等待确认新分工", "Waiting for plan confirmation"],
    prior_execution: ["上次执行尚未结束", "Earlier attempt still active"],
    empty_plan: ["请至少添加一条分工项", "Add at least one plan item"],
    duplicate_item_key: ["存在重复的分工标识", "Duplicate item key"],
    unknown_dependency: ["引用了不存在的前置依赖", "References an unknown dependency"],
    dependency_cycle: ["存在循环依赖", "Dependency cycle detected"],
    executor_unavailable: ["所选执行器当前不可用", "Selected executor is unavailable"],
    agent_unavailable: [
      "无法起草，请检查本机 Agent 的路径和登录状态",
      "Check the local agent path and sign-in",
    ],
    agent_timeout: ["起草超时，请重试或手工分工", "Planning timed out. Retry or assign manually."],
    unknown_provider: ["模型提供商未配置", "Provider is not configured"],
    git_required: ["所选代码执行器需要绑定 Git 仓库", "Git repository required for coding executor"],
    hard_path_isolation_unsupported: [
      "执行器不支持硬性路径隔离，拒绝静默降级",
      "Executor lacks hard path isolation (refusing downgrade)",
    ],
    unauthorized_scope: ["允许范围包含越界路径", "Allowed scope contains out-of-bounds path"],
    write_blocked_until_m4: [
      "写操作需使用隔离工作树编码执行器",
      "Write execution requires a coding executor",
    ],
    capability_mismatch: ["执行器能力与位置/权限不匹配", "Executor capability mismatch"],
    overlapping_write_scope: [
      "并行写任务存在重叠写范围",
      "Parallel write items have overlapping write scopes",
    ],
    parallel_direct_write_conflict: [
      "并行写任务不能共用主目录，请改用 worktree",
      "Parallel write items cannot share direct checkout; use worktree",
    ],
    upstream_merge_required: ["需先合入上游工作树提交", "Upstream worktree must be merged first"],
    target_commit_mismatch: ["目标分支缺少上游已合入提交", "Target branch missing required upstream commit"],
    target_commit_changed: [
      "目标分支发生外部提交变化，请复验后再放行",
      "Target commit changed externally; re-verify plan",
    ],
    stale_node_ref: ["引用的节点已变更或不可访问", "Referenced node changed or unavailable"],
    provider_unavailable: [
      "模型离线或不可用，已保留目标供重试或手工编排",
      "Model offline/unavailable; goal preserved for retry or manual authoring",
    ],
    invalid_model_output: [
      "模型返回结构无效，已保留原目标和原始输出",
      "Model returned invalid structure; goal & raw output preserved",
    ],
  };
  const pair = map[err.code];
  const label = pair ? (zh ? pair[0] : pair[1]) : err.code;
  const extra = err.cycle
    ? ` (${JSON.stringify(err.cycle)})`
    : err.items
      ? ` (${JSON.stringify(err.items)})`
      : "";
  return prefix + label + extra;
}
