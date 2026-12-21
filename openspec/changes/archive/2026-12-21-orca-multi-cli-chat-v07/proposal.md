## Why

MemCanvas v0.6 已完成架构模块化、OpenAPI 自动契约、`RevisionClock` 事件流与 `Project` 一等公民升级，但日常最频繁使用的两条产品核心链路仍有明显体验断层：

1. **多本机 CLI 能力不均衡（P1）**：目前只有 Codex 跑通完整交互闭环（审批、提问、补充指令），Claude Code 停留在单向 `-p stream-json`、Gemini CLI 藏在环境变量后且仅支持只读，且缺乏统一的模型与推理力度（`reasoning_effort`）发现目录，无法按 Bot 或协作子任务灵活混编不同 CLI/模型。
2. **底部对话框与对话流交互偏初级**：当前选择 Agent/模型及 `@`/`/` 均弹出阻断式模态 Dialog；Agent 运行中工具栏消失且不支持排队继续输入（非 Codex 无法交互）；工具审批与提问散落在长对话流里需要翻找；上下文环缺少明细拆解；窄分屏下工具栏缺乏优先级折叠。

通过系统吸收 Orca（`/Users/linkwind/Code/orca`）的 AI 对话停靠区与多 CLI 适配架构（详见 [docs/orca-ai-chat-study.md](../../../docs/orca-ai-chat-study.md)），本变更将 MemCanvas 升级至 **Orca 级多 CLI AI 对话体验**，同时严格守住 v0.6 建立的 5 条静态架构棘轮。

## What Changes

- **统一多 CLI 模型/力度目录与 Claude/Gemini 深度适配**：
  - 新增 `AgentModelCatalog` 服务，按已安装 CLI 发现并缓存模型与 `reasoning_effort` 选项（支持刷新与自定义回退），动态驱动前端与编排器。
  - 将 Claude Code 升级为双向 `stream-json` 控制会话（审批、提问、实时中断/插话、上下文用量，旧版确定性降级）；将 Gemini CLI 升格为一等自动探测方言（采用 Orca 模式的 `--acp --approval-mode default` + `NO_BROWSER=true`）；Codex 补齐模型与 `reasoning_effort` 下发。
  - 支持每个 Bot（协调者）与协作子任务独立绑定 `coding_agent`、`model` 与 `reasoning_effort`，单会话内切换下一回合生效且不丢历史。
- **Orca 级底部对话框与运行中排队/插话系统**：
  - 以内联 Popover 替换 Agent/模型模态 Dialog（含 Agent 分组、可搜索模型列表、推理力度、高级工作树/协议选项），以交互式上下文用量环 Popover 替换静态 `<title>`，以描述性权限模式菜单支持运行中预约下一回合权限。
  - 引入基于 `ResizeObserver` 的优先级折叠工具栏（320px/390px/720px 无挤压、零横向溢出）、输入框正上方内联 `/` & `@` 浮动补全菜单、焦点保持与 IME 组合安全提交。
  - 实现服务端/会话级**消息排队队列（Turn Queue）**与统一 **Steer** 接口：运行中空草稿显示 Stop（带双击防误停），输入内容自动切为 Send 入队并在对话框上方托盘栈中支持编辑、立即插队发送、删除与回合结束后自动续发；按住 `Cmd/Ctrl` 预览并触发 Steer/Queue。
- **对话流打磨与停靠式交互区**：
  - 回合头部引入 `tabular-nums` 实时计时状态行（`处理中 Ns` → 可点击的 `已用时 Ns ›` 折叠思考与工具调用明细）。
  - 当前会话的待审批/提问卡片直接停靠在底部输入区（支持折叠为单行 Strip 查看对话），配合「回到底部（Jump to latest）」浮标。

## Capabilities

### New Capabilities

- `multi-cli-runtime-and-catalog`: 统一本机 CLI 模型与推理力度目录、Claude Code 双向结构化控制会话、Gemini CLI 一等 ACP 适配，以及按 Bot/子任务独立混编执行器、模型与推理力度。
- `orca-composer-and-turn-queue`: 借鉴 Orca 的底部对话框系统，含内联 Agent/模型/力度/权限/上下文环 Popover、优先级折叠工具栏、内联 `/` & `@` 浮动补全、IME 与焦点保护，以及运行中消息排队托盘与 Queue/Steer 切换。
- `conversational-turn-stream-and-dock`: 回合实时计时与可折叠思考/工具流、底部停靠式审批/提问卡片（可折叠回看正文）以及长对话防抢滚与「回到底部」定位。

### Modified Capabilities

- 现有 4 项主规格（`architecture-ratchets-and-retirement`、`modular-runtime-and-agent-dialects`、`revisioned-sync-and-typed-contracts`、`project-first-domain-model`）全部保持向后兼容，无破坏性修改。

## Impact

- **受影响后端**：`packages/memcanvas-core/src/memcanvas/storage/`（增量 `reasoning_effort` / Bot 默认配置列）、`packages/memcanvas-server/src/memcanvas_server/coding/`（`catalog.py`、`dialects/claude_session.py`、`dialects/claude.py`、`dialects/gemini.py`、`codex_app_server.py`、`accounts.py`）、`runtime/turn_queue.py`、`routers/sessions.py`、`routers/system.py`、`orchestration/`、`openapi.json`。
- **受影响前端**：`apps/desktop/src/api/schema.generated.ts`、`apps/desktop/src/features/chat/composer/`（新模块化对话框与内联菜单/Popover）、`apps/desktop/src/features/chat/`（`ComposerTrayStack.tsx`、`DockedPromptCard.tsx`、`TurnWorkingStatus.tsx`、`JumpToLatestButton.tsx`）、`features/bots/`、`features/agents/`、`features/settings/`。
- **兼容与门禁底线**：不破坏 v0.6 老库与 MCP 兼容；所有新文件严守 ≤350/400 行棘轮、0 `CustomEvent`、0 热 Map 整表订阅、OpenAPI 零漂移与四大懒加载分包零回归。
