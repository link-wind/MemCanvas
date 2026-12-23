## MODIFIED Requirements

### Requirement: 统一本机 CLI 模型与推理力度目录

本地服务 SHALL 为所有已注册本机 CLI（Codex、Claude Code、Gemini CLI、Antigravity 及通用 ACP 工具）及其下挂的多账号提供商实例（`provider_instance_id`）提供统一的、分层隔离的真实模型与推理力度（`reasoning_effort`）发现与缓存目录，并彻底移除伪装成真实可用选项的硬编码回退假列表。每个目录条目 MUST 明确暴露探测状态（`status`: `ready` / `loading` / `signed_out` / `unavailable` / `error`）、数据来源（`source`: `live` / `cached` / `unavailable`）、陈旧标记（`stale`）、版本字段（`catalog_epoch`、`revision`）、所属实例标识（`provider_instance_id`，默认等于 `agent_id`）、用户默认配置（`configured_model`、`configured_effort`）、归一化模型元数据（含 `resolved_model`、`detail`、`is_legacy`、结构化 `effort_options` 与单向派生的 `efforts`）以及稳定机器可读错误码（`error`）。

账户级可信基础目录 SHALL 仅接收来自隔离空 `cwd`、最小白名单环境变量（按目标 `provider_instance_id` 注入对应隔离目录与凭据环境）且无用户消息发送的受控零对话探针结果（Codex 使用 `app-server` 并禁用项目根发现与插件；Claude 使用 `--strict-mcp-config --no-session-persistence --setting-sources user` 并行控制请求，并对指向同一底层模型的别名执行去重及版本号补齐；Antigravity 使用 ACP 优先探针与 `agy models`，适配 `2.5×` 冷启动超时、读取用户默认设置并在账户探测中解析 `Signed in as <email> (<plan>)` 与 `agy usage` 配额，按真实变体推断推理力度且绝不为无变体模型如 `Orchestrator` 虚构力度档位；Gemini CLI MUST 不通过创建 ACP 会话枚举模型，仅返回 `session_required` 并通过正常用户对话运行时捕获目录；工作区指定的 `cli_override`、`dsh` 与 `custom` MUST 不得在启动预热、GET 目录或通用刷新中被自动执行）。项目运行时观测结果 MUST 仅存于按工作区/项目/Agent/实例/账户/传输隔离的内存层，不得反向污染账户级基础目录或其他项目。

目录服务 SHALL 支持非阻塞立即读取（默认 `wait_ms=0`）、有限总预算等待（`GET /api/coding-agents/catalog?wait_ms=`，超时或取消不中止共享单飞探针）、仅针对最近使用且可信 Agent 的后台限流预热，以及通过现有 WebSocket 事件总线推送显式作用域的 `catalog.updated` 更新（不污染无关画布全局 revision）。任何时候目录为空、加载中、超时或未登录，均 MUST 不得阻塞用户以显式自定义模型 ID 发起对话。

#### Scenario: 打开对话框模型切换器自动展示各 CLI 可用模型与推理力度

- **WHEN** 本机已登录 Codex（含多个账号实例）、Claude Code 或 Antigravity，用户启动连接、打开底部对话框的模型切换 Popover 或触发目录刷新
- **THEN** 服务在空临时 `cwd` 与对应账号实例最小白名单环境中执行零对话探针（不发送用户消息、不加载项目配置与 MCP 插件、不自动运行工作区 `cli_override`），返回各实例的安装状态、去重后的真实可用模型列表、配置默认项与真实结构化推理力度选项，并通过 `catalog.updated` 实时推送至前端统一缓存

#### Scenario: 未登录或离线环境下优雅回退不阻断草稿输入

- **WHEN** Agent 为 Gemini（未开展过会话）、配置了工作区 `cli_override`、处于未登录状态或离线探针超时且无同账户缓存
- **THEN** 目录返回对应的诚实状态（`unavailable`/`signed_out`/`error` 与机器可读原因码）和空模型列表，不制造过时假模型，且用户仍可输入自定义模型 ID 发起会话，不影响其他已就绪 CLI 的正常使用

#### Scenario: 账户或配置变更与 macOS Keychain 不可验证场景下不串显旧私有目录

- **WHEN** 本地 CLI 二进制、配置文件、认证文件或供应商环境变量发生变化，或认证存储于无法无侵入验证连续性的 Keychain
- **THEN** 服务通过 `inputStamp` 识别失效并提升探针代际（`generation`），拒绝旧探针晚到结果覆盖新状态，且不将无法验证账户连续性的旧磁盘缓存直接作为可信 `ready` 展示给新账户

#### Scenario: 多项目运行时观测隔离与 WS 重连后目录一致性

- **WHEN** 项目 A 在运行 Claude 或 Gemini 期间观测到项目自定义网关模型，或客户端切换项目、WS 首次建连及触发 `sync.reset`
- **THEN** 项目 A 的运行时观测不会出现在项目 B 或全局磁盘缓存中，且前端按 `(client, workspace, project, generation)` 绑定缓存并在建连或 `sync.reset` 后自动补水合、用 `revision` 丢弃过期事件

### Requirement: Claude Code 双向结构化控制与 Gemini CLI 一等 ACP 适配

