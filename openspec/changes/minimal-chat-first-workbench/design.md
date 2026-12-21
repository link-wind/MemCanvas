## Context

本设计承接 [proposal.md](./proposal.md) 的减法与对话优先目标，落地 4 项新增规格：[minimal-chat-surface](./specs/minimal-chat-surface/spec.md)、[conversational-agent-orchestration](./specs/conversational-agent-orchestration/spec.md)、[ambient-project-memory](./specs/ambient-project-memory/spec.md) 与 [workbench-subtraction-and-focus](./specs/workbench-subtraction-and-focus/spec.md)。设计参考已完成实测的本机 Orca 协作闭环、Orca 源码分析（[docs/orca-source-review.md](../../../docs/orca-source-review.md)）以及已验证视觉与交互原型的 [chat-minimal-study.html](../agent-first-desktop-workbench/chat-minimal-study.html)。

### 现状审计：保留什么、减掉什么

前几轮（v0.4）已沉淀出稳固的底层基础设施，**本阶段复用而不推倒重来**：

- **本机 CLI 与账户体系**：已移除 Magpie 与云端网关配置；`coding/accounts.py`、`coding/codex_app_server.py`（支持 `turn/steer`、审批与提问）、`orchestration/cli_draft.py` 以及全窗口 `SettingsPage.tsx` 运行稳定。
- **持久化与受管工作树**：SQLite 已具备 `agent_sessions`（含 `external_session_json`）、`agent_runs`、`agent_spans`（步骤耗时）、`coordination_tasks`、`task_drafts`、`task_confirmations`、`plan_items`、`plan_item_attempts`、`coordination_events`、`coordination_decisions`、`workbench_timeline`、`execution_checkouts`、`memory_candidates` 与 `snapshots`。
- **打包隔离基线**：`apps/desktop/vite.config.ts` 已启用 `onlyExplicitManualChunks: true`，将 `@xyflow`（`vendor-flow`）与 `elkjs`（`vendor-elk`）隔离为按需分包。

真正造成使用阻力的是**前端默认路径过度膨胀与编排语义偏表单化**：

| 现有模块 | 当前体积 | 核心问题 |
|---|---:|---|
| `apps/desktop/src/features/coordination/TaskPlanWorkbench.tsx` | 76.8 KB | 默认主路径承担重型三段式分工表单（手填 `item_key` / `depends_on` / `allowed_scope` / `node_refs`、定向收件箱等） |
| `apps/desktop/src/features/bots/BotHome.tsx` | 53.4 KB | 混合窗口布局、会话切换、画布内联、任务抽屉与多套弹层状态，单文件状态耦合过重 |
| `desk.css` (22.7 KB) + `coordination.css` (19.5 KB) | 42.2 KB | 两套平行维护的卡片、边框、徽章与按钮样式，导致界面视觉层级割裂 |
| `apps/desktop/src/features/bots/Timeline.tsx` | 18.0 KB | 对话流里多层 `desk-recap` 套娃卡片与常驻操作按钮，阅读噪音高 |
| `apps/desktop/src/features/agents/ThreadComposer.tsx` | 15.1 KB | 默认常驻 5 个底层技术控件（执行器 / 协议 / 裸模型输入 / 执行位置 / 权限） |
| `CoordinatorFollowUp.tsx` (11.6 KB) + `TaskConversation.tsx` (10.0 KB) | 21.6 KB | 协调者复盘、消息流与主对话割裂在独立子页，用户被迫频繁跳转 |

## Goals / Non-Goals

**Goals:**

- **先做减法**：建立 `features/chat/` 极简对话原语层与单一语义 token 样式表，显著收敛 `BotHome.tsx`、`Timeline.tsx`、`ThreadComposer.tsx` 与 `TaskPlanWorkbench.tsx` 的默认复杂度和代码体积。
- **对话内闭环**：在不破坏显式授权与幂等恢复的前提下，将“分工确认 → Agent 间问答 → 静默完工汇总 → 内联 Diff 批注 → 释放后原会话追问”收拢进居中单阅读栏。
- **隐形记忆**：将 MemCanvas 差异化能力（已采纳决策命中、代码漂移提示、验证后一键沉淀为带快照证据的长期记忆）自然嵌入对话关键节点，同时保持与 React Flow 画布和 `memcanvas-mcp` 的完全一致。
- **零破坏演进**：所有 SQLite 与接口改动保持纯增量向后兼容，不改写旧工作区历史数据，不拉大首屏分包体积。

