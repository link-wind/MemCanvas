## Context

本设计基于对本地 Orca 源码（`/Users/linkwind/Code/orca`）的深度拆解（详见 [docs/orca-ai-chat-study.md](../../../docs/orca-ai-chat-study.md)），落地 3 项新增规格：[multi-cli-runtime-and-catalog](./specs/multi-cli-runtime-and-catalog/spec.md)、[orca-composer-and-turn-queue](./specs/orca-composer-and-turn-queue/spec.md) 与 [conversational-turn-stream-and-dock](./specs/conversational-turn-stream-and-dock/spec.md)。

MemCanvas v0.6 已打好模块化底座：6 个后端领域路由、`AgentDriver` + 方言注册表、`SessionRuntime`、`RevisionClock` WebSocket 总线、OpenAPI 自动契约与前端 Keyed Store（0 `CustomEvent`、0 热 Map 整表订阅）。v0.7 在此之上直接升级**多 CLI 深度能力**与**Orca 级 AI 对话体验**，严守全部 5 条静态架构棘轮。

## Goals / Non-Goals

**Goals:**
- **P1 多 CLI 实机打平**：Codex / Claude Code / Gemini CLI 均具备模型与 `reasoning_effort` 目录、交互式权限审批/提问、原生恢复与账户状态探测，支持按 Bot 与子任务自由混编。
- **Orca 级底部对话框**：内联 Popover 选项栏（零模态 Dialog）、`ResizeObserver` 优先级折叠工具栏（320px/390px/720px 零溢出）、内联 `/` & `@` 浮动补全、IME 与焦点守护、交互式上下文用量环 Popover。
- **运行中 Queue / Steer 与停靠式交互区**：会话级排队队列与托盘栈、运行中空草稿 Stop / 有草稿 Send + `Cmd/Ctrl` Steer 预览、底部停靠式审批/提问卡片（可折叠）、`tabular-nums` 回合计时状态行与「回到底部」浮标。

**Non-Goals:**
- 不引入 PTY 终端输入双轨模式、语音听写、Slack 镜像、远端 SSH/WSL 主机或云端下一句提示词预测。
- 不破坏现有 SQLite 历史表、MCP `project_id`/`canvas_id` 兼容或四大前端懒加载分包红线。
- 不修改 `/Applications/MemCanvas.app` 或用户个人工作区数据；不消耗付费模型额度跑自动化测试。

## Decisions

### 1. 多 CLI 模型与推理力度目录（`coding/catalog.py`）

- 新增轻量独立模块 `packages/memcanvas-server/src/memcanvas_server/coding/catalog.py`（≤350 行），维护按 `(agent_id, cli_override)` 缓存的 `AgentCatalogEntry`（含 `models: list[ModelOption]`，每项含 `id`, `label`, `description`, `is_default`, `efforts: list[str]`, `default_effort`；以及 `source: "live" | "fallback"`, `updated_at`, `error`）：
  - **Codex**：通过 `codex app-server` 的 `model/list`（带超时保护与临时干净 cwd，与账户探测隔离）实时拉取模型与支持的 `reasoningEffort` 列表；失败时回退至精选列表。
  - **Claude Code**：支持从双向初始化帧 / `supportedModels` 学习模型与 `supportedEffortLevels`（参考 Orca `claude-structured-model-catalog.ts`），冷态先返回精选列表 + 自定义输入，不阻塞启动。
  - **Gemini CLI / ACP**：遵循 Orca `gemini-acp-launch-spec.ts` 经验（Gemini 仅在已登录会话内枚举模型），冷态提供精选列表 + 运行中从 ACP `session/new` 返回的 `models`/`configOptions` 热更新缓存。
- 暴露 `GET /api/coding-agents/catalog` 与 `POST /api/coding-agents/catalog/refresh`，纳入 OpenAPI 自动契约。

### 2. Claude Code 双向控制协议与 Gemini CLI 一等 ACP 适配

- **Claude Code（`coding/dialects/claude_session.py` + `claude.py`）**：
  - 在 `DriverCapabilities` 中开启 `approvals=True, questions=True, steering=True, context_usage=True, native_resume=True`。
  - 交互模式采用 `claude --input-format stream-json --output-format stream-json --verbose --permission-mode <mode>`（参考 Orca `claude-agent-sdk-control-requests.ts`），通过 stdin JSON 行发送用户消息、工具审批响应、结构化问题答案与中断控制帧；解析 stdout 流式 delta、thinking 摘要、tool_use/tool_result、control_request（审批/提问）与 usage/context_window 统计。
  - 若目标 CLI 拒绝双向参数或仅支持单次 `-p`（例如旧版 CLI 或自定义包装脚本），自动记录能力降级并确定性回退至现有单向 `-p --output-format stream-json`，不中断只读/基础运行。
- **Gemini CLI（`coding/dialects/gemini.py` + `adapters.py`）**：
  - 默认注册为一等方言，无需 `MEMCANVAS_GEMINI_BIN` 即可自动探测 PATH 中的 `gemini`（保留 `MEMCANVAS_GEMINI_BIN` 与设置页覆盖路径）。
  - 遵循 Orca `gemini-acp-launch-spec.ts`：启动参数 `["--acp", "--approval-mode", "default"]`，环境注入 `NO_BROWSER=true` 防止后台弹出浏览器；解析 OAuth 登录 URL 提示并返回明确「需要登录 Gemini CLI」状态；支持 `read-only` / `ask` / `auto` 与原生 `--resume` 恢复。
- **统一账户探测**：`routers/system.py` 与设置页改为按 `DriverCapabilities.account_probe` 动态渲染各 CLI 账户行，解除对 `codex`/`claude` 的硬编码。

### 3. 每 Bot / 每子任务独立配置与会话级排队队列（`runtime/turn_queue.py`）

