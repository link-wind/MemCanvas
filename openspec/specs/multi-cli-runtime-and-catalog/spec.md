## Purpose

定义 MemCanvas 的统一本机 CLI 模型与推理力度目录、Claude Code 双向结构化控制会话、Gemini CLI 一等 ACP 适配，以及按常驻 Bot 与协作子任务独立绑定执行器、模型与推理力度的运行时契约。

## Requirements

### Requirement: 统一本机 CLI 模型与推理力度目录

本地服务 SHALL 为所有已注册本机 CLI（Codex、Claude Code、Gemini CLI、Antigravity 及通用 ACP 工具）提供统一的、分层隔离的真实模型与推理力度（`reasoning_effort`）发现与缓存目录，并彻底移除伪装成真实可用选项的硬编码回退假列表。每个目录条目 MUST 明确暴露探测状态（`status`: `ready` / `loading` / `signed_out` / `unavailable` / `error`）、数据来源（`source`: `live` / `cached` / `unavailable`）、陈旧标记（`stale`）、版本字段（`catalog_epoch`、`revision`）、用户默认配置（`configured_model`、`configured_effort`）、归一化模型元数据（含 `resolved_model`、`detail`、`is_legacy`、结构化 `effort_options` 与单向派生的 `efforts`）以及稳定机器可读错误码（`error`）。

账户级可信基础目录 SHALL 仅接收来自隔离空 `cwd`、最小白名单环境变量且无用户消息发送的受控零对话探针结果（Codex 使用 `app-server` 并禁用项目根发现与插件；Claude 使用 `--strict-mcp-config --no-session-persistence --setting-sources user` 并行控制请求，并对指向同一底层模型的别名执行去重及版本号补齐；Antigravity 使用 ACP 优先探针与 `agy models`，适配 `2.5×` 冷启动超时、读取用户默认设置并在账户探测中解析 `Signed in as <email> (<plan>)`，按真实变体推断推理力度且绝不为无变体模型如 `Orchestrator` 虚构力度档位；Gemini CLI MUST 不通过创建 ACP 会话枚举模型，仅返回 `session_required` 并通过正常用户对话运行时捕获目录；工作区指定的 `cli_override`、`dsh` 与 `custom` MUST 不得在启动预热、GET 目录或通用刷新中被自动执行）。项目运行时观测结果 MUST 仅存于按工作区/项目/Agent/账户/传输隔离的内存层，不得反向污染账户级基础目录或其他项目。

目录服务 SHALL 支持非阻塞立即读取（默认 `wait_ms=0`）、有限总预算等待（`GET /api/coding-agents/catalog?wait_ms=`，超时或取消不中止共享单飞探针）、仅针对最近使用且可信 Agent 的后台限流预热，以及通过现有 WebSocket 事件总线推送显式作用域的 `catalog.updated` 更新（不污染无关画布全局 revision）。任何时候目录为空、加载中、超时或未登录，均 MUST 不得阻塞用户以显式自定义模型 ID 发起对话。

#### Scenario: 打开对话框模型切换器自动展示各 CLI 可用模型与推理力度

- **WHEN** 本机已登录 Codex、Claude Code 或 Antigravity，用户启动连接、打开底部对话框的模型切换 Popover 或触发目录刷新
- **THEN** 服务在空临时 `cwd` 与最小白名单环境中执行零对话探针（不发送用户消息、不加载项目配置与 MCP 插件、不自动运行工作区 `cli_override`），返回各本机 CLI 的安装状态、去重后的真实可用模型列表、配置默认项与真实结构化推理力度选项（Antigravity `Orchestrator` 等无变体模型 `efforts` 为空，并在 OpenAPI 契约中强类型暴露），并通过 `catalog.updated` 实时推送至前端统一缓存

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