**Non-Goals:**

- 不实现多账户自动切号或云端同步；继续沿用本机 CLI 当前登录态与手动/可选刷新。
- 不做完整交互式 PTY 终端接管、不做跨机器/远程 Agent 编排。
- 不替换或重写现有 React Flow 架构画布及全窗口设置页，仅优化往返体验与延迟加载边界。
- 不允许未经用户确认自动写入长期记忆、自动启动写入型工作者或自动 `git push`。

## Decisions

### 1. 统一极简对话原语层（`features/chat/`）与大组件瘦身方案

**决策**：新建共享原语目录 `apps/desktop/src/features/chat/` 与单一主题 token 文件 `chat-tokens.css`，同时作为主对话（Coordinator）与工作者侧窗格（Worker）的唯一渲染层；旧 `desk.css` 与 `coordination.css` 中重复的卡片、徽章和输入样式逐步迁移并删除。

- **视觉文法与阅读契约**：
  - 主对话与输入框共享 `max-width: 46rem`（736 px）居中列；使用 4 级中性灰度阶梯（`--chat-ink-strong` 98%、`--chat-ink-prose` 88%、`--chat-ink-faint` 58%、`--chat-ink-chrome` 40%）。
  - AI 正文去外框直接排在画布背景上；仅用户消息气泡与需拍板决策卡使用 4%（浅色）/ 7%（深色）极淡底色与极轻描边。
  - 历史消息行内动作（复制 / 引用 / 跳转）默认 `opacity: 0` 且固定占位，悬停或聚焦时显现，保证零布局位移。
  - 仅在运行状态点、Git 增删行、代码漂移警示与画布节点类型中保留克制的功能色。
- **原语清单**：
  - `TurnStatusLine`：运行中展示实时耗时与当前动作；结束后基于 `agent_spans` 自动收折为一行 `已工作 N 秒 ›`，展开后默认 4 行渐隐预览与「显示更多」，展开态按 `runId` 存入 UI store 避免滚动丢失。
  - `EventRow`：统一呈现 1 行过程事件（派工开始、Agent 间问答、静默交付回报、记忆命中/更新），默认静音、可展开详情。
  - `CalmCard`：唯一允许淡底色与**至多 1 个主按钮**的决策卡，用于分工确认、权限审批与新歧义提问。
  - `InlineTurnDiff`：紧跟回复下方的紧凑文件变更条（单文件压为一行），按需拉取并展开行级差异与批注。
  - `MemoryReceiptRow`：执行前 `◈ 已参考 N 条项目决策 ›` 与交付后 `◈ 建议记住 · 采纳 / 忽略` 的统一单行原语。
  - `MessageRail`：视口右缘 3 px 极细刻度导航条，按用户提问生成刻度，悬停预览摘要，点击平滑定位。
  - `MinimalComposer` + `ComposerDock`：底栏收敛为 3 个高频控件（`+` 附加与 `@` 引用 · `权限` · 合并的 `Agent · 模型`）+ 上下文环 + 发送/停止；传输协议由后端按 Agent 自动选择，工作树隔离在并行写入场景自动启用；输入框上方仅在存在活动工作者或待处理审批时平滑贴合单行 `ComposerDock`，空闲完全隐藏。
- **存量文件减法拆解表**：