- **增量持久化**：在 `schema.py` 的 `AGENT_COLUMN_MIGRATIONS` 中追加可空列：
  - `agent_sessions.reasoning_effort TEXT`
  - `workbench_bots.default_agent TEXT`, `workbench_bots.default_model TEXT`, `workbench_bots.default_effort TEXT`
  - `coordination_plan_items.reasoning_effort TEXT`
- **会话排队队列（`packages/memcanvas-server/src/memcanvas_server/runtime/turn_queue.py`，≤350 行）**：
  - 按 `session_id` 维护轻量内存队列（含 `id`, `prompt`, `coding_agent`, `model`, `reasoning_effort`, `permission_mode`, `execution_location`, `created_at`, `state: "queued" | "paused"`）。
  - 暴露 REST 端点：`GET/POST /api/agent/sessions/{session_id}/queue`、`PATCH/DELETE /api/agent/sessions/{session_id}/queue/{item_id}`、`POST /api/agent/sessions/{session_id}/queue/{item_id}/send-now`。
  - 变更经 `WebSocketEventHub` 发布带单调 `rev` 的 `session.queue.updated` 事件，驱动前端 keyed 订阅刷新。
  - **自动派发与安全暂停语义（借鉴 Orca）**：回合以 `completed` 结束且队首为 `queued` 时自动弹出并启动下一回合；若回合被用户手动 `cancelled` 或 `failed`，队列自动进入 `paused` 状态并保留卡片，防止出错后误续跑，用户可点击「立即发送」或编辑后恢复。
  - **统一 Steer 接口**：将 `POST /api/agent/runs/{run_id}/steer` 从 Codex 专用泛化为走 `SessionRuntime` + `DriverCapabilities.steering`（Codex App Server 与 Claude 双向会话均支持，不支持的方言返回清晰 `409` 引导走队列）。

### 4. Orca 级前端对话框与停靠区架构（严守 400 行棘轮与 0 `CustomEvent`）

```
BotHome / ChatHost / AgentsStage
 ├── Transcript Viewport (scroll-follow guard + JumpToLatestButton)
 │    └── Turn Rows (TurnWorkingStatus [tabular-nums] + collapsible Tool/Thinking group + Markdown + Diff + MemoryReceipt)
 └── Bottom Dock Column (shared max-width & horizontal edges)
      ├── DockedPromptCard (active session's Approval / Question, collapsible to strip)
      ├── ComposerTrayStack (queued follow-ups [edit / send-now / delete] + active workers pill)
      └── ComposerCard (apps/desktop/src/features/chat/composer/)
           ├── ComposerAutocompleteMenu (floating `/` commands & `@` files/nodes above card)
           ├── Attached diff notes / reference chips
           ├── IME-safe auto-growing Textarea
           └── ComposerToolbar (ResizeObserver priority collapse → `...` overflow)
                ├── Left:  [+]  [PermissionPopover]
                └── Right: [AgentModelPopover]  [ContextUsagePopover]  [ComposerPrimaryButton]
```

- **严格拆分保持每个 `.tsx` ≤ 400 行、`.ts` ≤ 350 行**：
  - `apps/desktop/src/features/chat/composer/{ComposerCard.tsx, ComposerToolbar.tsx, ComposerPrimaryButton.tsx, AgentModelPopover.tsx, PermissionPopover.tsx, ContextUsagePopover.tsx, ComposerAutocompleteMenu.tsx, sendState.ts, usePickerFocusReturn.ts}`。
  - `apps/desktop/src/features/chat/{ComposerTrayStack.tsx, DockedPromptCard.tsx, TurnWorkingStatus.tsx, JumpToLatestButton.tsx}`。
- **零模态打断**：移除 `MinimalComposer` 中点击 Agent/模型弹出的 `<Dialog>` 与 `@` 弹出的居中 `ReferencePicker` 模态框（独立高级工作树/协议切换合并进 `AgentModelPopover` 底部折叠区），全程使用 top-aligned Popover 与输入框正上方浮层。
- **焦点与性能不变量**：
  - 使用 `useEntityEntry` / `useEntityField` 按 `sessionId` 精准订阅队列、活动运行与上下文预算，100 次流式 delta 仍保持空闲会话 0 次重渲染。
  - 零 `CustomEvent`，零新增重量级第三方依赖，四大重包（`TaskPlanWorkbench`/`RepoPage`/`vendor-flow`/`vendor-elk`）维持零静态进入 `index` 与 `BotHome`。

## Risks / Trade-offs

- **[本机 Claude CLI 版本差异导致双向控制帧格式变化]** → 参考 Orca 的探测-降级思路，在 `claude_session.py` 中对控制协议启动失败或不支持标志实现确定性降级至单向 `stream-json`，并用离线脚本化 CLI 夹具全覆盖双向与降级两条分支。
- **[频繁探测模型目录拖慢启动或消耗过多子进程]** → 目录探测严格懒加载 + TTL 缓存 + 单飞（single-flight）去重，冷启动时不启动任何外部 CLI 探测，仅在打开模型 Popover、设置页或点击刷新时触发。
- **[对话框组件重构误伤既有 P0–P4 / R4 Playwright E2E 选择器]** → 保持核心语义 ARIA role/label 清晰稳定（如「任务描述」「运行」「停止」「权限」「Agent · 模型」等可访问名称），并同步补全 `e2e/orca-chat.spec.ts` 与全量 24+ 条既有 E2E 回归。
- **[新增 UI 组件推高 `BotHome` 静态包体积]** → 仅复用既有 `lucide-react` 与极轻原生/已有 Popover 原语，不引入 `cmdk` 等新 npm 依赖，确保 `BotHome` gzip 体积增量受控且 `check-chat-bundle.mjs` 全绿。