Claude Code 方言 SHALL 支持基于双向 `stream-json` 控制协议的结构化会话，在运行中完整支持工具权限审批、结构化提问、实时中断/补充指令与上下文用量回传；若本机 Claude CLI 版本不支持双向控制帧，MUST 确定性降级至单向 `stream-json` 并清晰声明能力边界。Gemini CLI 与 Antigravity CLI（`agy`）SHALL 作为一等本机方言接入统一 ACP 传输：Gemini 采用 `--acp --approval-mode default` 与 `NO_BROWSER=true`；Antigravity 默认采用 ACP 传输并通过 `session/set_config_option` / `session/set_model` 传递模型与 `thought_level`，支持账户状态探测、工具审批、只读非 Git 目录执行及实时 OAuth 未登录快速识别。

#### Scenario: Claude Code 运行中触发工具审批与实时中断

- **WHEN** 用户在 `ask` 模式下通过 Claude Code 发起可写任务，CLI 发出工具审批或提问控制请求
- **THEN** 本地服务将请求路由至统一待办与前端停靠交互卡，用户批准或回答后结果经双向控制通道回传给运行中的进程继续执行，按停止或中断时进程干净收束

#### Scenario: 本机安装 Gemini CLI 后无需环境变量开关即可自动发现并按 ACP 运行

- **WHEN** 本机 PATH 或配置覆盖中存在可执行 `gemini` CLI 且用户选择 Gemini 发起任务
- **THEN** 系统自动探测其可用性并以 `--acp --approval-mode default`（`NO_BROWSER=true`）启动会话，未登录时识别认证提示而非静默挂起等待浏览器

#### Scenario: 本机安装 Antigravity CLI 后按 ACP 一等运行并识别账户与变体力度

- **WHEN** 本机 PATH 或配置覆盖中存在可执行 `agy` CLI 且用户选择 Antigravity 发起任务
- **THEN** 系统自动探测其可用性与账户状态（解析邮箱与登录方案）并以 ACP 协议启动会话（支持普通非 Git 目录、真实模型与 `thought_level` 配置选项下发），未登录时快速识别认证提示而非静默挂起等待浏览器

### Requirement: 按 Bot 与协作子任务独立混编执行器、模型与推理力度

每个常驻 Bot（协调者）与多 Agent 协作计划中的每个子任务条目 MUST 支持独立配置并持久化 `coding_agent`、`model` 与 `reasoning_effort`；同时客户端与服务端偏好配置 SHALL 持久化用户最近使用的 `last_used_agent`、`last_used_models`（按 Agent）与 `last_used_efforts`（按 Agent），使新建会话、Bot 主会话与客户端重启自动恢复上次使用的具体模型与推理力度。系统 MUST 严格区分用户显式指定的 `model`、CLI 配置的 `configured_model` 与运行时返回的 `resolved_model`，发送执行时所有声明支持力度的传输通道（包括 Codex `app-server` 与 `exec` 的 `-c model_reasoning_effort=`、Claude 的 `--effort`、Antigravity ACP 的 `thought_level`）MUST 真实透传已选模型与推理力度，对不支持力度覆盖的模型或传输 MUST 不展示虚假可调力度。

#### Scenario: 协调者与并行执行者使用不同 CLI 和推理力度协作完成同一任务

- **WHEN** 协调者 Bot 或子任务分别以 Codex `app-server`（`high`）、Codex `exec`（含 `resume` 与非 Git 目录，`medium`）、Claude Code 与 Antigravity ACP 指定模型与推理力度执行
- **THEN** 各并行工作者实际收到的协议帧或命令行参数均真实包含各自绑定的 CLI、模型与推理力度覆盖，回合事件与交接回执同时区分请求值与解析值

#### Scenario: 仅调整推理力度不固化默认模型，Bot 配置支持自定义模型且不被异步目录打断

- **WHEN** 用户在某次会话中选择了特定 Agent、模型与推理力度后新建会话或重启桌面端，或在 Bot 默认配置中编辑自定义模型 ID 时收到异步目录刷新
- **THEN** 新会话与重启后自动加载上次使用的具体模型与推理力度，空模型覆盖不会抹除已记住偏好；Bot 配置保留自定义模型输入焦点与值，且不为未知自定义模型错误继承默认模型的力度选项