| 现有文件 | 处理方式 | 目标职责 |
|---|---|---|
| `Timeline.tsx` (18.0 KB) | 重构为轻薄编排器 | 只负责把 `workbench_timeline` 映射为 `features/chat/` 原语序列，移除多层 `desk-recap` 套娃卡 |
| `ThreadComposer.tsx` (15.1 KB) | 替换为 `MinimalComposer` | 从 5 个底层控件精简至 3 个高频控件；`ExecutionLocationMenu` 下沉至设置页/专家折叠项 |
| `BotHome.tsx` (53.4 KB) | 拆分为壳层 + 按需侧窗格 | 抽离 `WorkspaceRail`、`WorkerPeekPane` 与 `CanvasOverlayHost`，单文件聚焦顶层状态协调 |
| `TaskPlanWorkbench.tsx` (76.8 KB) | 降级为懒加载「调整细节」抽屉 | 默认主路径不再跳转或常驻展示；拆出纯数据校验与编辑器子模块，仅在点击「调整细节」时按需加载 |
| `CoordinatorFollowUp.tsx` (11.6 KB) + `TaskConversation.tsx` (10.0 KB) | 吸收进主对话流 | 进度摘要、建议与协作事件直接以 `EventRow` / `CalmCard` 融入主时间线 |
| `desk.css` + `coordination.css` (42.2 KB) | 收敛至 `chat-tokens.css` | 统一中性黑白灰变量，删除平行卡片、冗余边框与重复按钮规则 |

**备选方案与取舍**：曾考虑只在现有 `Timeline.tsx` 和 `desk.css` 上叠补丁隐藏按钮，但这会让 42 KB 的重叠样式和 76 KB 的表单耦合持续腐化，且无法在主对话和工作者窗格间共享同一套视觉密度。因此选择抽出一层极薄的 `features/chat/` 原语，并把重型表单退位为懒加载次级抽屉。

### 2. 对话驱动的多 Agent 协作闭环协议

**决策**：复用现有 `coordination_tasks`、`task_confirmations`、`coordination_events` 与 `coordination_decisions` 骨架，增量补齐 4 个关键机制，使日常协作不需要离开主对话：

```mermaid
sequenceDiagram
    actor U as 用户
    participant C as 协调者 (主对话)
    participant W as 受派工作者 (工作树)
    participant M as MemCanvas 记忆

    U->>C: 描述目标并确认关键规则
    C->>M: 检索已采纳规则与漂移状态
    M-->>C: 返回命中的活跃记忆 (memory_hits)
    C-->>U: 1 行 MemoryReceiptRow + 轻量分工 CalmCard
    U->>C: 点击「确认并开始」(幂等 /confirm)
    C->>W: 派发子任务并下发已确认规则
    W->>C: 提问：细节是否遵循已确认规则？
    alt 已有规则或已采纳记忆可直接回答
        C->>W: 直接代答 (POST /relay)
        C-->>U: 1 行静默 EventRow (不计入待办)
    else 新歧义 / 越权 / 合入
        C-->>U: ComposerDock 决策卡 + 待办 +1
        U->>C: 明确决定
        C->>W: 转发决定继续执行
    end
    W-->>C: 普通完工回报 (coordinator-only)
    C-->>U: 汇总结果 + InlineTurnDiff + 建议记住行
    Note over W: 释放工作树/进程，保留 session_id 与历史
    U->>C: 追问已释放的工作者 (follow-up)
    C->>W: 沿原会话唤醒只读核对 (follow_up_of)
    W-->>C: 返回精准行号/断言证据
    U->>M: 点击「采纳」写入快照版本
```

- **对话内轻量分工确认**：草稿生成后直接以 `CalmCard` 渲染在主对话中（展示分工标题、执行者与写范围），「确认并开始」直接调用既有的幂等接口 `POST /api/tasks/{task_id}/confirm` 并沿用 `useDispatchReceipt` 断线核实机制；普通聊天发送绝不触发确认接口。点击「调整细节」才懒加载高阶参数编辑器。
- **协调者代答工作者提问（`coordinator_relay`）**：
  - 在 `orchestration/inbox.py` 的 `Message.message_type` 中增量允许 `agent_qa` 与 `memory_context`、`follow_up`。
  - 新增 `POST /api/tasks/{task_id}/relay`：当工作者发起提问时，先交由协调者结合本轮已确认规则与已采纳项目记忆评估；若可确定回答，协调者向工作者回传答复（优先经由 `codex_app_server` / 活跃运行时答复对应 `question_id` 或 `turn/steer`），并在 `coordination_events` 写入一条 `message_type='agent_qa'`、`recipient_kind='attempt'` 的静默事件，**不创建 `coordination_decisions` 记录**。
  - 若涉及未确认的新业务歧义、超出 `allowed_scope` 的权限请求、外部副作用或分支合入，则走既有 `POST /api/tasks/{task_id}/decisions` 创建用户决策，进入 `inbox.unified` 与 `ComposerDock`。
