## Purpose

定义 MemCanvas 基于隐藏 Git 引用的每回合代码检查点、硬化 Git 子进程与原子工作树清理，以及遵守 3 条安全不变量的原子文件+对话回滚机制，确保用户在回退任意回合时可安全预览并可选还原对应工作树文件改动。

## ADDED Requirements

### Requirement: 隐藏 Git 引用每回合代码检查点与硬化子进程

在绑定合法 Git 仓库的工作区中执行编码回合前后，服务端 SHALL 使用临时隔离索引文件（`GIT_INDEX_FILE`）执行 `git add -A`、`git write-tree`、`git commit-tree -p HEAD` 与 `git update-ref`，将工作树完整状态（含未跟踪文件，遵循仓库 `.gitignore`）写入隐藏引用 `refs/memcanvas/checkpoints/<scope>/ordinal/<n>`（不污染用户分支、提交历史、`HEAD` 或暂存区索引），并在运行记录中关联检查点元数据（`checkpoint_ref`、`checkpoint_ordinal`、`checkout_scope`、`base_head`）。

所有检查点与工作树 Git 子进程调用 MUST 附带硬化参数与环境约束：`safe.bareRepository=explicit`、`gc.auto=0`、`maintenance.auto=false`、`core.fsmonitor=false`、`core.hooksPath=/dev/null`、`GIT_OPTIONAL_LOCKS=0`、`GIT_TERMINAL_PROMPT=0`、`GIT_NO_LAZY_FETCH=1` 以及防止越界父仓库探测的 `GIT_CEILING_DIRECTORIES`。工作树废弃清理 SHALL 采用原子同级 `.removing-*` 目录暂存与最后移出 `.git` 的顺序，避免清理中断留下半损坏的工作树注册状态。

#### Scenario: 编码回合自动写入隐藏检查点且不触碰用户分支与暂存区

- **WHEN** 用户在隔离工作树或已绑定 Git 仓库中完成一轮包含新建与修改文件的编码回合
- **THEN** 服务端在 `refs/memcanvas/checkpoints/...` 下记录前后检查点树对象，`git status`、`git log` 与用户原有暂存区保持完全不受检查点流程污染

#### Scenario: 废弃工作树采用原子 `.removing-*` 暂存删除

- **WHEN** 用户清理一个不再需要的隔离执行工作树
- **THEN** 服务端先将目标目录原子重命名为同级 `.removing-*` 暂存目录再执行清理与引用注销，不留下半删的注册目录

### Requirement: 三大安全不变量保护的原子文件+对话回滚

`POST /api/agent/sessions/{session_id}/rewind` SHALL 支持显式选择 `restore_files: boolean`（默认 `false` 仅回退对话以保持向后兼容），并严格遵守三条原子安全不变量：
1. **隔离工作树保护**：仅当目标回合及待回滚区间的检查点归属受 MemCanvas 托管的隔离工作树（或用户明确确认的安全作用域且无冲突活跃写运行/租约/进行中 Git 操作）时才允许文件还原；若检测到跨仓或无匹配检查点则明确拒绝并返回可操作原因。
2. **先验先退对话再动磁盘**：MUST 先完成权限校验、协调保护守卫、检查点对象完整性核验与会话/运行记录的回滚准备，确认会话可安全回退后再操作磁盘文件。
3. **写盘前双备份自动恢复**：在向工作树写出目标检查点树前，MUST 先将当前工作树状态保存至 `refs/memcanvas/pre-rewind/<id>` 隐藏引用并备份 `.git/index`；若检出或清理过程中出现任何异常，系统 MUST 自动从 `pre-rewind` 引用与索引备份恢复磁盘并回滚数据库事务，严禁出现「对话已回退但文件半损」或「文件已改动但对话未退」的撕裂状态。

前端 `Message.tsx` 上的回滚按钮 MUST 弹出双模式确认弹窗：清晰区分「同时还原文件改动」（展示受影响回合数与检查点信息，不满足条件时禁用并说明原因）与「仅回退对话保留文件」；确认回滚后将原用户提示词与原附件引用无损恢复至底部输入框供用户继续修改重发。

#### Scenario: 用户选择「同时还原文件改动」原子回退代码与对话

- **WHEN** 用户在隔离工作树会话中完成第 1、2 轮代码修改，在第 2 轮用户消息上点击回滚并选择「同时还原文件改动」
- **THEN** 服务端先写入 `pre-rewind` 备份，将工作树原子还原至第 2 轮开始前检查点状态，标记第 2 轮为 `rewound`、清空外部会话句柄并暂停队列，同时把第 2 轮原提示词与附件放回底部输入框

#### Scenario: 磁盘恢复中途异常时自动回滚至 `pre-rewind` 保持一致性

- **WHEN** 文件还原阶段发生受控 I/O 或 Git 异常
- **THEN** 服务端利用 `pre-rewind` 隐藏引用与 `.git/index` 备份恢复原有工作树并撤销本次回滚操作，向前端返回冲突错误且对话与磁盘均无撕裂
