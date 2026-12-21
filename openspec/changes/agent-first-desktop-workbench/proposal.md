## Why

当前的协作入口分散在画布、所选会话和计划弹窗里。下一阶段让开发者在一个长期保留的 Bot 主对话里交代目标、确认分工、处理阻塞，沿同一条任务记录核对代码和记忆，下一次开工仍能查到上次决策的依据。

## What Changes

- **BREAKING** 普通打开项目进入 [Bot 主页](bot-home.html)。左侧选择 Bot 与子会话，中间看主对话，右侧看该 Bot 的任务和资源。点击「并排查看」进入当前任务的执行流，返回恢复原消息、草稿和焦点。启动、派工、收到提问均不自动切换分屏。
- 协作区采用黑白灰主题与紧凑列表。以 shadcn/ui 的 Mira 与 Neutral 为样式参考，优先用 Base UI 解决复杂交互。保留原生弹窗、折叠、现有通知和记忆画布。按场景验证新组件，守住键盘操作、阅读位置、离线使用与首屏性能。
- 以用户选定的 Orca 三栏协作界面为交互依据。增加项目内持久 Bot、任务编号、来源会话与可回跳的派工和回报。协调者从只读资料起草分工和依赖，用户可修改、退回或确认。保留独立会话、旧计划与画布深链。
- 将任务、子任务、派发尝试、会话和工作树分别建模。用同一份待办记录处理定向回复和权限请求。断线、重试、暂停、释放执行器和清理工作树分别处理。
- 把项目解构和长期记忆接入工作过程。派工前核对模块、代码引用和版本，交接时送达上游证据，结束后逐项审核候选，下次任务能还原知识来源。
- 提供独立 Git 页面和任务内预览。先交付按 worktree 查文件与 diff，再引入经确认的本地提交、串行合入、分叉复审和清理保护。无 Git 时保留文件和记忆。
- 本期「连接」显示本地执行器与项目资源的实际能力。「自动化」限本地事件生成提醒或待审草稿。远程 Bot、定时无人值守执行、完整交互式终端、自动推送与外部消息系统留待以后。

## Capabilities

### New Capabilities

- [parallel-execution-desk](specs/parallel-execution-desk/spec.md) — Bot 主页、任务与会话回跳、按需并排、工作树布局、恢复与可访问性。
- [reviewed-agent-plans](specs/reviewed-agent-plans/spec.md) — 只读起草、人工确认、派工和依赖、决策、定向消息、交接、重试与本地规则。
- [project-memory-cycle](specs/project-memory-cycle/spec.md) — 模块解构、输入核对、变更影响、审核、复用与追溯。
- [worktree-review](specs/worktree-review/spec.md) — 工作树选择、文件差异、行级反馈、集成与分叉处理。

### Modified Capabilities

<!-- openspec/specs 当前没有已归档的规范。旧三页方案的兼容与归档顺序见 design.md。 -->

## Impact

- 保留 Tauri、React、Zustand、本地 Python 引擎、SQLite 与 MCP。调整窗口导航、运行订阅、协调服务和工作树关联。增量升级工作区，旧数据可读，先以可回退入口交付。
- 先在真实的两条执行流上验证主页，再实现从空目标到受控派发，接通 Git 与记忆，最后在打包版验收完整协作。主样稿只定义交互和视觉，示例数据不作为运行证据。
- [产品定位](../../../PRODUCT.md) · [完整设计与里程碑](design.md) · [桌面规范](../../../apps/desktop/DESIGN_SYSTEM.md) · [组件调研](../../../docs/desktop-ui-research.html) · [任务和验收](tasks.md)。当前阶段仅更新规划。