- **普通完工归协调者，用户待办严格去噪**：
  - 在 `orchestration/inbox.py` 与 `bot_home.py` 中明确区分“协调者常规消息”与“需人介入事项”：`completion_report`、普通 `progress` 和已代答的 `agent_qa` 仅唤醒协调者刷新汇总与验证状态，绝不计入 `pending_decision_count` 或右栏/Dock 的待处理队列。
- **工作者释放后沿原会话追问（`worker_follow_up`）**：
  - **关键数据约束**：现有 `plan_item_attempts` 表设有 `idx_attempt_active` 唯一索引，且已完成项的 `handoff_json` 与 `verification_status` 是不可篡改的首次交付凭证。因此追问**不得覆盖或重写原 `plan_item_attempts` 行**。
  - **实现方案**：
    1. 在 `agent_runs` 表增量添加可空列 `follow_up_of_attempt_id TEXT`（复用 `AGENT_COLUMN_MIGRATIONS` 自动迁移）。
    2. 新增 `POST /api/tasks/{task_id}/attempts/{attempt_id}/follow-up`（默认只读模式 `read-only`，需要修改代码时再提示开启新写入尝试）。
    3. 优先读取原 `attempt.session_id` 对应 `agent_sessions.external_session_json` 恢复底层 CLI 会话（Codex App Server / Claude Code resume）；若底层 CLI 会话已过期或不支持恢复，则自动透明回退为在同一 `session_id` 下发起一次带“原始指令 + 交付摘要 + 历史问答”的只读新回合，并在 `coordination_events` 写入 `message_type='follow_up'`（`payload_json` 记录 `follow_up_of_attempt_id` 与 `resume_mode: 'native' | 'hydrated_replay'`）。

**备选方案与取舍**：曾考虑将释放后追问建模为 `plan_item_attempts` 的新 `attempt + 1` 行，但这会把“只读核对问题”和“推翻重跑整项任务”混为一谈，污染验收状态并误触发下游依赖失效。挂到原 `session_id` + `agent_runs.follow_up_of_attempt_id` 既保留完整血缘，又确保原交付凭证绝对干净。

### 3. 回复下方内联差异与行级批注协议

**决策**：把“看改了哪几行、顺手批注一句发回去”拉回主对话，把“复杂多文件分支审查与冲突处理”留在按需打开的 Git 视图。

- **单行变更摘要**：回合或尝试完成时，后端在运行摘要 / `handoff` 中附带轻量变更文件清单 `{ path, additions, deletions, checkout_id, base_sha, head_sha }`（复用现有 `coding/worktree.py` 与 `coding/integration.py` diff 能力）。单文件改动在对话流中压成 1 行 `InlineTurnDiff`，多文件则显示紧凑总计行并可逐文件展开。
- **按需拉取与行级批注暂存**：
  - 仅在用户点击展开某文件时按需请求该文件统一差异（超过大文件阈值时截断并提示「在 Git 审查中打开完整差异」）。
  - 点击具体差异行弹出轻量行内批注框，生成前端草稿对象 `{ id, path, side, line, contentHash, comment, targetAttemptId? }`，支持**单文件发送**或**汇总多条批注一次发送**；点击「带入对话」时在 `MinimalComposer` 中显示可随时移除的引用芯片，发送时附带精准路径、行号与行内容指纹（防止代码漂移误改）。

**备选方案与取舍**：不引入独立的批注数据库表，因为未发送的批注属于临时输入草稿，发送后自然持久化为对话消息与 `coordination_events.evidence_refs_json` 中的结构化证据，避免过度设计存储层。

