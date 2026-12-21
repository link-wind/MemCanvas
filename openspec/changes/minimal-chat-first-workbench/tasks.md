## 1. P0：减法瘦身与极简对话原语

- [x] 1.1 新建 `apps/desktop/src/features/chat/` 目录与统一极简语义样式表 `chat-tokens.css`（定义 `46rem` 单阅读栏、四级中性灰度、明暗双主题与零位移悬停操作），并建立 `TurnStatusLine`、`EventRow`、`CalmCard`、`MessageRail` 原语组件及单测
- [x] 1.2 重构 `apps/desktop/src/features/bots/Timeline.tsx` 为轻薄时间线映射层：移除多层 `desk-recap` 套娃卡与常驻按钮堆砌，AI 正文去外框排版，基于 `agent_spans` 将回合过程自动折叠为单行 `TurnStatusLine`（保留展开状态）
- [x] 1.3 用 `MinimalComposer` 替换 `apps/desktop/src/features/agents/ThreadComposer.tsx` 的默认 5 控件栏，收敛为 `+`（附加与 `@` 引用）、`权限`、合并的 `Agent · 模型`、上下文环与发送/停止；协议自动选择，工作树隔离默认自动启用并将 `ExecutionLocationMenu` 下沉至设置/专家折叠项
- [x] 1.4 拆分 `apps/desktop/src/features/bots/BotHome.tsx`（抽离侧栏、主对话流与画布宿主），合并清理 `desk.css` 与 `coordination.css` 中重复的卡片和按钮规则，补齐 P0 单元测试与 1024×680 / 1440×900 明暗双主题零横向溢出检查

## 2. P1：对话内分工、静默完工与 Agent 间问答

- [x] 2.1 在后端扩展 `packages/memcanvas-server/src/memcanvas_server/orchestration/inbox.py`、`routes.py` 与 `bot_home.py`：新增 `agent_qa` / `memory_context` / `follow_up` 事件类型，区分协调者常规消息（`completion_report`、常规 `progress`、已代答 `agent_qa`）与需人决策项，确保普通完工仅唤醒协调者而不计入用户 `pending_decision_count`
- [x] 2.2 实现 `POST /api/tasks/{task_id}/relay` 协调者代答链路：工作者提问优先交由协调者结合已确认规则与活跃项目记忆判断；可确定回答时直接回传工作者并记录 1 行静默 `agent_qa` 事件，涉及新歧义、越权写路径或外部副作用时升级为 `coordination_decisions`；补充后端单元测试
- [x] 2.3 在主对话中以轻量 `CalmCard` 呈现分工建议（列出目标、写范围与单一主按钮「确认并开始」），直连幂等 `POST /api/tasks/{task_id}/confirm` 与 `useDispatchReceipt` 断线核实，并确保普通聊天发送不触发派工
- [x] 2.4 将 `apps/desktop/src/features/coordination/TaskPlanWorkbench.tsx` 降级为按需懒加载的「调整细节」二级抽屉，并将 `CoordinatorFollowUp.tsx` 与 `TaskConversation.tsx` 的日常进度与复盘汇总收拢进主对话 `EventRow`；完成 P1 前后端集成测试

## 3. P2：内联差异批注与释放后原会话追问

- [x] 3.1 在 SQLite 增量迁移中为 `agent_runs` 追加可空列 `follow_up_of_attempt_id`，并实现 `POST /api/tasks/{task_id}/attempts/{attempt_id}/follow-up`：默认以只读模式优先经 `external_session_json` 唤醒已释放工作者原会话，CLI 不支持或会话失效时自动回退为带原始指令与历史问答的只读重放，记录 `follow_up` 事件且不覆盖首次交付凭证；补齐后端单测
- [x] 3.2 在运行/交付回报中附带轻量文件变更统计，新增 `InlineTurnDiff` 原语挂在回答下方（单文件压为一行、按需拉取统一差异、大文件自动截断并引导至懒加载 Git 审查视图）
- [x] 3.3 实现对话内行级差异批注草稿暂存（含文件路径、行号与行内容指纹），支持点击代码行添加批注并选择「发送当前文件批注」或「带入输入框 / 发送全部批注」定向交回协调者或对应工作者
- [x] 3.4 新增输入框上方按需贴合的 `ComposerDock`（空闲完全隐藏；协作中显示单行活动工作者状态或待处理决策卡）与可按需展开的 `WorkerPeekPane` 侧窗格，并在释放后支持从主对话一键向原工作者发起追问；完成 P2 交互与端到端测试

## 4. P3：决策时刻的隐形记忆闭环

- [x] 4.1 在 SQLite 增量迁移中为 `agent_runs` 追加 `memory_hits_json`，实现执行前已采纳项目记忆检索透出（严格排除 `pending`/`rejected` 候选），复用代码引用漂移检测标注过时规则，并补齐后端单测
- [x] 4.2 收紧 `orchestration/memory_cycle.py` 的结构化记忆候选提炼：仅在测试或交付验证通过后提取可复用业务规则、架构决策与硬约束（附代码位置、测试摘要或提交指纹），禁止自动写入整段聊天日志或原始工具输出
- [x] 4.3 实现 `MemoryReceiptRow` 原语并接入主对话：执行前展示 1 行 `◈ 已参考 N 条项目决策 ›`（展开可看版本与漂移警示）；交付后展示 1 行 `◈ 建议记住 · 采纳 / 忽略` 直连 `/memory-candidates/{id}/review` 生成不可变快照，并验证新会话与 `memcanvas-mcp` 立即可检索
- [x] 4.4 打通对话内记忆芯片与完整 React Flow 画布的一键无损往返：点击节点名定位高亮画布对应节点，返回主对话完整恢复滚动偏移、展开的思考/差异区、未发送草稿与暂存批注；完成 P3 前后端及 MCP 复用测试

## 5. P4：实景端到端验收与体积/性能闸门

- [x] 5.1 编写并运行完整多 Agent 实景 Playwright E2E 用例（隔离 Git 仓库 + 模拟 CLI，不消耗真实额度）：验证「说清一次业务规则 → 轻量确认双 Agent 分工 → 协调者代答测试员不打断用户 → 单文件内联 Diff 行批注 → 释放后原会话追问断言 → 对话内一键采纳规则 → 新会话命中该规则」全闭环
- [x] 5.2 运行历史工作区兼容性回归：在包含旧 `legacy` 计划、既有会话、受管工作树与旧版记忆的 SQLite 工作区副本上打开新版应用，验证数据零改写、旧记录可读、全页设置与独立画布切换正常
- [x] 5.3 执行减法瘦身与首屏性能闸门检查：核对主入口构建产物未提前拉入 `vendor-flow` / `vendor-elk` 或懒加载表单抽屉，核对 `BotHome.tsx` / `Timeline.tsx` / `ThreadComposer` 与协作样式收敛情况，清理确认无用的遗留样式与死代码
- [ ] 5.4 运行全量前端单测、后端相关测试与端到端回归，在独立构建目录打包 macOS 应用并完成原生启动握手与窗口交互复测（不替换已安装版、不修改用户工作区），将验收证据记录归档
