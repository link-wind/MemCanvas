## Why

前几轮在 `agent-first-desktop-workbench` 上持续叠加功能后，虽然底层能力（多会话、受管工作树、分叉合入、结构化记忆与本机 CLI）已经完备，但前端界面与交互流程变得臃肿且割裂：主工作台拆出 76 KB 的独立三段式分工表单（`TaskPlanWorkbench.tsx`）、53 KB 的总控页（`BotHome.tsx`）、42 KB 的重叠样式表（`desk.css` + `coordination.css`），消息流里多层卡片套娃、输入框常驻 5 个底层技术控件，日常提一个需求被迫在表单、复盘、分屏、画布与 Diff 页之间反复跳转。

通过实测本机 Orca 1.4.315（搭配 Gemini Neon 跑完双 Agent 协作闭环）并对照 Orca 源码（`native-chat` 与 `orchestration`），我们看清了下一阶段真正该做的事：**先做彻底的界面与流程减法，把“对话本身就是协作入口”落到位，再把 MemCanvas 最核心的差异化能力——项目结构理解、长期决策记忆与版本证据追溯——以极简方式嵌回对话中。**

## What Changes

- **做减法：收起或移除重型默认界面与底层控件**
  - 默认对话流不再内嵌多层 `desk-recap` 任务卡、常驻「上次复盘」「打开会话」「定点重试」「定向收件箱」按钮堆砌。
  - 默认不再弹出或跳转至重型三段式表单 `TaskPlanWorkbench` 填 `item_key` / `depends_on` / `allowed_scope`；高阶参数全部折叠到「调整细节」二级抽屉。
  - 输入框从 5 个常驻技术控件（执行器 / 协议 / 裸模型文本框 / 执行位置 / 权限）精简为 **3 个高频控件（`+` 附加与 `@` 引用 · `权限` · 统一的 `Agent · 模型`）+ 上下文用量环 + 发送/停止**，协议与工作树按场景自动决定。
  - 统一并瘦身 `desk.css` 与 `coordination.css` 为单一极简对话 token 体系，不再平行维护两套视觉语言。
- **重塑极简对话体验（参考 Orca `native-chat`）**
  - 建立 `46rem`（736 px）居中单阅读栏与 4 级灰度阶梯（98% 标题/用户 · 88% AI 正文 · 58% 过程事件 · 40% 悬停行内操作）；AI 回复去边框直接排在画布上，仅用户消息与需拍板决策卡用 4%–7% 淡底色。
  - 一轮思考与工具调用完成后自动折叠为一行 `已工作 N 秒 ›`（展开后 4 行渐隐预览）；派工、Agent 间问答、交付回报与记忆变更全部统一为同一套 1 行 `EventRow`。
  - 交付文件改动紧跟在回答下方以单行 Diff 条呈现，支持在对话内展开并点击具体行写批注、带回输入框追问；长对话右侧提供 3 px 极细消息导航刻度条。
  - 输入框上方按需贴合单行 Dock，展示活动工作者或待处理审批卡，空闲时自动隐藏。
- **升级自然多 Agent 协作闭环（参考 Orca `orchestration`）**
  - **对话内轻量确认分工**：协调者在对话内以冷静的 3 行卡片列出分工、写范围与单个主按钮「确认并开始」，用户说清楚规则即可推进，保留显式授权底线。
  - **Agent 间自主问答不打断用户**：工作者提出的问题若可由用户已确认的规则或已采纳项目记忆直接回答，协调者直接代答并以 1 行静默事件记入对话；仅新歧义、权限提升、代码合入或记忆采纳才打断用户。
  - **原会话继续追问替代“整项重试”**：工作者完成后可释放资源但保留会话与上下文，用户或协调者可直接向原工作者发起只读核对或补充追问（沿用 `follow_up_of` 血缘与原外部会话恢复），确需重跑时才退回重试。
  - **静默完成归协调者，待办只记需人事项**：普通完工回报自动唤醒协调者汇总与验证，不再把每个子任务完成都堆进用户待办。
- **将项目记忆嵌入“做决定的那一刻”**
  - 执行前在对话内以 1 行静默提示显示命中的已采纳项目规则（`◈ 已参考 N 条项目决策 ›`），可展开核对版本与来源。
  - 验证交付后，仅将可复用的业务决策、约束或未决问题以 1 行卡片呈现在结果下方（`◈ 建议记住 · 采纳 / 忽略`），一键写回长期记忆并保留代码行、测试与提交证据链，无需离开对话去操作独立记忆面板；完整 React Flow 架构画布保持一键按需打开。

## Capabilities

### New Capabilities

- `minimal-chat-surface`: 单阅读栏极简对话界面规范，覆盖四级灰度、去框正文、一轮工作折叠、统一 1 行事件行、回复下方内联 Diff 与行级批注、3 控件极简输入框 + 贴合 Dock，以及右侧细线消息导航条。
- `conversational-agent-orchestration`: 对话驱动的多 Agent 协作闭环，覆盖对话内轻量分工确认、协调者依据已确认规则直接回应工作者提问、静默完成归协调者而待办仅计需人请求，以及工作者释放后沿原会话继续追问的血缘追踪。
- `ambient-project-memory`: 将 MemCanvas 长期项目记忆融入对话关键节点（执行前 1 行规则命中、交付后 1 行决策采纳与版本证据回溯），无需频繁切页操作独立记忆管理面板，同时保持与 React Flow 画布和 MCP 检索的严格一致。
- `workbench-subtraction-and-focus`: 桌面端信息架构与代码瘦身约束，明确收起/降级的重型表单、多余控件与重叠样式，建立核心组件体积、首屏分包与交互降噪的硬性验收门槛。

### Modified Capabilities

<!-- openspec/specs/ 下尚无主基线规格；上述 4 项作为本阶段增量规格，替代 agent-first-desktop-workbench 中重型独立分工台与 5 控件输入栏的默认暴露约定，不破坏旧工作区数据兼容。 -->

## Impact

- **前端（`apps/desktop/src/`）**：重构 `features/bots/Timeline.tsx`、`features/agents/ThreadComposer.tsx`、`features/bots/BotHome.tsx`；拆解并降级 `features/coordination/TaskPlanWorkbench.tsx`（76.8 KB）与 `CoordinatorFollowUp.tsx`；收敛 `desk.css` 与 `coordination.css`；新增极简对话原语目录 `features/chat/`（`TurnStatusLine`、`EventRow`、`CalmCard`、`InlineTurnDiff`、`MemoryReceiptRow`、`MessageRail`、`MinimalComposer`）。
- **后端（`packages/memcanvas-server/` & `packages/memcanvas-core/`）**：保留全部既有 SQLite 表与历史工作区兼容；在 `orchestration/` 与 `storage/` 增量补充 `worker_follow_up`（沿原会话唤醒追问）、`coordinator_relay`（协调者直接回复工作者问题并记为非打断事件）、`inline_diff_notes`（按文件/行/指纹暂存与定向发送）及 `ambient_memory_hits`（返回本轮命中的记忆规则摘要与版本）。
- **兼容性与边界**：不改动已有安装版或用户个人工作区数据；保留旧工作区数据库、画布深链、完整架构画布、全页设置与本机 CLI 账户体系；不引入付费网关依赖、不自动推送远端 Git、不自动未经确认采纳长期记忆。