### 4. 决策时刻的隐形记忆闭环

**决策**：不新建独立的“第二套记忆中心”，而是复用既有 `memory_candidates`、`working_nodes`、`snapshots`、`trace-impact` 与 `memcanvas-mcp` 检索链路，在对话生命周期的**前后两个时刻**做 1 行透出：

- **执行前（命中 + 漂移提醒）**：
  - 在 `agent_runs` 增量增加 `memory_hits_json TEXT NOT NULL DEFAULT '[]'`。
  - 启动主对话分析或派工前，调用现有上下文检索/编译能力，严格只过滤**已采纳/活跃节点**（绝不纳入 `pending` 或 `rejected` 的 `memory_candidates`），返回命中的精简摘要 `{ node_id, title, version, kind, source_refs, drifted }`。
  - 漂移标记复用现有 `maintenance` / 代码引用校验（对比记录时的内容摘要或最近修改），并在不阻塞首字响应的前提下回填至 `MemoryReceiptRow`。若命中规则存在漂移，展开态以醒目但不刺眼的提示标识原版本与变更文件，提醒协调者与用户核实。
- **交付后（结构化 1 行采纳）**：
  - 任务或回合完成且经过测试/验证后，复用既有 `orchestration/memory_cycle.py` 与 `/api/tasks/{task_id}/memory-candidates/generate`，但收紧输出契约：仅提炼高信号条目（业务规则、架构决策、硬约束、未决问题）并必须附带代码位置、测试摘要或提交指纹；严禁把原始对话记录或工具日志打包进候选。
  - 在回复下方渲染单行 `MemoryReceiptRow`（`◈ 建议记住：<一句话结论> · 采纳 / 忽略`），点击直接调用现有 `POST /api/canvases/{canvas_id}/memory-candidates/{candidate_id}/review`。
  - 点击「采纳」后原子更新 `working_nodes` 并创建不可变 `snapshots` 版本，使下一次新会话与 `memcanvas-mcp` 检索立即可见；点击「忽略」标记 `rejected` 并永久排除出后续命中与编译上下文。
- **画布无损往返**：点击任何 `MemoryReceiptRow` 或规则芯片中的节点名，切换到现有 React Flow 画布并居中高亮该节点；Zustand 中的 `chatViewSnapshot`（滚动偏移、已展开的 `TurnStatusLine`/`InlineTurnDiff` IDs、输入框草稿与暂存行批注）完整保留，返回主对话时零丢失恢复。

**备选方案与取舍**：曾考虑让 Agent 在后台静默自动写回长期记忆，但这违背 MemCanvas“记忆必须经人确认、可追溯、防幻觉污染”的核心价值。把确认门槛压到对话内的 1 次点击，既保住准确率，又把心智负担降到最低。

### 5. 五阶段精简交付路线（P0 → P4）

**决策**：用 5 个紧凑阶段、约 20 项明确可验收的任务完成本轮重构，每阶段必须交付独立可跑通的用户体验与自动化验证，防止再次膨胀成 80 项的冗长清单：

| 阶段 | 主题 | 核心交付 | 硬性出口门禁 |
|---|---|---|---|
| **P0** | 减法瘦身与极简对话原语 | 建立 `features/chat/` 与 `chat-tokens.css`；`MinimalComposer` 从 5 控件减至 3 控件；`Timeline` 去除多层套娃卡并接入 `TurnStatusLine`、`EventRow`、`MessageRail` | 明暗双主题、1024×680 & 1440×900 零横向溢出；首屏不加载 `vendor-flow`/`vendor-elk` |
| **P1** | 对话内分工、静默完工与 Agent 间问答 | 分工改为对话内 `CalmCard`（`TaskPlanWorkbench` 降级为懒加载「调整细节」抽屉）；实现 `POST /api/tasks/{task_id}/relay` 代答机制与普通完工去噪 | 规则代答不增加待办数；普通聊天不触发派工；越权/新歧义准确进入 Dock 待办 |
| **P2** | 内联差异批注与释放后原会话追问 | 回复下方新增 `InlineTurnDiff` + 行级批注带入对话；新增 `ComposerDock` 与按需 `WorkerPeekPane`；实现 `POST .../follow-up` 沿原会话唤醒已释放工作者 | 释放工作者后追问可沿原会话定位断言且不覆盖首次交付凭证；单文件 Diff 压为一行 |
| **P3** | 决策时刻的隐形记忆闭环 | 执行前 `MemoryReceiptRow` 命中与漂移警示；交付后 1 行「采纳/忽略」直连快照写回；对话与 React Flow 画布无损往返 | 采纳后新会话与 MCP 立即命中；忽略/待审绝不泄露；漂移节点明确标示 |
| **P4** | 实景端到端验收与体积/性能闸门 | 在隔离 Git 仓库跑通完整双 Agent 实景闭环（说清一次规则 → 两人协作 → 内联批注 → 释放后追问 → 采纳规则 → 新会话复用）；核对组件瘦身、历史库兼容与独立 DMG 验签 | 全部前后端单测与 Playwright E2E 通过；核心文件体积与 CSS 收敛达标；不改动已安装版 |

