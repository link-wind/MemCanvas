# host-mcp-delivery Specification

## Purpose

定义 MemCanvas 宿主机统一 MCP 注册表与多 CLI 会话注入机制：自动向本机 Codex、Claude Code、Antigravity 与 Gemini 会话投递当前项目作用域的 `memcanvas-mcp` 及用户配置的宿主机 MCP 服务，严格遵守各 CLI 自有配置优先原则（`ownNames`）并按会话精准追踪配置变更影响。

## Requirements

### Requirement: 宿主机 MCP 注册表与项目作用域 `memcanvas-mcp` 默认自动投递

本地服务 SHALL 维护宿主机统一 MCP 服务配置（默认内置并自动启用指向当前活跃工作区/项目的 `memcanvas` MCP 服务，同时支持用户在设置页以卡片化表单新增、编辑、启停和删除自定义本地 stdio 或远程 HTTP MCP 服务）。配置持久化与 REST/OpenAPI 契约 MUST 严格保护凭据安全：所有环境变量密钥与鉴权请求头在读取响应、运行事件与日志中均以脱敏占位展示，绝不明文回传或泄漏至子进程无关参数。

#### Scenario: 用户无需手工配置即可在任意受支持 CLI 中直接调用项目记忆 MCP 工具

- **WHEN** 用户打开一个已绑定的项目工作区并在桌面端直接使用 Codex、Claude Code、Antigravity 或 Gemini 发起会话
- **THEN** 系统自动构造当前项目作用域的 `memcanvas` MCP 定义并随会话注入，CLI 可直接调用 `memcanvas_compile` / `memcanvas_sync_drift` / `memcanvas_overview` 等工具读写同一项目记忆

#### Scenario: 用户在设置页添加自定义 MCP 服务且凭据不泄漏

- **WHEN** 用户在设置页「MCP 服务」分组中新增一个带敏感环境变量的本地 stdio MCP 服务并刷新页面
- **THEN** 设置页仅显示密钥已设置状态与非敏感元数据，不向前端或日志回传环境变量明文

### Requirement: `ownNames` 本机 CLI 自有配置优先原则

在向任一编码 CLI 会话注入宿主机 MCP 服务前，系统 MUST 只读检测目标 CLI 在用户目录与当前项目目录下的自有 MCP 配置文件（Codex 的 `~/.codex/config.toml` 与 `.codex/config.toml`、Claude Code 的 `~/.claude.json` 与 `.mcp.json`、Gemini 的 `~/.gemini/settings.json`、Antigravity 的 `~/.gemini/antigravity-cli/settings.json`）。若宿主机 MCP 服务与目标 CLI 自有配置存在同名条目，系统 MUST 严格以目标 CLI 自有配置为最高优先级并跳过宿主机同名项的注入，同时记录该条目被自有配置覆盖的诊断状态，严禁静默覆盖或双份冲突注入。

#### Scenario: 目标 CLI 已自配同名 MCP 服务时自动让位

- **WHEN** 用户已在 `~/.codex/config.toml` 中自行配置了名为 `memcanvas` 或 `my-db` 的 MCP 服务，且宿主机注册表也存在同名服务
- **THEN** 启动 Codex 会话时系统跳过注入该同名宿主机条目，沿用用户自配定义，并在会话 MCP 状态中标示其由 CLI 自有配置接管

### Requirement: 按方言原生通道注入与按会话投递追踪

系统 SHALL 通过各编码 CLI 的原生协议通道安全投递筛选后的宿主机 MCP 服务：Claude Code 通过权限 `0600` 的临时 `--mcp-config` JSON 文件（进程退出自动清理，不污染项目仓库）；Codex 通过结构化运行配置覆盖注入；ACP 方言（Antigravity、Gemini）通过 `session/new` / `session/load` 请求中的 `mcpServers` 字段结构化传递。

系统 MUST 记录每个会话最近一次启动时实际接收到的宿主机 MCP 服务名称集合（区分「已投递」、「被自有配置覆盖」与「方言忽略宿主机 MCP」）。当用户在设置中修改或删除某个宿主机 MCP 服务时，系统 SHALL 仅对实际接收过该服务的活跃会话提示将在下一轮生效或需重连，绝不波及未使用或已由自有配置覆盖该服务的其他会话。

#### Scenario: 编辑某宿主机 MCP 服务仅提示实际接收过它的会话

- **WHEN** 会话 A 实际接收了宿主机 MCP 服务 `docs-mcp`，而会话 B 的 CLI 自配了同名 `docs-mcp`（未接收宿主机版本），随后用户在设置中修改或删除了 `docs-mcp`
- **THEN** 仅会话 A 显示宿主机 MCP 已变更的温和提示并在下次启动/重连生效，会话 B 状态完全不受打扰
