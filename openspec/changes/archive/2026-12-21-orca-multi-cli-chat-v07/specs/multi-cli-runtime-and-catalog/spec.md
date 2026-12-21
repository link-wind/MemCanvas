## Purpose

定义 MemCanvas 的统一本机 CLI 模型与推理力度目录、Claude Code 双向结构化控制会话、Gemini CLI 一等 ACP 适配，以及按常驻 Bot 与协作子任务独立绑定执行器、模型与推理力度的运行时契约。

## ADDED Requirements

### Requirement: 统一本机 CLI 模型与推理力度目录

本地服务 SHALL 为所有已注册本机 CLI（Codex、Claude Code、Gemini CLI 及通用 ACP 工具）提供统一的模型与推理力度（`reasoning_effort`）发现与缓存目录。目录读取 MUST 非阻塞且带本地缓存与手动刷新能力；当某 CLI 未安装、未登录或不支持枚举模型时，目录 MUST 返回明确状态与安全回退选项，并允许用户保留自定义模型名称，不得导致启动失败或误报可用。

#### Scenario: 打开对话框模型切换器自动展示各 CLI 可用模型与推理力度

- **WHEN** 用户打开底部对话框的模型切换 Popover 或触发目录刷新
- **THEN** 系统返回各本机 CLI 的安装状态、可用模型列表、默认模型标记及每个模型支持的推理力度选项（如 `low`/`medium`/`high`/`xhigh`），并在 OpenAPI 契约中强类型暴露

#### Scenario: 未登录或离线环境下优雅回退不阻断草稿输入

- **WHEN** 某本机 CLI 未登录或枚举模型超时
- **THEN** 目录返回非致命的降级状态与精选回退模型列表（或自定义模型输入入口），不影响其他已就绪 CLI 的正常使用

### Requirement: Claude Code 双向结构化控制与 Gemini CLI 一等 ACP 适配

Claude Code 方言 SHALL 支持基于双向 `stream-json` 控制协议的结构化会话，在运行中完整支持工具权限审批、结构化提问、实时中断/补充指令与上下文用量回传；若本机 Claude CLI 版本不支持双向控制帧，MUST 确定性降级至单向 `stream-json` 并清晰声明能力边界。Gemini CLI SHALL 作为默认可自动发现的一等本机方言，采用 `--acp --approval-mode default` 与 `NO_BROWSER=true` 接入统一 ACP 传输，支持交互审批、原生会话恢复与未登录 OAuth 提示识别。

#### Scenario: Claude Code 运行中触发工具审批与实时中断

- **WHEN** 用户在 `ask` 模式下通过 Claude Code 发起可写任务，CLI 发出工具审批或提问控制请求
- **THEN** 本地服务将请求路由至统一待办与前端停靠交互卡，用户批准或回答后结果经双向控制通道回传给运行中的进程继续执行，按停止或中断时进程干净收束

#### Scenario: 本机安装 Gemini CLI 后无需环境变量开关即可自动发现并按 ACP 运行

- **WHEN** 本机 PATH 或配置覆盖中存在可执行 `gemini` CLI 且用户选择 Gemini 发起任务
- **THEN** 系统自动探测其可用性并以 `--acp --approval-mode default`（`NO_BROWSER=true`）启动会话，未登录时识别认证提示而非静默挂起等待浏览器

### Requirement: 按 Bot 与协作子任务独立混编执行器、模型与推理力度

每个常驻 Bot（协调者）与多 Agent 协作计划中的每个子任务条目 MUST 支持独立配置并持久化 `coding_agent`、`model` 与 `reasoning_effort`；单会话内在空闲态或下回合预约切换执行器/模型/推理力度时，变更 SHALL 从下一条发送的消息起生效，并完整保留既有对话历史、关联项目记忆与未发送草稿。

#### Scenario: 协调者与并行执行者使用不同 CLI 和推理力度协作完成同一任务

- **WHEN** 协调者 Bot 配置为 Codex（`high`），同时将并行子任务 A 分配给 Claude Code、子任务 B 分配给 Codex（`medium`）并确认派工
- **THEN** 两个并行工作者分别按各自绑定的 CLI、模型与推理力度启动执行，回合事件与交接回执如实记录实际使用的执行器、解析模型与力度参数