## Risks / Trade-offs

- **[协调者误判将“新歧义”当作“已知规则”私自代答]** → 代答逻辑采用保守策略，仅当问题与已确认规则/活跃记忆存在明确匹配时允许直接回复，且每次代答都在主对话留下可展开的 `agent_qa` 审计行并提供一键纠正入口；遇到模糊边界默认升级给用户。
- **[外部 CLI 会话失效或不支持原生 resume 导致释放后追问失败]** → `follow-up` 接口设计两级恢复链：优先使用 `external_session_json` 恢复原生会话；若 CLI 返回会话不存在或该执行器不支持恢复，自动透明降级为注入“原始任务指令 + 交付摘要 + 历史问答”的只读新回合，并在事件行标明 `hydrated_replay` 来源。
- **[收起重型表单后，复杂多依赖任务缺少精细控制入口]** → 不删功能，只调默认曝光层级：在分工 `CalmCard` 中保留「调整细节」二级懒加载抽屉编辑依赖、权限与写范围，在全页设置中保留执行器路径与专家选项。
- **[减法重构误伤历史工作区或旧版 `legacy` 计划]** → 所有 SQLite 变更严格采用增量可空列与新增事件类型；在 P4 使用包含旧计划、历史会话、受管工作树和旧记忆的工作区副本做只读兼容回归测试。
- **[内联 Diff 拉大首屏体积或大文件展开卡顿]** → 差异正文只在用户展开单文件时按需请求，超过行/字节阈值自动折叠并引导至懒加载 Git 审查视图；严守 `vite.config.ts` 的 `onlyExplicitManualChunks: true` 规则，每次构建检查主入口依赖图。

## Migration Plan

1. **数据库增量迁移（向后兼容）**：在 `packages/memcanvas-core/src/memcanvas/storage/schema.py` 的 `AGENT_COLUMN_MIGRATIONS["agent_runs"]` 中追加 `follow_up_of_attempt_id TEXT` 与 `memory_hits_json TEXT NOT NULL DEFAULT '[]'`；已有工作区打开时由 `sqlite_store.py` 自动平滑加列，不修改已有表结构或历史行。
2. **后端路由平滑扩展**：保留所有既有 `/api/tasks/*`、`/api/canvases/*` 与 `/api/agent/*` 路由签名，仅增量新增 `POST /api/tasks/{task_id}/relay` 与 `POST /api/tasks/{task_id}/attempts/{attempt_id}/follow-up`，并放宽 `inbox.Message.message_type` 允许 `agent_qa`、`memory_context` 与 `follow_up`。
3. **前端分阶段替换与回退**：按 P0→P3 逐层替换主对话与输入体验；原有 `TaskPlanWorkbench` 在 P1 降级为懒加载抽屉而非直接硬删除，待 P4 全链路实景验收通过后再清理无用遗留代码与旧样式。
4. **交付与隔离验证**：全程在独立构建目录与临时隔离 Git 仓库/工作区副本验证，不替换用户当前安装版应用，不改动用户真实工作区数据。