Claude Code 方言 SHALL 支持基于双向 `stream-json` 控制协议的结构化会话，在运行中完整支持工具权限审批、结构化提问、实时中断/补充指令与上下文用量回传；若本机 Claude CLI 版本不支持双向控制帧，MUST 确定性降级至单向 `stream-json` 并清晰声明能力边界。Codex App Server 方言 SHALL 在可写自动模式下采用精细化结构化 `approvalPolicy`（不盲目放开为全局 `"never"` 绕过关键拦截，同时严格保持 `read-only` 与 `ask` 既有保障）并在每次 `turn/start` 请求中显式传递 `collaborationMode`。Gemini CLI 与 Antigravity CLI（`agy`）SHALL 作为一等本机方言接入统一 ACP 传输：Gemini 采用 `--acp --approval-mode default` 与 `NO_BROWSER=true`；Antigravity 默认采用 ACP 传输并通过 `session/set_config_option` / `session/set_model` 传递模型与 `thought_level`，在 `initialize` 阶段声明 `fs: {readTextFile: true, writeTextFile: false}` 并提供受限于当前工作区边界、防符号链接越界与容量受限的只读 `fs/read_text_file` 处理器，同时支持账户状态与配额探测、工具审批、只读非 Git 目录执行及实时 OAuth 未登录快速识别。

#### Scenario: Claude Code 运行中触发工具审批与实时中断

- **WHEN** 用户在 `ask` 模式下通过 Claude Code 发起可写任务，CLI 发出工具审批或提问控制请求
- **THEN** 本地服务将请求路由至统一待办与前端停靠交互卡，用户批准或回答后结果经双向控制通道回传给运行中的进程继续执行，按停止或中断时进程干净收束

#### Scenario: Codex App Server 显式传递 `collaborationMode` 与受控权限策略

- **WHEN** 用户通过 Codex App Server 发起只读、询问或自动模式回合
- **THEN** 服务端按权限模式发送受控 `approvalPolicy`，并在 `turn/start` 帧中显式携带 `collaborationMode`，避免依赖服务端隐式默认行为

#### Scenario: 本机安装 Antigravity CLI 后按 ACP 一等运行并识别账户与变体力度

- **WHEN** 本机 PATH 或配置覆盖中存在可执行 `agy` CLI 且用户选择 Antigravity 发起任务
- **THEN** 系统自动探测其可用性、账户状态（解析邮箱与登录方案）及 `agy usage` 配额，并以 ACP 协议启动会话（支持普通非 Git 目录、只读 `fs/read_text_file`、真实模型与 `thought_level` 配置选项下发），未登录时快速识别认证提示而非静默挂起等待浏览器

#### Scenario: Antigravity ACP 安全响应 `fs/read_text_file` 并拦截越界路径

- **WHEN** Antigravity CLI 在 ACP 会话中请求 `fs/read_text_file` 读取工作区内普通文件或尝试读取工作区外路径/符号链接越界路径
- **THEN** 工作区内合法文本文件在容量限制内正确返回内容，越界或符号链接逃逸请求被直接拒绝并返回 JSON-RPC 错误

#### Scenario: 本机安装 Gemini CLI 后无需环境变量开关即可自动发现并按 ACP 运行

- **WHEN** 本机 PATH 或配置覆盖中存在可执行 `gemini` CLI 且用户选择 Gemini 发起任务
- **THEN** 系统自动探测其可用性并以 `--acp --approval-mode default`（`NO_BROWSER=true`）启动会话，未登录时识别认证提示而非静默挂起等待浏览器

### Requirement: 基于协议真实回报的模型上下文窗口上报

服务端与桌面端 MUST 仅基于底层编码 CLI 在协议中真实回报的 token 占用与上下文窗口大小上报并展示模型上下文用量，严禁维护静态硬编码模型窗口表，也严禁在缺少真实 `context_window` 时以 MemCanvas 自身的记忆包编译预算（`compiled_context_tokens / context_budget`）冒充模型上下文窗口。服务端 SHALL 通过统一流式事件 `coding.context_usage` 实时推送并持久化 `context_tokens` 与 `context_window`：

- Codex App Server：解析 `thread/tokenUsage/updated` 的 `tokenUsage.last.totalTokens` 与 `tokenUsage.modelContextWindow`；
- ACP（Antigravity / Gemini 等）：解析 `sessionUpdate == "usage_update"` 的 `used` 与 `size`（跳过初始 `used == 0` 种子帧），并同时提取 `session/prompt` 结果中标准 `usage` 与 `_meta.antigravity.geminiPromptUsage` 回合账单与上下文用量；
- Claude Code：仅统计根会话消息（忽略含 `parent_tool_use_id` 的子代理消息），在 `compact_boundary` / `conversation_reset` 重置占用，按 `input_tokens + cache_creation_input_tokens + cache_read_input_tokens` 计算占用，并结合 `init` `[1m]` 提示与 `result.modelUsage` 精确匹配窗口大小。

#### Scenario: Codex、Claude 与 Antigravity ACP 回合实时上报真实模型窗口

- **WHEN** Codex App Server、Claude Code 或 Antigravity ACP 在回合中下发真实 token 与上下文窗口更新或 `_meta.antigravity.geminiPromptUsage`
- **THEN** 服务端规范化并发出 `coding.context_usage` 事件且持久化到运行记录，前端进度环实时显示真实的 `已用 / 真实窗口`（如 `16.5k / 1M`）并在达到 `90%` 时切换告警色

#### Scenario: 未回报真实窗口或切换模型时不显示硬编码假窗口

- **WHEN** 某运行尚未收到 CLI 回报的真实 `context_window`，或用户在对话中切换了目标 Agent / 模型
- **THEN** 前端隐藏上下文进度环而非使用记忆包预算兜底，避免将 1200–2000 token 的记忆包预算或上一模型的旧读数误示为当前模型的上下文窗口