### Requirement: 基于协议真实回报的模型上下文窗口上报

服务端与桌面端 MUST 仅基于底层编码 CLI 在协议中真实回报的 token 占用与上下文窗口大小上报并展示模型上下文用量，严禁维护静态硬编码模型窗口表，也严禁在缺少真实 `context_window` 时以 MemCanvas 自身的记忆包编译预算（`compiled_context_tokens / context_budget`）冒充模型上下文窗口。服务端 SHALL 通过统一流式事件 `coding.context_usage` 实时推送并持久化 `context_tokens` 与 `context_window`：

- Codex App Server：解析 `thread/tokenUsage/updated` 的 `tokenUsage.last.totalTokens` 与 `tokenUsage.modelContextWindow`；
- ACP（Antigravity / Gemini 等）：解析 `sessionUpdate == "usage_update"` 的 `used` 与 `size`（跳过初始 `used == 0` 种子帧），并提取 `session/prompt` 回合账单用量；
- Claude Code：仅统计根会话消息（忽略含 `parent_tool_use_id` 的子代理消息），在 `compact_boundary` / `conversation_reset` 重置占用，按 `input_tokens + cache_creation_input_tokens + cache_read_input_tokens` 计算占用，并结合 `init` `[1m]` 提示与 `result.modelUsage` 精确匹配窗口大小。

#### Scenario: Codex、Claude 与 Antigravity ACP 回合实时上报真实模型窗口

- **WHEN** Codex App Server、Claude Code 或 Antigravity ACP 在回合中下发真实的 token 与上下文窗口更新帧
- **THEN** 服务端规范化并发出 `coding.context_usage` 事件且持久化到运行记录，前端进度环实时显示真实的 `已用 / 真实窗口`（如 `16.5k / 1M`）并在达到 `90%` 时切换告警色

#### Scenario: 未回报真实窗口或切换模型时不显示硬编码假窗口

- **WHEN** 某运行尚未收到 CLI 回报的真实 `context_window`，或用户在对话中切换了目标 Agent / 模型
- **THEN** 前端隐藏上下文进度环而非使用记忆包预算兜底，避免将 1200–2000 token 的记忆包预算或上一模型的旧读数误示为当前模型的上下文窗口

### Requirement: 会话启动链路原生承接宿主机 MCP 投递与 Bot 职责上下文

`launch` 与各编码 CLI 方言启动链路（Codex App Server / `exec`、Claude Code 双向与单向 `stream-json`、Antigravity ACP、Gemini ACP）SHALL 在发起回合前统一解析两类上下文：
1. 若会话归属于某个带有 `SOUL`、安全边界或默认 Skills 的岗位化 Bot，系统 MUST 将其稳定编入任务包提示词段，同时保持项目记忆共享与只读/工作树安全校验不受削弱；
2. 针对非隔离探针的正常编码会话，系统 MUST 计算经 `ownNames` 过滤后的宿主机 MCP 投递清单，通过对应方言原生协议注入，并将实际投递的宿主机 MCP 名称集合持久化或记录于会话运行态（探针与只读零对话目录探测仍 MUST 严格禁用所有项目与宿主机 MCP 插件，确保零副作用）。

#### Scenario: 正常编码会话获得宿主机 MCP 与 Bot SOUL，零对话目录探针保持绝对纯净

- **WHEN** 用户在「缺陷排查专家」Bot 下启动一次 Codex App Server 或 Antigravity ACP 回合，同时后台触发一次目录探活
- **THEN** 编码会话同时注入该 Bot 的 `SOUL`/默认 Skills 与经 `ownNames` 过滤后的宿主机 MCP（含项目作用域 `memcanvas`），而目录探活依然在隔离空目录与禁用 MCP 状态下运行
